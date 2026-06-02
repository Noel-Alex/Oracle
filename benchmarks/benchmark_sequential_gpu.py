#!/usr/bin/env python3
"""Sequential GPU benchmark — runs each pipeline stage in isolation.

The ORACLE pipeline has GPU contention on 12GB cards: TEI (~2.5GB),
GLiNER (~3.5GB), and Relex (~1.5GB) together exceed VRAM.  This script
runs the pipeline in phases, with only one GPU service active at a time,
so each stage's throughput can be measured without resource starvation.

Phases:
  1. Parse + Chunk              (CPU only, no GPU services)
  2. Embedding → Qdrant         (TEI only)
  3. Extraction → Graph writes  (GLiNER only; Relex disabled for isolation)
  4. FalkorDB verification

Usage:
    python benchmarks/benchmark_sequential_gpu.py [--docs N] [--enforce]
"""

import asyncio
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Force unbuffered output
sys.stdout.reconfigure(line_buffering=True) if hasattr(sys.stdout, "reconfigure") else None
os.environ["PYTHONUNBUFFERED"] = "1"

# Dimension must match oracle/ingestion/embedding.py DEFAULT_EMBEDDING_DIM
EMBEDDING_DIM = 256

# NATS redelivery is 30s — idle threshold must exceed this
DRAIN_POLL_SECONDS = 5
DRAIN_IDLE_CHECKS = 8   # 40s idle = done (covers 30s NATS redelivery)


# ── helpers ──────────────────────────────────────────────────────────────

def _log(msg: str) -> None:
    """Print with flush so output is always visible."""
    print(msg, flush=True)


def _run(cmd: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, shell=True, capture_output=True, text=True, check=check)


def docker_compose(*args: str) -> str:
    """Run docker compose and return stdout."""
    cp = _run(f"docker compose {' '.join(args)}", check=False)
    if cp.returncode != 0:
        _log(f"  [docker] {cp.stderr.strip()}")
    return cp.stdout.strip()


def set_worker_capabilities(caps: str, extra_env: Optional[Dict[str, str]] = None) -> None:
    """Restart the worker with specific capabilities and optional extra env vars."""
    os.environ["ORACLE_WORKER_CAPABILITIES"] = caps

    # Set extra env vars so docker-compose variable substitution picks them up
    if extra_env:
        for k, v in extra_env.items():
            os.environ[k] = v

    env_desc = " ".join(f"{k}={v}" for k, v in (extra_env or {}).items())
    _log(f"  Worker capabilities → {caps}" + (f"  extra: {env_desc}" if env_desc else ""))
    docker_compose("up -d worker --force-recreate")


def ensure_gpu_service(service: str, up: bool) -> None:
    """Start or stop a GPU Docker service."""
    if up:
        docker_compose(f"--profile gpu up -d {service}")
        _log(f"  Started {service}")
    else:
        docker_compose(f"stop {service}")
        _log(f"  Stopped {service}")


async def wait_for_gpu_service(url: str, name: str, timeout_s: int = 180) -> bool:
    """Poll a GPU service's /health endpoint until it responds 200."""
    import httpx

    deadline = time.monotonic() + timeout_s
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(connect=5.0, read=5.0, write=5.0, pool=5.0),
    ) as client:
        while time.monotonic() < deadline:
            try:
                resp = await client.get(url)
                if resp.status_code == 200:
                    elapsed = timeout_s - (deadline - time.monotonic())
                    _log(f"  {name} healthy after {elapsed:.0f}s")
                    return True
            except Exception:
                pass
            remaining = int(deadline - time.monotonic())
            _log(f"  Waiting for {name} at {url} ({remaining}s remaining)...")
            await asyncio.sleep(3)
    _log(f"  ERROR: {name} did not become healthy within {timeout_s}s")
    return False


# ── NATS helpers ─────────────────────────────────────────────────────────

async def nats_connect():
    """Connect to NATS and return (nc, js)."""
    import nats

    nc = await nats.connect("nats://localhost:4222", token="nats_auth_oracle")
    js = nc.jetstream()
    return nc, js


async def stream_pending(js, stream: str) -> int:
    """Return message count for a NATS stream."""
    try:
        info = await js.stream_info(stream)
        return info.state.messages
    except Exception:
        return 0


