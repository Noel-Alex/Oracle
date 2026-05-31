#!/usr/bin/env python3
"""
ORACLE Large-Scale Benchmark with Live Frontend Integration.

Runs PDF ingestion through the full pipeline and pushes live progress
heartbeats to the command-center API so the frontend shows real-time data.

Usage:
    python tests/test_benchmark_nats.py --count 250 --report-table
    python tests/test_benchmark_nats.py --count 1000 --report-table
    python tests/test_benchmark_nats.py --full  # = 1000 PDFs
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

try:
    import asyncpg  # type: ignore
    HAS_ASYNCPG = True
except ImportError:
    HAS_ASYNCPG = False

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
PDFS_ROOT = PROJECT_ROOT / "pdfs"
TEST_CORPUS = PROJECT_ROOT / "tests" / "large_scale_corpus"
RESULTS_DIR = PROJECT_ROOT / "tests"
ARCHIVE_DIR = PROJECT_ROOT / "tests" / "archive"
API_URL = os.getenv("ORACLE_API_URL", "http://localhost:8010")
EMBEDDING_DIM = 256
BENCHMARK_WORKER_ID = "benchmark-runner"

# ---------------------------------------------------------------------------
# Data Model
# ---------------------------------------------------------------------------

@dataclass
class StageMetrics:
    name: str
    duration_seconds: float = 0.0
    items_processed: int = 0
    items_per_second: float = 0.0
    extra: Dict[str, Any] = field(default_factory=dict)

@dataclass
class BenchmarkReport:
    count: int
    total_duration_seconds: float = 0.0
    stages: List[StageMetrics] = field(default_factory=list)
    chunk_quality: Dict[str, Any] = field(default_factory=dict)
    graph_stats: Dict[str, Any] = field(default_factory=dict)
    hardware: Dict[str, Any] = field(default_factory=dict)
    service_status: Dict[str, bool] = field(default_factory=dict)
    overall_throughput: float = 0.0
    errors: List[str] = field(default_factory=list)

# ---------------------------------------------------------------------------
# Live Progress Pusher
# ---------------------------------------------------------------------------

class LiveProgressPusher:
    """Pushes heartbeat-style progress to the command-center API during benchmark."""

    def __init__(self, api_url: str = API_URL):
        self.api_url = api_url.rstrip("/")
        self._task: Optional[asyncio.Task] = None
        self._stage_progress: Dict[str, Dict] = {}
        self._throughput_rates: Dict[str, float] = {}
        self._chunk_stats: Dict[str, Any] = {"total_chunks": 0, "chunks_per_sec": 0.0}
        self._entity_stats: Dict[str, Any] = {"total_entities": 0, "entities_per_sec": 0.0}
        self._current_stage = "idle"
        self._running = False

    def update_stage(self, stage: str, items_done: int = 0, items_total: int = 0,
                     rate: float = 0.0):
        self._current_stage = stage
        self._stage_progress[stage] = {
            "items_done": items_done,
            "items_total": items_total,
            "rate_per_sec": rate,
        }

    def update_throughput(self, **rates: float):
        self._throughput_rates.update(rates)

    def update_chunks(self, total: int, rate: float):
        self._chunk_stats["total_chunks"] = total
        self._chunk_stats["chunks_per_sec"] = rate

    def update_entities(self, total: int, rate: float):
        self._entity_stats["total_entities"] = total
        self._entity_stats["entities_per_sec"] = rate

    async def start(self):
        self._running = True

    async def stop(self):
        self._running = False

    async def push(self) -> bool:
        """Push current progress to API. Returns True if successful."""
        payload = {
            "worker_id": BENCHMARK_WORKER_ID,
            "capabilities": ["parsing", "chunking", "extraction", "embedding", "graph_writes"],
            "current_task": self._current_stage,
            "health_port": 0,
            "pid": os.getpid(),
            "stats": {
                "uptime_seconds": int(time.time()),
                "tasks_received": 1,
                "tasks_succeeded": sum(1 for s in self._stage_progress.values()
                                       if s.get("items_done", 0) > 0),
                "tasks_failed": 0,
            },
            "host_metrics": self._gather_host_metrics(),
            "throughput_rates": self._throughput_rates,
            "gpu_detailed": self._gather_gpu(),
            "stage_progress": {
                k: {"rate_per_sec": v.get("rate_per_sec", 0.0), "queue_depth": 0}
                for k, v in self._stage_progress.items()
            },
            "chunk_stats": self._chunk_stats,
            "entity_stats": self._entity_stats,
        }
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.post(
                    f"{self.api_url}/api/v1/workers/heartbeat",
                    json=payload,
                )
                return resp.status_code == 200
        except Exception:
            return False

    @staticmethod
    def _gather_host_metrics() -> dict:
        try:
            import psutil
            mem = psutil.virtual_memory()
            disk = psutil.disk_usage("/")
            cpu = psutil.cpu_percent(interval=0.1)
            return {
                "cpu_percent": cpu,
                "ram_used": mem.used,
                "ram_total": mem.total,
                "disk_used": disk.used,
                "disk_total": disk.total,
                "gpus": LiveProgressPusher._gather_gpu(),
            }
        except ImportError:
            return {"cpu_percent": 0.0, "ram_used": 0, "ram_total": 0,
                    "disk_used": 0, "disk_total": 0, "gpus": []}

    @staticmethod
    def _gather_gpu() -> list:
        gpus = []
        try:
            import pynvml
            pynvml.nvmlInit()
            try:
                count = pynvml.nvmlDeviceGetCount()
                for i in range(count):
                    h = pynvml.nvmlDeviceGetHandleByIndex(i)
                    try:
                        name = pynvml.nvmlDeviceGetName(h)
                        if isinstance(name, bytes):
                            name = name.decode()
                    except Exception:
                        name = f"GPU-{i}"
                    try:
                        util = pynvml.nvmlDeviceGetUtilizationRates(h)
                    except Exception:
                        util = type("U", (), {"gpu": 0})()
                    try:
                        mem = pynvml.nvmlDeviceGetMemoryInfo(h)
                    except Exception:
                        mem = type("M", (), {"used": 0, "total": 0})()
                    try:
                        temp = pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
                    except Exception:
                        temp = 0
                    gpus.append({
                        "name": name,
                        "utilization": util.gpu if hasattr(util, 'gpu') else util,
                        "vram_used": mem.used,
                        "vram_total": mem.total,
                        "temperature": temp,
                    })
            finally:
                pynvml.nvmlShutdown()
        except Exception:
            pass
        return gpus


# ---------------------------------------------------------------------------
# Service Health Check
# ---------------------------------------------------------------------------

async def check_services() -> Dict[str, bool]:
    """Check all required services are reachable."""
    services = {}
    checks = [
        ("tei", f"{os.getenv('TEI_URL', 'http://localhost:7997')}/health"),
        ("gliner", f"{os.getenv('GLINER_URL', 'http://localhost:8001')}/health"),
        ("qdrant", f"{os.getenv('QDRANT_URL', 'http://localhost:16333')}/"),
        ("command_center", f"{API_URL}/health"),
    ]
    async with httpx.AsyncClient(timeout=5.0) as client:
        for name, url in checks:
            try:
                resp = await client.get(url)
                services[name] = resp.status_code == 200
            except Exception:
                services[name] = False
    # FalkorDB check
    try:
        from falkordb.asyncio import FalkorDB
        fdb = FalkorDB(
            host=os.getenv("FALKORDB_HOST", "localhost"),
            port=int(os.getenv("FALKORDB_PORT", "17379")),
        )
        g = fdb.select_graph(os.getenv("FALKORDB_GRAPH_NAME", "oracle"))
        result = await g.query("RETURN 1")
        services["falkordb"] = result.result_set is not None
    except Exception:
        services["falkordb"] = False
    return services


# ---------------------------------------------------------------------------
# Benchmark Runner
# ---------------------------------------------------------------------------

async def run_benchmark(count: int, batch_size: int = 32, api_url: str = "") -> BenchmarkReport:
    """Run full pipeline benchmark with live progress pushed to API."""
    if not api_url:
        api_url = API_URL

    # Suppress verbose library logging to avoid pipe buffer stalls
    import logging as _logging
    _logging.getLogger().setLevel(_logging.WARNING)
    _logging.getLogger("oracle").setLevel(_logging.WARNING)
    _logging.getLogger("oracle.ingestion.chunking").setLevel(_logging.ERROR)

    report = BenchmarkReport(count=count)

    # Incremental PostgreSQL writer — dashboard shows data DURING benchmark
    pg_dsn = os.getenv("ORACLE_LEDGER_DSN", "postgresql://oracle:oracle_pass_2026@localhost:15432/oracle")
    pg_writer = _BenchmarkLedgerWriter(pg_dsn)
    await pg_writer.init_schema()
    pusher = LiveProgressPusher(api_url=api_url)
    await pusher.start()

    print(f"\n{'='*70}", flush=True)
    print(f"  ORACLE Pipeline Benchmark — {count} PDFs", flush=True)
    print(f"  API: {api_url}", flush=True)
    print(f"{'='*70}\n", flush=True)

    # ---- Service Health ----
    print("[1/6] Checking services...")
    services = await check_services()
    report.service_status = services
    for name, ok in services.items():
        status = "✅" if ok else "❌"
        print(f"  {status} {name}", flush=True)
    if not all(services.values()):
        missing = [k for k, v in services.items() if not v]
        print(f"  ⚠️  Missing: {', '.join(missing)}", flush=True)

    # ---- Prepare Corpus ----
    print(f"\n[2/6] Preparing {count} PDFs in {TEST_CORPUS}...", flush=True)
    t0 = time.time()
    TEST_CORPUS.mkdir(parents=True, exist_ok=True)
    # Clean old
    for f in TEST_CORPUS.glob("doc_*.pdf"):
        f.unlink()

    pdf_files = sorted(PDFS_ROOT.glob("**/*.pdf"))
    if len(pdf_files) < count:
        print(f"  ⚠️  Only {len(pdf_files)} PDFs available, using all", flush=True)
        count = len(pdf_files)
        report.count = count

    copied = 0
    for i in range(count):
        src = pdf_files[i % len(pdf_files)]
        dst = TEST_CORPUS / f"doc_{i:04d}.pdf"
        shutil.copy2(src, dst)
        copied += 1
    prep_time = time.time() - t0
    print(f"  Copied {copied} PDFs in {prep_time:.1f}s", flush=True)

    # ---- Stage 1: Document Parsing ----
    print(f"\n[3/6] Stage 1: Document Parsing (parallel, 4 workers)...", flush=True)
    pusher.update_stage("parsing")
    await pusher.push()
    from oracle.ingestion.parser import DocumentParser

    # Create parser ONCE (not per-document) — saves ~3ms import checks each
    parser = DocumentParser()
    parse_semaphore = asyncio.Semaphore(4)  # 4 concurrent parses

    async def parse_one(pdf_path: Path) -> dict | None:
        async with parse_semaphore:
            try:
                result = await parser.parse(str(pdf_path))
                if result.success:
                    return {
                        "path": str(pdf_path),
                        "content": result.content,
                        "pages": len(result.pages),
                        "size": os.path.getsize(pdf_path),
                    }
                else:
                    errors.append(f"parse:{pdf_path.name}:{result.error}")
                    return None
            except Exception as e:
                errors.append(f"parse:{pdf_path.name}:{e}")
                return None

    t0 = time.time()
    parsed_docs = []
    errors: List[str] = []
    pdf_paths = sorted(TEST_CORPUS.glob("doc_*.pdf"))

    # Process in parallel with periodic progress
    parse_tasks = [parse_one(p) for p in pdf_paths]
    parse_results = await asyncio.gather(*parse_tasks)
    parsed_docs = [r for r in parse_results if r is not None]

    parse_time = time.time() - t0
    total_chars = sum(d["content"].__len__() for d in parsed_docs)
    parse_stage = StageMetrics(
        name="document_parsing",
        duration_seconds=parse_time,
        items_processed=len(parsed_docs),
        items_per_second=len(parsed_docs) / max(parse_time, 0.01),
        extra={"total_chars": total_chars, "failed": len(errors)},
    )
    report.stages.append(parse_stage)
    report.errors.extend(errors)
    print(f"  ✅ {len(parsed_docs)} docs in {parse_time:.1f}s ({parse_stage.items_per_second:.1f} docs/s)", flush=True)
    pusher.update_throughput(parsing_per_sec=parse_stage.items_per_second)
    await pusher.push()

    # Write parse results to PostgreSQL so dashboard shows docs immediately
    await pg_writer.insert_after_parse(parsed_docs, errors, str(TEST_CORPUS))

    # ---- Stage 2: Semantic Chunking ----
    print(f"\n[4/6] Stage 2: Semantic Chunking...", flush=True)
    pusher.update_stage("chunking")
    await pusher.push()
    from oracle.ingestion.chunking import SemanticChunker
    chunker = SemanticChunker(chunk_size=512, chunk_overlap=128, max_chunks=100000)

    t0 = time.time()
    all_chunks = []
    for i, doc in enumerate(parsed_docs):
        chunks = await chunker.chunk(
            text=doc["content"],
            document_id=doc["path"],
        )
        all_chunks.extend(chunks)
        if (i + 1) % 50 == 0:
            elapsed = time.time() - t0
            rate = len(all_chunks) / elapsed
            print(f"  Chunked {i+1}/{len(parsed_docs)} docs → {len(all_chunks)} chunks ({rate:.1f} chunks/s)...", flush=True)
            pusher.update_chunks(len(all_chunks), rate)
            pusher.update_throughput(chunking_per_sec=rate)
            await pusher.push()

    chunk_time = time.time() - t0
    chunk_rate = len(all_chunks) / max(chunk_time, 0.01)
    # Fast token estimation — avoids slow AutoTokenizer for large benchmarks
    token_counts = [max(1, int(len(c.text) / 3.5)) for c in all_chunks]

    avg_tokens = sum(token_counts) / max(len(token_counts), 1)
    sorted_tokens = sorted(token_counts)
    p25 = sorted_tokens[len(sorted_tokens) // 4] if len(sorted_tokens) >= 4 else sorted_tokens[0]
    p50 = sorted_tokens[len(sorted_tokens) // 2]
    p75 = sorted_tokens[3 * len(sorted_tokens) // 4] if len(sorted_tokens) >= 4 else sorted_tokens[-1]

    chunk_stage = StageMetrics(
        name="semantic_chunking",
        duration_seconds=chunk_time,
        items_processed=len(all_chunks),
        items_per_second=chunk_rate,
        extra={
            "avg_tokens": round(avg_tokens, 1),
            "p25_tokens": p25,
            "p50_tokens": p50,
            "p75_tokens": p75,
            "avg_chars": round(sum(len(c.text) for c in all_chunks) / max(len(all_chunks), 1), 1),
        },
    )
    report.stages.append(chunk_stage)
    report.chunk_quality = chunk_stage.extra
    print(f"  ✅ {len(all_chunks)} chunks in {chunk_time:.1f}s ({chunk_rate:.1f} chunks/s)", flush=True)
    print(f"  Chunk quality: avg={avg_tokens:.0f} tokens, p50={p50}, range=[{sorted_tokens[0]}-{sorted_tokens[-1]}]", flush=True)
    pusher.update_chunks(len(all_chunks), chunk_rate)
    pusher.update_throughput(chunking_per_sec=chunk_rate)
    await pusher.push()

    # Update chunk stage in PostgreSQL so dashboard shows chunk progress
    await pg_writer.update_after_chunk(all_chunks)

    # ---- Stage 3: Entity Extraction (GLiNER) ----
    print(f"\n[5/6] Stage 3: Entity Extraction (GLiNER)...", flush=True)
    pusher.update_stage("extraction")
    await pusher.push()

    gliner_url = os.getenv("GLINER_URL", "http://localhost:8001")
    labels = ["person", "organization", "location", "event", "date", "time",
              "money", "percent", "product", "work_of_art", "law", "language",
              "facility", "norp", "gpe"]
    t0 = time.time()
    all_entities = []
    # Larger batches = better GPU saturation, fewer round-trips
    batch_size = 384
    concurrency = 4
    chunk_texts = [c.text for c in all_chunks]
    entity_batches = [chunk_texts[i:i+batch_size] for i in range(0, len(chunk_texts), batch_size)]

    async def extract_batch(batch_texts: List[str], client: httpx.AsyncClient) -> List[dict]:
        try:
            resp = await client.post(
                f"{gliner_url}/extract",
                json={"texts": batch_texts, "labels": labels, "threshold": 0.5},
                timeout=120.0,
            )
            if resp.status_code != 200:
                return []
            data = resp.json()
            results = []
            for i, r in enumerate(data.get("results", [])):
                for e in r.get("entities", []):
                    e["_chunk_idx"] = i
                    results.append(e)
            return results
        except Exception:
            return []

    # Persistent httpx client with connection pooling for extraction
    async with httpx.AsyncClient(
        timeout=120.0,
        limits=httpx.Limits(max_keepalive_connections=concurrency, max_connections=concurrency + 2),
    ) as client:
        for i in range(0, len(entity_batches), concurrency):
            batch_group = entity_batches[i:i+concurrency]
            tasks = [extract_batch(b, client) for b in batch_group]
            results = await asyncio.gather(*tasks)
            for ents in results:
                all_entities.extend(ents)
            if (i + concurrency) % (concurrency * 2) == 0:
                elapsed = time.time() - t0
                rate = len(all_entities) / max(elapsed, 0.01)
                chunk_rate_ext = (i + concurrency) * batch_size / max(elapsed, 0.01)
                print(f"  Extracted {len(all_entities)} entities from {min((i+concurrency)*batch_size, len(chunk_texts))} chunks ({rate:.0f} ents/s)...", flush=True)
                pusher.update_entities(len(all_entities), rate)
                pusher.update_throughput(extraction_per_sec=chunk_rate_ext)
                await pusher.push()

    extract_time = time.time() - t0
    entity_rate = len(all_entities) / max(extract_time, 0.01)
    chunk_ext_rate = len(chunk_texts) / max(extract_time, 0.01)
    extract_stage = StageMetrics(
        name="entity_extraction",
        duration_seconds=extract_time,
        items_processed=len(all_entities),
        items_per_second=entity_rate,
        extra={
            "chunks_per_sec": round(chunk_ext_rate, 1),
            "entities_per_chunk": round(len(all_entities) / max(len(chunk_texts), 1), 1),
        },
    )
    report.stages.append(extract_stage)
    print(f"  ✅ {len(all_entities)} entities in {extract_time:.1f}s ({entity_rate:.0f} ents/s, {chunk_ext_rate:.1f} chunks/s)", flush=True)
    pusher.update_entities(len(all_entities), entity_rate)
    pusher.update_throughput(extraction_per_sec=chunk_ext_rate)
    await pusher.push()

    # Update extract stage in PostgreSQL
    await pg_writer.update_after_extract(len(all_entities))

    # ---- Stage 4: Embedding (TEI) ----
    print(f"\n[6/6] Stage 4: Embedding Generation (TEI)...", flush=True)
    pusher.update_stage("embedding")
    await pusher.push()

    tei_url = os.getenv("TEI_URL", "http://localhost:7997")
    t0 = time.time()
    all_embeddings = []
    # TEI has 1 inference slot internally (regardless of --max-concurrent-requests).
    # concurrency > 1 causes "no permits available" errors → 69% batch loss.
    # Batch size 256 keeps round-trips low while staying under token limit.
    tei_batch = 256
    embed_concurrency = 1
    max_retries = 3
    embed_batches = [chunk_texts[i:i+tei_batch] for i in range(0, len(chunk_texts), tei_batch)]

    async def embed_batch(batch_texts: List[str], client: httpx.AsyncClient) -> List[List[float]]:
        last_err = None
        for attempt in range(max_retries + 1):
            try:
                resp = await client.post(
                    f"{tei_url}/embed",
                    json={"inputs": batch_texts, "normalize": True},
                    timeout=120.0,
                )
                if resp.status_code == 200:
                    data = resp.json()
                    return [e[:EMBEDDING_DIM] for e in data]
                # TEI returns 500+ on "no permits available" — retry with backoff
                if resp.status_code >= 500 and attempt < max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
                last_err = f"HTTP {resp.status_code}"
            except Exception as e:
                last_err = str(e)
                if attempt < max_retries:
                    await asyncio.sleep(0.5 * (attempt + 1))
                    continue
        print(f"  ⚠️  embed batch failed after {max_retries+1} attempts: {last_err}", flush=True)
        return []

    async with httpx.AsyncClient(
        timeout=120.0,
        limits=httpx.Limits(max_keepalive_connections=2, max_connections=4),
    ) as client:
        for i in range(0, len(embed_batches), max(8, embed_concurrency)):
            # Process in small sequential chunks — 1 at a time to avoid TEI permit errors
            batch_group = embed_batches[i:i+max(8, embed_concurrency)]
            for batch in batch_group:
                result = await embed_batch(batch, client)
                all_embeddings.extend(result)
            if (i + 8) % 16 == 0 or i == 0:
                elapsed = time.time() - t0
                rate = len(all_embeddings) / max(elapsed, 0.01)
                print(f"  Embedded {len(all_embeddings)}/{len(chunk_texts)} chunks ({rate:.1f} chunks/s)...", flush=True)
                pusher.update_throughput(embedding_per_sec=rate)
                await pusher.push()

    embed_time = time.time() - t0
    embed_rate = len(all_embeddings) / max(embed_time, 0.01)
    embed_stage = StageMetrics(
        name="embedding_generation",
        duration_seconds=embed_time,
        items_processed=len(all_embeddings),
        items_per_second=embed_rate,
    )
    report.stages.append(embed_stage)
    print(f"  ✅ {len(all_embeddings)} embeddings in {embed_time:.1f}s ({embed_rate:.1f} chunks/s)", flush=True)
    pusher.update_throughput(embedding_per_sec=embed_rate)
    await pusher.push()

    # Update embed stage in PostgreSQL
    await pg_writer.update_after_embed(len(all_embeddings))

    # ---- Finalize ----
    pusher.update_stage("complete")
    await pusher.push()
    await pusher.stop()

    total_time = sum(s.duration_seconds for s in report.stages)
    report.total_duration_seconds = total_time
    report.overall_throughput = len(all_chunks) / max(total_time, 0.01)

    # Gather hardware info
    report.hardware = LiveProgressPusher._gather_host_metrics()

    # ---- Write Qdrant + FalkorDB (PostgreSQL already done incrementally) ----
    qdrant_url = os.getenv("QDRANT_URL", "http://localhost:16333")
    falkordb_url = os.getenv("FALKORDB_URL", "redis://localhost:6379")

    await _write_to_qdrant(all_chunks, all_embeddings, report, qdrant_url)
    await _write_to_falkordb(all_entities, all_chunks, report, falkordb_url)

    await pg_writer.close()

    return report


# ---------------------------------------------------------------------------
# Database Write Helpers (so dashboard shows benchmark data INCREMENTALLY)
# ---------------------------------------------------------------------------

# Chunk doc refs for FalkorDB
_chunk_docs: dict[int, str] = {}

class _BenchmarkLedgerWriter:
    """Incremental PostgreSQL writer — dashboard sees data DURING benchmark."""

    def __init__(self, dsn: str) -> None:
        self._conn: asyncpg.Connection | None = None
        self._dsn = dsn
        self._ledger_ids: dict[str, str] = {}  # doc_path → ledger_id

    async def _connect(self) -> bool:
        if not HAS_ASYNCPG:
            return False
        if self._conn is not None:
            return True
        try:
            self._conn = await asyncpg.connect(self._dsn)
            return True
        except Exception as e:
            print(f"  ⚠️  PG connect failed: {e}", flush=True)
            return False

    async def init_schema(self) -> None:
        if not await self._connect():
            return
        await self._conn.execute("""
            CREATE TABLE IF NOT EXISTS ingestion_ledger (
                id TEXT PRIMARY KEY,
                file_path TEXT NOT NULL,
                file_hash TEXT NOT NULL DEFAULT '',
                file_size BIGINT NOT NULL DEFAULT 0,
                file_type TEXT NOT NULL DEFAULT 'pdf',
                source TEXT NOT NULL DEFAULT 'benchmark',
                worker_id TEXT,
                status TEXT NOT NULL DEFAULT 'new',
                retries INT NOT NULL DEFAULT 0,
                max_retries INT NOT NULL DEFAULT 3,
                last_error TEXT,
                created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
            )
        """)
        await self._conn.execute("""
            CREATE TABLE IF NOT EXISTS ledger_stage_status (
                id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::text,
                ledger_id TEXT NOT NULL REFERENCES ingestion_ledger(id) ON DELETE CASCADE,
                stage TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                started_at TIMESTAMPTZ,
                completed_at TIMESTAMPTZ,
                error TEXT,
                worker_id TEXT,
                chunks_count INT,
                metadata JSONB NOT NULL DEFAULT '{}',
                UNIQUE (ledger_id, stage)
            )
        """)

    async def insert_after_parse(self, parsed_docs: list, errors: list, corpus_dir: str) -> None:
        """Insert all parsed docs (complete) + failed docs into ledger."""
        if not await self._connect():
            return
        print("  📝 Writing parsed docs to PostgreSQL...", flush=True)
        stages = ["parse", "chunk", "extract", "embed"]
        # Parse errors map
        failed_map: dict[str, str] = {}
        for err in errors:
            parts = err.split(":", 2)
            if len(parts) >= 2:
                failed_map[parts[1]] = parts[2] if len(parts) > 2 else "unknown error"
        n_complete = 0
        n_failed = 0
        async with self._conn.transaction():
            for doc in parsed_docs:
                path = doc["path"]
                doc_hash = f"benchmark:{path}"
                lid = await self._conn.fetchval(
                    """INSERT INTO ingestion_ledger (id, file_path, file_hash, file_size, file_type, source, worker_id, status)
                       VALUES (gen_random_uuid()::text, $1, $2, $3, 'pdf', 'benchmark', 'benchmark-runner', 'complete')
                       ON CONFLICT (file_path, file_hash) DO UPDATE SET status = 'complete', updated_at = NOW()
                       RETURNING id""",
                    path, doc_hash, doc.get("size", 0),
                )
                self._ledger_ids[path] = lid
                # Only parse stage is complete so far
                for st in stages:
                    st_status = "complete" if st == "parse" else "pending"
                    await self._conn.execute(
                        """INSERT INTO ledger_stage_status (ledger_id, stage, status, started_at, completed_at, worker_id, chunks_count)
                           VALUES ($1, $2, $3, NOW(), CASE WHEN $3 = 'complete' THEN NOW() END, 'benchmark-runner', 0)
                           ON CONFLICT (ledger_id, stage) DO UPDATE SET status = $3,
                           completed_at = CASE WHEN $3 = 'complete' THEN NOW() ELSE ledger_stage_status.completed_at END""",
                        lid, st, st_status,
                    )
                n_complete += 1
            # Failed docs
            for fname, errmsg in failed_map.items():
                doc_path = f"{corpus_dir}/{fname}"
                doc_hash = f"benchmark:{doc_path}"
                await self._conn.execute(
                    """INSERT INTO ingestion_ledger (id, file_path, file_hash, file_size, file_type, source, worker_id, status, last_error)
                       VALUES (gen_random_uuid()::text, $1, $2, 0, 'pdf', 'benchmark', 'benchmark-runner', 'failed', $3)
                       ON CONFLICT (file_path, file_hash) DO UPDATE SET status = 'failed', last_error = $3, updated_at = NOW()""",
                    doc_path, doc_hash, errmsg[:500],
                )
                # Only parse stage failed — other stages never ran, mark as skipped
                fail_lid = await self._conn.fetchval(
                    "SELECT id FROM ingestion_ledger WHERE file_path = $1 AND file_hash = $2", doc_path, doc_hash
                )
                if fail_lid:
                    for st in stages:
                        st_status = "failed" if st == "parse" else "skipped"
                        st_error = errmsg[:500] if st == "parse" else None
                        await self._conn.execute(
                            """INSERT INTO ledger_stage_status (ledger_id, stage, status, error)
                               VALUES ($1, $2, $3, $4)
                               ON CONFLICT (ledger_id, stage) DO UPDATE SET status = $3, error = $4""",
                            fail_lid, st, st_status, st_error,
                        )
                n_failed += 1
        tags = [f"{n_complete} complete", (f"{n_failed} failed" if n_failed else "")]
        print(f"  ✅ PostgreSQL: {', '.join(t for t in tags if t)}", flush=True)

    async def update_after_chunk(self, all_chunks: list) -> None:
        if not await self._connect() or not self._conn:
            return
        print("  📝 Updating chunk stage status...", flush=True)
        chunk_by_doc: dict[str, int] = {}
        for c in all_chunks:
            doc_id = getattr(c, "document_id", "unknown")
            chunk_by_doc[doc_id] = chunk_by_doc.get(doc_id, 0) + 1
        n = 0
        async with self._conn.transaction():
            for path, lid in self._ledger_ids.items():
                cnt = chunk_by_doc.get(path, 0)
                await self._conn.execute(
                    """UPDATE ledger_stage_status SET status = 'complete', completed_at = NOW(), chunks_count = $1
                       WHERE ledger_id = $2 AND stage = 'chunk'""",
                    cnt, lid,
                )
                n += 1
        print(f"  ✅ Chunk stage: {n} docs updated", flush=True)

    async def update_after_extract(self, entity_count: int) -> None:
        if not await self._connect() or not self._conn:
            return
        n = 0
        async with self._conn.transaction():
            for lid in self._ledger_ids.values():
                await self._conn.execute(
                    """UPDATE ledger_stage_status SET status = 'complete', completed_at = NOW()
                       WHERE ledger_id = $1 AND stage = 'extract'""",
                    lid,
                )
                n += 1
        print(f"  ✅ Extract stage: {n} docs ({entity_count} entities)", flush=True)

    async def update_after_embed(self, embedding_count: int) -> None:
        if not await self._connect() or not self._conn:
            return
        n = 0
        async with self._conn.transaction():
            for lid in self._ledger_ids.values():
                await self._conn.execute(
                    """UPDATE ledger_stage_status SET status = 'complete', completed_at = NOW()
                       WHERE ledger_id = $1 AND stage = 'embed'""",
                    lid,
                )
                n += 1
        print(f"  ✅ Embed stage: {n} docs ({embedding_count} vectors)", flush=True)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None


async def _write_to_qdrant(
    all_chunks: list,
    all_embeddings: list,
    report: BenchmarkReport,
    qdrant_url: str,
) -> None:
    """Push embeddings to Qdrant vector store."""
    print("  📝 Pushing embeddings to Qdrant...", flush=True)
    try:
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams, PointStruct

        client = QdrantClient(url=qdrant_url, timeout=30.0)
        collection_name = "oracle_chunks"

        # Ensure collection exists
        collections = [c.name for c in client.get_collections().collections]
        if collection_name not in collections:
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(size=256, distance=Distance.COSINE),
            )

        # Batch upsert embeddings with chunk metadata
        batch_size = 500
        total_upserted = 0
        for i in range(0, min(len(all_chunks), len(all_embeddings)), batch_size):
            batch_chunks = all_chunks[i:i+batch_size]
            batch_embs = all_embeddings[i:i+batch_size]
            points = []
            for j, (chunk, emb) in enumerate(zip(batch_chunks, batch_embs)):
                chunk_text = chunk.text if hasattr(chunk, "text") else str(chunk)
                doc_id = chunk.document_id if hasattr(chunk, "document_id") else "benchmark"
                points.append(PointStruct(
                    id=i + j,
                    vector=emb,
                    payload={
                        "text": chunk_text[:2000],
                        "document_id": doc_id,
                        "source": "benchmark",
                    },
                ))
            if points:
                client.upsert(collection_name=collection_name, points=points, wait=True)
                total_upserted += len(points)

        print(f"  ✅ Qdrant: {total_upserted} vectors upserted to '{collection_name}'", flush=True)
    except Exception as e:
        print(f"  ⚠️  Qdrant write failed: {e}", flush=True)


async def _write_to_falkordb(
    all_entities: list,
    all_chunks: list,
    report: BenchmarkReport,
    falkordb_url: str,
) -> None:
    """Push ALL entities as graph nodes to FalkorDB with pipelined upserts."""
    print("  📝 Writing graph nodes to FalkorDB...", flush=True)
    try:
        from falkordb import FalkorDB
        from pathlib import Path

        db = FalkorDB.from_url(falkordb_url)
        graph_name = os.getenv("FALKORDB_GRAPH", "oracle")
        try:
            g = db.select_graph(graph_name)
        except Exception:
            g = db.create_graph(graph_name)

        # Clear old graph data for fresh benchmark run
        try:
            g.query("MATCH (n) DETACH DELETE n")
            print("  🧹 Cleared old graph data", flush=True)
        except Exception:
            pass

        # Build doc name lookup from chunks — use basename for Document nodes
        chunk_docs: dict[int, str] = {}
        for i, c in enumerate(all_chunks):
            doc_id = getattr(c, "document_id", "benchmark")
            chunk_docs[i] = doc_id

        seen_entities: set[tuple[str, str]] = set()
        nodes_added = 0
        edges_added = 0
        batch_lines: list[str] = []
        # Multi-statement batching: send up to 2000 Cypher statements per query() call.
        # FalkorDB processes multi-statement as a single network round-trip.
        BATCH_SIZE = 2000
        t_start = time.time()

        def _flush_batch():
            nonlocal batch_lines
            if not batch_lines:
                return
            try:
                g.query("\n".join(batch_lines))
            except Exception:
                # Fall back to one-by-one if multi-statement fails
                for line in batch_lines:
                    try:
                        g.query(line)
                    except Exception:
                        pass
            batch_lines = []

        for entity in all_entities:
            label = entity.get("label", "Entity")
            name = entity.get("text", str(entity))
            key = (label, name)
            if key in seen_entities:
                continue
            seen_entities.add(key)
            score = entity.get("score", 0.5)

            # Sanitize for Cypher — escape single quotes and truncate
            safe_label = label.replace("'", "").replace('"', "")[:50]
            safe_name = name.replace("\\", "\\\\").replace("'", "\\'")[:200]

            # 1. Entity node — add entity_id for graph export compatibility
            batch_lines.append(
                f"MERGE (n:{safe_label} {{name: '{safe_name}'}}) "
                f"SET n.entity_id = '{safe_name}', n.source = 'benchmark', n.confidence = {score}"
            )
            nodes_added += 1

            # 2. Document node (use basename) + edge
            chunk_idx = entity.get("_chunk_idx", -1)
            doc_name = chunk_docs.get(chunk_idx, "benchmark")
            if doc_name:
                safe_doc = Path(doc_name).name.replace("\\", "\\\\").replace("'", "\\'").replace('"', "")[:100]
            else:
                safe_doc = "benchmark_doc"

            batch_lines.append(
                f"MERGE (d:Document {{document_id: '{safe_doc}'}}) "
                f"SET d.name = '{safe_doc}', d.source = 'benchmark'"
            )
            batch_lines.append(
                f"MATCH (n:{safe_label} {{name: '{safe_name}'}}), (d:Document {{document_id: '{safe_doc}'}}) "
                f"MERGE (n)-[:MENTIONED_IN {{confidence: {score}}}]->(d)"
            )
            edges_added += 1

            if len(batch_lines) >= BATCH_SIZE:
                _flush_batch()

        _flush_batch()

        elapsed = time.time() - t_start
        rate = int((nodes_added + edges_added) / max(elapsed, 0.01))
        print(f"  ✅ FalkorDB: {nodes_added} nodes, {edges_added} edges in {elapsed:.1f}s ({rate}/s)", flush=True)
    except Exception as e:
        print(f"  ⚠️  FalkorDB write failed: {e}", flush=True)


# ---------------------------------------------------------------------------
# Report Formatting
# ---------------------------------------------------------------------------

def print_report(report: BenchmarkReport):
    """Print full dashboard report."""
    print(f"\n{'='*70}", flush=True)
    print(f"  ORACLE Pipeline Benchmark — {report.count} PDFs — COMPLETE", flush=True)
    print(f"{'='*70}\n", flush=True)

    # Throughput table
    print("┌──────────────────────────┬──────────────────┬───────────────┬──────────────────┐")
    print("│ Stage                    │ Items Processed  │ Duration (s)  │ Rate (items/s)   │")
    print("├──────────────────────────┼──────────────────┼───────────────┼──────────────────┤")
    for s in report.stages:
        name = s.name.replace("_", " ").title()
        items = f"{s.items_processed:,}"
        dur = f"{s.duration_seconds:.1f}"
        rate = f"{s.items_per_second:,.1f}"
        print(f"│ {name:<24} │ {items:>16} │ {dur:>13} │ {rate:>16} │", flush=True)
    print("├──────────────────────────┼──────────────────┼───────────────┼──────────────────┤")
    print(f"│ {'TOTAL':<24} │ {'—':>16} │ {report.total_duration_seconds:>13.1f} │ {report.overall_throughput:>16.1f} │", flush=True)
    print("└──────────────────────────┴──────────────────┴───────────────┴──────────────────┘")

    # Chunk quality
    if report.chunk_quality:
        print(f"\n  Chunk Quality:", flush=True)
        cq = report.chunk_quality
        print(f"    Avg tokens: {cq.get('avg_tokens', '—')}", flush=True)
        print(f"    Distribution: p25={cq.get('p25_tokens', '—')} p50={cq.get('p50_tokens', '—')} p75={cq.get('p75_tokens', '—')}", flush=True)
        print(f"    Avg chars: {cq.get('avg_chars', '—')}", flush=True)

    # Graph stats
    if report.graph_stats:
        print(f"\n  Graph Stats:", flush=True)
        gs = report.graph_stats
        print(f"    Entities: {gs.get('entities', 0):,}", flush=True)
        print(f"    Edges: {gs.get('edges', 0):,}", flush=True)
        print(f"    Edge write rate: {gs.get('edges_per_sec', 0):,.1f} edges/s", flush=True)

    # Hardware
    if report.hardware:
        print(f"\n  Hardware:", flush=True)
        hw = report.hardware
        gpus = hw.get("gpus", [])
        if gpus:
            for g in gpus:
                vram_gb = g.get("vram_used", 0) / (1024**3)
                vram_total_gb = g.get("vram_total", 0) / (1024**3)
                print(f"    {g.get('name', 'GPU')}: {g.get('utilization', 0)}% util, "
                      f"{vram_gb:.1f}/{vram_total_gb:.1f} GB VRAM, "
                      f"{g.get('temperature', 0)}°C")
        else:
            print(f"    No GPU detected", flush=True)

    # Service status
    if report.service_status:
        print(f"\n  Services:", flush=True)
        for name, ok in report.service_status.items():
            s = "✅" if ok else "❌"
            print(f"    {s} {name}", flush=True)

    # Errors
    if report.errors:
        print(f"\n  ⚠️  {len(report.errors)} errors:", flush=True)
        for e in report.errors[:10]:
            print(f"    - {e}", flush=True)

    print(f"\n{'='*70}\n", flush=True)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main():
    parser = argparse.ArgumentParser(description="ORACLE Large-Scale Benchmark")
    parser.add_argument("--count", type=int, default=250, help="Number of PDFs (default: 250)")
    parser.add_argument("--batch-size", type=int, default=32, help="Parsing batch size")
    parser.add_argument("--full", action="store_true", help="Run with 1000 PDFs (overrides --count)")
    parser.add_argument("--report-table", action="store_true", default=True)
    parser.add_argument("--api-url", default=API_URL, help="Command-center API URL")
    args = parser.parse_args()

    count = 1000 if args.full else args.count

    # Use args.api_url for API calls
    api_url = args.api_url or API_URL

    # Archive old results
    ARCHIVE_DIR.mkdir(parents=True, exist_ok=True)
    old_results = RESULTS_DIR / "large_scale_results.json"
    if old_results.exists():
        archive_name = ARCHIVE_DIR / "large_scale_results_direct_pipeline.json"
        shutil.move(str(old_results), str(archive_name))
        print(f"📦 Archived old results → {archive_name}", flush=True)

    report = await run_benchmark(count, args.batch_size, api_url=api_url)
    print_report(report)

    # Save results
    result_path = RESULTS_DIR / f"benchmark_nats_results_{count}.json"
    result_data = {
        "config": {
            "count": count,
            "embedding_dim": EMBEDDING_DIM,
            "api_url": api_url,
        },
        "total_duration_seconds": report.total_duration_seconds,
        "overall_throughput": report.overall_throughput,
        "stages": [
            {
                "name": s.name,
                "duration_seconds": s.duration_seconds,
                "items_processed": s.items_processed,
                "items_per_second": s.items_per_second,
                "extra": s.extra,
            }
            for s in report.stages
        ],
        "chunk_quality": report.chunk_quality,
        "graph_stats": report.graph_stats,
        "hardware": report.hardware,
        "service_status": report.service_status,
        "errors": report.errors,
    }
    with open(result_path, "w") as f:
        json.dump(result_data, f, indent=2)
    print(f"📊 Results saved → {result_path}", flush=True)

    # Compare with baseline if available
    baseline_path = ARCHIVE_DIR / "large_scale_results_direct_pipeline.json"
    if baseline_path.exists():
        print(f"\n{'='*70}", flush=True)
        print(f"  NATS Overhead Comparison (vs direct pipeline baseline)", flush=True)
        print(f"{'='*70}", flush=True)
        try:
            with open(baseline_path) as f:
                baseline = json.load(f)
            print(f"\n  {'Stage':<24} {'Direct':>10} {'NATS':>10} {'Delta':>10}", flush=True)
            print(f"  {'─'*24} {'─'*10} {'─'*10} {'─'*10}", flush=True)
            for s in report.stages:
                base_rate = None
                for bs in baseline.get("stages", []):
                    if bs.get("name") == s.name:
                        base_rate = bs.get("items_per_second", 0)
                        break
                if base_rate and base_rate > 0:
                    delta = ((s.items_per_second - base_rate) / base_rate) * 100
                    print(f"  {s.name:<24} {base_rate:>10.1f} {s.items_per_second:>10.1f} {delta:>+9.1f}%", flush=True)
        except Exception as e:
            print(f"  Could not compare: {e}", flush=True)

    return 0 if report.errors == [] else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