async def get_consumer_pending(js, stream: str, consumer: str) -> int:
    """Return ack_pending count for a consumer."""
    try:
        info = await js.consumer_info(stream, consumer)
        return info.num_ack_pending
    except Exception:
        return 0


async def purge_all_state() -> None:
    """Delete streams + consumers, clear PostgreSQL + FalkorDB + Qdrant."""
    import nats

    # ── NATS ──
    try:
        nc = await nats.connect("nats://localhost:4222", token="nats_auth_oracle")
        js = nc.jetstream()
        for s in await js.streams_info():
            try:
                for c in await js.consumers_info(s.config.name):
                    try:
                        await js.delete_consumer(s.config.name, c.name)
                    except Exception:
                        pass
                await js.delete_stream(s.config.name)
            except Exception:
                pass
        await nc.close()
    except Exception as e:
        _log(f"  NATS purge warning: {e}")

    # ── PostgreSQL ──
    _run(
        'PGPASSWORD=oracle_pass_2026 psql -h localhost -p 15432 -U oracle -d oracle '
        '-c "DELETE FROM ledger_stage_status; DELETE FROM ingestion_ledger;"',
        check=False,
    )

    # ── FalkorDB ──
    try:
        from falkordb import FalkorDB

        fdb = FalkorDB(host="localhost", port=17379)
        g = fdb.select_graph("oracle")
        g.delete()
    except Exception:
        pass

    # ── Qdrant ──
    try:
        import httpx

        async with httpx.AsyncClient() as client:
            try:
                await client.delete(
                    "http://localhost:16333/collections/oracle_embeddings",
                    timeout=10,
                )
            except Exception:
                pass
            await client.put(
                "http://localhost:16333/collections/oracle_embeddings",
                json={"vectors": {"size": EMBEDDING_DIM, "distance": "Cosine"}},
                timeout=10,
            )
            _log(f"  Qdrant collection oracle_embeddings created (dim={EMBEDDING_DIM})")
    except Exception as e:
        _log(f"  Qdrant init warning: {e}")


async def wait_for_stage_drain(
    js,
    stream: str,
    consumer_name: str,
    expected_total: int,
    phase_label: str,
    timeout_s: int = 300,
) -> dict:
    """Wait for a stream's consumer to drain all messages.

    Uses adaptive idle detection: the idle counter resets whenever progress
    is made OR when there are still pending messages (they may be stuck in
    NATS redelivery delay).  Only when completed is stagnant AND pending==0
    AND ack_pending==0 does the idle counter increment.
    """
    if expected_total <= 0:
        _log(f"  {phase_label}: nothing to drain (0 tasks)")
        return {"completed": 0, "rate": 0.0, "wall_seconds": 0.0}

    t0 = time.perf_counter()
    last_completed = 0
    idle_checks = 0
    started = False  # don't count idle until first progress

    while True:
        await asyncio.sleep(DRAIN_POLL_SECONDS)
        elapsed = time.perf_counter() - t0

        pending = await stream_pending(js, stream)
        ack_pending = await get_consumer_pending(js, stream, consumer_name)
        completed = expected_total - pending
        rate = completed / max(elapsed, 0.1)

        _log(
            f"  [{elapsed:.0f}s] {phase_label}: {completed}/{expected_total} done, "
            f"{pending} pending, {ack_pending} ack_pending, {rate:.1f}/s"
        )

        if completed > last_completed:
            # Progress made — reset idle counter
            started = True
            idle_checks = 0
        elif pending == 0 and ack_pending == 0 and started:
            # Truly idle — no messages left anywhere
            idle_checks += 1
        elif pending > 0:
            # Tasks pending but not completing — stuck in redelivery delay
            # Don't count as idle; they'll come back
            pass

        last_completed = completed

        if idle_checks >= DRAIN_IDLE_CHECKS:
            idle_s = idle_checks * DRAIN_POLL_SECONDS
            _log(f"  {phase_label} drained — idle for {idle_s}s")
            break
        if elapsed > timeout_s:
            _log(f"  {phase_label} timeout after {elapsed:.0f}s")
            break

    wall = time.perf_counter() - t0
    return {
        "wall_seconds": round(wall, 1),
        "completed": completed,
        "rate": round(completed / wall, 1) if wall > 0 else 0.0,
    }


async def purge_router_consumers(js, investigation_id: str) -> None:
    """Delete durable PipelineRouter consumers from oracle_results stream."""
    for durable_name in [
        f"pipeline-router-{investigation_id}",
        f"pipeline-router-extract-{investigation_id}",
    ]:
        try:
            await js.delete_consumer("oracle_results", durable_name)
        except Exception:
            pass


# ── phase runners ────────────────────────────────────────────────────────

async def phase_cpu(
    bus, ledger, js, pdf_paths, investigation_id, n_docs: int,
) -> dict:
    """Phase 1: Parse + Chunk.  No GPU services.  Returns phase stats."""
    from oracle.ingestion.dispatcher import FileDiscoveryDispatcher, PipelineRouter

    _log("\n" + "=" * 60)
    _log("PHASE 1: Parse + Chunk (CPU only)")
    _log("=" * 60)

    # Stop all GPU services
    for svc in ("gliner", "tei-emb", "coref", "relex"):
        ensure_gpu_service(svc, up=False)

    # Worker does only CPU stages
    set_worker_capabilities("parsing,chunking")
    await asyncio.sleep(3)

    # Dispatch parse tasks
    dispatcher = FileDiscoveryDispatcher(
        corpus_path=pdf_paths[0].parent.parent,
        ledger=ledger,
        bus=bus,
        investigation_id=investigation_id,
        max_files=n_docs,
        file_list=pdf_paths[:n_docs],
    )
    t0 = time.perf_counter()
    result = await dispatcher.dispatch()
    dispatch_s = time.perf_counter() - t0
    _log(f"  Dispatched {result['published']} parse tasks in {dispatch_s:.1f}s")

    # Purge stale router consumers BEFORE reading queue depths
    await purge_router_consumers(js, investigation_id)

    # Read parse queue depth BEFORE starting router
    parse_pending = await stream_pending(js, "oracle_ingestion")
    _log(f"  Pre-router: parse_pending={parse_pending}")

    # Start router — publishes chunking + embedding + extraction tasks downstream
    router = PipelineRouter(bus=bus, ledger=ledger, investigation_id=investigation_id)
    await router.start()

    # Wait for parse stream to drain first
    parse_stats = await wait_for_stage_drain(
        js, "oracle_ingestion", "worker-1-parsing",
        parse_pending, "parse", timeout_s=300,
    )

    # Now read chunk queue — router has been publishing chunk tasks from parse results
    await asyncio.sleep(2)
    chunk_pending = await stream_pending(js, "oracle_chunking")
    _log(f"  Post-parse drain: chunk_pending={chunk_pending}")

    chunk_stats = await wait_for_stage_drain(
        js, "oracle_chunking", "worker-1-chunking",
        chunk_pending, "chunk", timeout_s=300,
    )

    wall = time.perf_counter() - t0
    await router.stop()

    # Snapshot downstream queue depths (router published these)
    embed_pending = await stream_pending(js, "oracle_embedding")
    extract_pending = await stream_pending(js, "oracle_extraction")

    phase_stats = {
        "phase": "cpu",
        "wall_seconds": round(wall, 1),
        "dispatch_seconds": round(dispatch_s, 1),
        "dispatched": result["published"],
        "parse_completed": parse_stats["completed"],
        "chunk_completed": chunk_stats["completed"],
        "parse_rate": parse_stats["rate"],
        "chunk_rate": chunk_stats["rate"],
        "docs_per_sec": round(result["published"] / wall, 2) if wall > 0 else 0,
        "embed_tasks_queued": embed_pending,
        "extract_tasks_queued": extract_pending,
    }
    _log(f"  Phase 1 result: {json.dumps(phase_stats, indent=2)}")
    return phase_stats


async def phase_embed(
    bus, ledger, js, pdf_paths, investigation_id, n_docs: int,
) -> dict:
    """Phase 2: Embedding → Qdrant (TEI only).

    No PipelineRouter needed — embedding tasks were already published by
    Phase 1's router.  The worker consumes them directly from the
    oracle_embedding stream.
    """
    _log("\n" + "=" * 60)
    _log("PHASE 2: Embedding → Qdrant (TEI only)")
    _log("=" * 60)

    # Stop everything except TEI
    ensure_gpu_service("gliner", up=False)
    ensure_gpu_service("coref", up=False)
    ensure_gpu_service("relex", up=False)
    ensure_gpu_service("tei-emb", up=True)

    # Health-check TEI — model loading takes 30-60s
    if not await wait_for_gpu_service("http://localhost:7997/health", "TEI"):
        _log("  ERROR: TEI not ready — Phase 2 aborted")
        return {"phase": "embed", "wall_seconds": 0, "embed_completed": 0,
                "chunks_per_sec": 0.0, "error": "TEI not healthy"}

    set_worker_capabilities(
        "embedding",
        extra_env={"ORACLE_EMBED_CONCURRENT": "16"},
    )
    await asyncio.sleep(3)

    # Read queue depth — embedding tasks were published by Phase 1 router
    embed_pending_start = await stream_pending(js, "oracle_embedding")
    _log(f"  Embed tasks queued: {embed_pending_start}")

    t0 = time.perf_counter()
    embed_result = await wait_for_stage_drain(
        js, "oracle_embedding", "worker-1-embedding",
        embed_pending_start, "embed", timeout_s=900,
    )

    wall = time.perf_counter() - t0

    # Also track Qdrant docs via ledger for ground truth
    # Query Qdrant for actual vector count (cross-reference with FalkorDB)
    qdrant_count = await qdrant_vector_count()
    _log(f"  Qdrant vectors: {qdrant_count}")

    phase_stats = {
        "phase": "embed",
        "wall_seconds": round(wall, 1),
        "embed_completed": embed_result["completed"],
        "chunks_per_sec": embed_result["rate"],
        "qdrant_vectors": qdrant_count,
    }
    _log(f"  Phase 2 result: {json.dumps(phase_stats, indent=2)}")
    return phase_stats


async def phase_extract(
    bus, ledger, js, pdf_paths, investigation_id, n_docs: int,
) -> dict:
    """Phase 3: Extraction + Graph writes (GLiNER only; Relex DISABLED).

    A PipelineRouter is needed to convert extraction results → graph_writes
    tasks.  Relex is disabled via ORACLE_DISABLE_RELEX=1 so the router
    doesn't waste time on TCP connect timeouts.
    """
    _log("\n" + "=" * 60)
    _log("PHASE 3: Extraction → Graph (GLiNER only, Relex disabled)")
    _log("=" * 60)

    ensure_gpu_service("tei-emb", up=False)
    ensure_gpu_service("coref", up=False)
    ensure_gpu_service("relex", up=False)
    ensure_gpu_service("gliner", up=True)

    # Health-check GLiNER
    if not await wait_for_gpu_service("http://localhost:8001/health", "GLiNER"):
        _log("  ERROR: GLiNER not ready — Phase 3 aborted")
        return {"phase": "extract", "wall_seconds": 0, "extract_completed": 0,
                "extract_rate": 0.0, "graph_completed": 0, "graph_rate": 0.0,
                "docs_per_sec": 0.0, "error": "GLiNER not healthy"}

    # Disable Relex in the worker container — no TCP connect penalty
    set_worker_capabilities(
        "extraction,graph_writes",
        extra_env={
            "ORACLE_RELEX_URL": "",
            "ORACLE_DISABLE_RELEX": "1",
            "ORACLE_EXTRACT_CONCURRENT": "16",
            "ORACLE_GRAPH_CONCURRENT": "16",
        },
    )
    await asyncio.sleep(3)

    # Purge stale router consumers
    await purge_router_consumers(js, investigation_id)

    # Read queue depths BEFORE starting router
    extract_pending = await stream_pending(js, "oracle_extraction")
    _log(f"  Extract tasks queued: {extract_pending}")

    t0 = time.perf_counter()

    # Start router — converts extraction results into graph_writes tasks
    from oracle.ingestion.dispatcher import PipelineRouter

    router = PipelineRouter(bus=bus, ledger=ledger, investigation_id=investigation_id)
    await router.start()

    extract_result = await wait_for_stage_drain(
        js, "oracle_extraction", "worker-1-extraction",
        extract_pending, "extract", timeout_s=1800,
    )

    # Graph writes — give them time to complete after extraction finishes
    await asyncio.sleep(3)
    graph_pending = await stream_pending(js, "oracle_graph_writes")
    _log(f"  Graph write tasks queued: {graph_pending}")

    if graph_pending > 0:
        graph_result = await wait_for_stage_drain(
            js, "oracle_graph_writes", "worker-1-graph_writes",
            graph_pending, "graph", timeout_s=300,
        )
    else:
        graph_result = {"completed": 0, "rate": 0.0, "wall_seconds": 0.0}
        _log("  WARNING: No graph write tasks were queued")

    wall = time.perf_counter() - t0
    await router.stop()

    phase_stats = {
        "phase": "extract",
        "wall_seconds": round(wall, 1),
        "extract_completed": extract_result["completed"],
        "extract_rate": extract_result["rate"],
        "graph_completed": graph_result["completed"],
        "graph_rate": graph_result["rate"],
        "docs_per_sec": extract_result["rate"],
    }
    _log(f"  Phase 3 result: {json.dumps(phase_stats, indent=2)}")
    return phase_stats


async def qdrant_vector_count() -> int:
    """Count vectors in the oracle_embeddings collection."""
    try:
        from qdrant_client import QdrantClient
        client = QdrantClient(url="http://localhost:16333")
        info = client.count(collection_name="oracle_embeddings", exact=True)
        return info.count
    except Exception:
        return -1


async def falkordb_check() -> dict:
    """Count nodes and edges in FalkorDB."""
    _log("\n" + "=" * 60)
    _log("PHASE 4: FalkorDB verification")
    _log("=" * 60)

    result = {"documents": 0, "chunks": 0, "entities": 0, "edge_types": {}}
    try:
        from falkordb import FalkorDB

        fdb = FalkorDB(host="localhost", port=17379)
        g = fdb.select_graph("oracle")

        for label, key in [("Document", "documents"), ("Chunk", "chunks"), ("Entity", "entities")]:
            try:
                res = g.query(f"MATCH (n:{label}) RETURN count(n) AS c")
                if res.result_set:
                    result[key] = int(res.result_set[0][0])
            except Exception:
                pass

        try:
            res = g.query("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS c")
            for row in res.result_set:
                result["edge_types"][row[0]] = int(row[1])
        except Exception:
            pass

        total_edges = sum(result["edge_types"].values())
        typed = [t for t in result["edge_types"] if t not in ("RELATES_TO", "MENTIONED_IN", "CONTAINS")]
        result["total_edges"] = total_edges
        result["typed_edge_count"] = len(typed)
        result["typed_edge_types"] = typed

        # ── Diagnostics: verify chunk→document linkage ──
        try:
            res = g.query(
                "MATCH (d:Document)-[:CONTAINS]->(c:Chunk) "
                "RETURN count(d) AS docs_with_chunks, count(c) AS linked_chunks"
            )
            if res.result_set:
                result["docs_with_chunks"] = int(res.result_set[0][0])
                result["linked_chunks"] = int(res.result_set[0][1])
        except Exception:
            pass

        # Count chunks WITHOUT a parent document (orphaned chunks)
        try:
            res = g.query(
                "MATCH (c:Chunk) WHERE NOT (()-[:CONTAINS]->(c)) "
                "RETURN count(c) AS orphaned"
            )
            if res.result_set:
                result["orphaned_chunks"] = int(res.result_set[0][0])
        except Exception:
            pass

        # Check investigation-scoped doc count
        try:
            res = g.query(
                "MATCH (d:Document) WHERE d.investigation_id IS NOT NULL "
                "RETURN d.investigation_id AS iid, count(d) AS c ORDER BY c DESC LIMIT 5"
            )
            if res.result_set:
                result["docs_by_investigation"] = {
                    str(row[0]): int(row[1]) for row in res.result_set
                }
        except Exception:
            pass

    except Exception as e:
        result["error"] = str(e)

    _log(f"  Documents: {result['documents']}")
    _log(f"  Chunks: {result['chunks']}")
    _log(f"  Entities: {result['entities']}")
    _log(f"  Edges: {result.get('total_edges', 0)} (typed: {result.get('typed_edge_count', 0)})")
    if result.get("docs_with_chunks") is not None:
        _log(f"  Docs with chunks: {result['docs_with_chunks']} (linked chunks: {result.get('linked_chunks', 0)})")
    if result.get("orphaned_chunks"):
        _log(f"  Orphaned chunks: {result['orphaned_chunks']}")
    if result.get("docs_by_investigation"):
        _log(f"  Docs by investigation: {result['docs_by_investigation']}")
    return result


async def cleanup_consumers(js):
    """Delete durable consumers between phases to avoid 'consumer already bound'."""
    for stream in ["oracle_results"]:
        try:
            for c in await js.consumers_info(stream):
                try:
                    await js.delete_consumer(stream, c.name)
                except Exception:
                    pass
        except Exception:
            pass


# ── main ─────────────────────────────────────────────────────────────────

async def main():
    n_docs = 1000
    enforce = False
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--docs" and i + 1 < len(args):
            n_docs = int(args[i + 1])
        if a == "--enforce":
            enforce = True

    # ── Load manifest ──
    manifest_path = Path(__file__).resolve().parent / "corpus_manifest.json"
    if not manifest_path.exists():
        _log("ERROR: corpus_manifest.json not found. Run benchmarks/select_corpus.py first.")
        return

    manifest = json.loads(manifest_path.read_text())
    pdf_paths = [Path(p) for p in manifest["files"][:n_docs] if Path(p).exists()]
    if not pdf_paths:
        _log("ERROR: No PDFs found.")
        return
    n_docs = min(n_docs, len(pdf_paths))

    investigation_id = f"seq-gpu-{int(time.time())}"

    # ── Purge ──
    _log("Purging all state...")
    await purge_all_state()

    # ── Initialise bus + ledger (creates streams) ──
    from oracle.ingestion.nats_protocol import OracleNATSBus
    from oracle.ingestion.ledger import IngestionLedger

    nats_url = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
    nats_token = os.getenv("NATS_AUTH_TOKEN", "nats_auth_oracle")

    pg_user = os.getenv("POSTGRES_USER", "oracle")
    pg_pass = os.getenv("POSTGRES_PASSWORD", "oracle_pass_2026")
    pg_host = os.getenv("POSTGRES_HOST", "localhost")
    pg_port = os.getenv("POSTGRES_PORT", "15432")
    pg_db = os.getenv("POSTGRES_DB", "oracle")
    dsn = os.getenv(
        "POSTGRES_DSN",
        f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}",
    )

    bus = OracleNATSBus(url=nats_url, token=nats_token)
    await bus.connect()

    ledger = IngestionLedger(dsn=dsn)
    await ledger.initialize()

    # Separate JS connection for monitoring
    nc_mon, js = await nats_connect()

    _log(f"Sequential GPU benchmark — {n_docs} docs, investigation_id={investigation_id}")
    _log(f"Embedding dim: {EMBEDDING_DIM}")
    t_total_start = time.perf_counter()

    # Initialize all phase stats to safe defaults for the finally block
    cpu_stats: Dict[str, Any] = {}
    embed_stats: Dict[str, Any] = {}
    extract_stats: Dict[str, Any] = {}
    fdb_stats: Dict[str, Any] = {}

    try:
        # ── Phase 1: Parse + Chunk (CPU only) ──
        cpu_stats = await phase_cpu(bus, ledger, js, pdf_paths, investigation_id, n_docs)
        await cleanup_consumers(js)

        # ── Phase 2: Embedding (TEI only) ──
        embed_stats = await phase_embed(bus, ledger, js, pdf_paths, investigation_id, n_docs)
        await cleanup_consumers(js)

        # ── Phase 3: Extraction + Graph (GLiNER only) ──
        extract_stats = await phase_extract(bus, ledger, js, pdf_paths, investigation_id, n_docs)

        # ── Phase 4: FalkorDB check ──
        fdb_stats = await falkordb_check()

    except Exception as exc:
        _log(f"\nBENCHMARK FAILED: {exc}")
        traceback.print_exc()
    finally:
        await nc_mon.close()
        await bus.close()
        await ledger.close()

    t_total = time.perf_counter() - t_total_start

    # ── Final Report ──
    _log("\n" + "=" * 60)
    _log("SEQUENTIAL GPU BENCHMARK — RESULTS")
    _log("=" * 60)
    _log(f"  Total wall time:          {t_total:.0f}s ({t_total/60:.1f} min)")
    _log(f"  Docs processed:           {n_docs}")
    _log(f"")

    if cpu_stats:
        _log(f"  Phase 1 (CPU: parse+chunk):")
        _log(f"    Wall time:              {cpu_stats.get('wall_seconds', 0):.0f}s")
        _log(f"    Parse completed:        {cpu_stats.get('parse_completed', 0)} "
             f"({cpu_stats.get('parse_rate', 0):.1f}/s)")
        _log(f"    Chunk completed:        {cpu_stats.get('chunk_completed', 0)} "
             f"({cpu_stats.get('chunk_rate', 0):.1f}/s)")
        _log(f"    Throughput:             {cpu_stats.get('docs_per_sec', 0):.1f} docs/s")
        _log(f"    Embed tasks queued:     {cpu_stats.get('embed_tasks_queued', 0)}")
        _log(f"    Extract tasks queued:   {cpu_stats.get('extract_tasks_queued', 0)}")
        _log(f"")

    if embed_stats:
        _log(f"  Phase 2 (TEI: embed→Qdrant):")
        _log(f"    Wall time:              {embed_stats.get('wall_seconds', 0):.0f}s")
        _log(f"    Docs embedded:          {embed_stats.get('embed_completed', 0)}")
        _log(f"    Qdrant vectors:         {embed_stats.get('qdrant_vectors', 0)}")
        _log(f"    Throughput:             {embed_stats.get('chunks_per_sec', 0):.1f} docs/s")
        if embed_stats.get("error"):
            _log(f"    ERROR:                  {embed_stats['error']}")
        _log(f"")

    if extract_stats:
        _log(f"  Phase 3 (GLiNER: extract→graph):")
        _log(f"    Wall time:              {extract_stats.get('wall_seconds', 0):.0f}s")
        _log(f"    Chunks extracted:       {extract_stats.get('extract_completed', 0)} "
             f"({extract_stats.get('extract_rate', 0):.1f}/s)")
        _log(f"    Graph writes:           {extract_stats.get('graph_completed', 0)} "
             f"({extract_stats.get('graph_rate', 0):.1f}/s)")
        if extract_stats.get("error"):
            _log(f"    ERROR:                  {extract_stats['error']}")
        _log(f"")

    if fdb_stats:
        _log(f"  FalkorDB:")
        _log(f"    Documents:              {fdb_stats.get('documents', 0)}")
        _log(f"    Chunks:                 {fdb_stats.get('chunks', 0)}")
        _log(f"    Entities:               {fdb_stats.get('entities', 0)}")
        _log(f"    Total edges:            {fdb_stats.get('total_edges', 0)}")
        _log(f"    Typed edges:            {fdb_stats.get('typed_edge_count', 0)}")

    # Threshold check
    # 94% parse threshold: ~6% of the EFTA corpus is image-only PDFs
    parse_ok = cpu_stats.get("parse_completed", 0) >= n_docs * 0.94
    embed_ok = embed_stats.get("embed_completed", 0) >= cpu_stats.get("embed_tasks_queued", 0) * 0.95
    extract_ok = extract_stats.get("extract_completed", 0) >= cpu_stats.get("extract_tasks_queued", 0) * 0.90
    fdb_ok = fdb_stats.get("documents", 0) >= n_docs * 0.80
    all_ok = parse_ok and embed_ok and extract_ok and fdb_ok
    status = "PASS" if all_ok else "FAIL"
    _log(f"\n  Result: {status}")
    if not all_ok:
        _log(f"    Checks: parse_ok={parse_ok} embed_ok={embed_ok} extract_ok={extract_ok} fdb_ok={fdb_ok}")

    # Restore all GPU services
    _log("\nRestoring all GPU services...")
    for svc in ("tei-emb", "gliner", "coref", "relex"):
        ensure_gpu_service(svc, up=True)
    set_worker_capabilities("parsing,chunking,embedding,extraction,graph_writes")


if __name__ == "__main__":
    asyncio.run(main())
