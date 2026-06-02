#!/usr/bin/env python3
"""
Large-Scale Ingestion Benchmark with Per-Stage Throughput Metrics.

Tests 250-1000 PDFs through the full ORACLE pipeline and measures:
- Parsing: docs/sec, chars/sec
- Chunking: chunks/sec
- Entity Extraction (GLiNER): chunks/sec, entities/sec
- Embedding (TEI): chunks/sec
- Qdrant Upserts: vectors/sec
- FalkorDB Writes: edges/sec

Usage:
    python tests/test_large_scale_metrics.py --count 250
    python tests/test_large_scale_metrics.py --count 500 --batch-size 64
    python tests/test_large_scale_metrics.py --count 1000 --full
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import shutil
import statistics
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

PROJECT_ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker

# ── Config ─────────────────────────────────────────────────────────────────
PDFS_ROOT = PROJECT_ROOT / "pdfs"
TEST_CORPUS = PROJECT_ROOT / "tests" / "large_scale_corpus"
RESULTS_FILE = PROJECT_ROOT / "tests" / "large_scale_results.json"

TEI_URL = os.environ.get("TEI_URL", "http://127.0.0.1:7997")
GLINER_URL = os.environ.get("GLINER_URL", "http://127.0.0.1:8001")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://127.0.0.1:16333")
FALKORDB_URL = os.environ.get("FALKORDB_URL", "redis://127.0.0.1:17379")

TEI_BATCH_SIZE = 256
EMBEDDING_DIM = 256  # Matryoshka truncation
GLINER_THRESHOLD = 0.5
GLINER_LABELS = [
    "person", "organization", "location", "event", "date", "time",
    "money", "percent", "product", "work_of_art", "law", "language",
    "facility", "norp", "gpe",
]


# ── Data models ────────────────────────────────────────────────────────────
@dataclass
class StageMetrics:
    name: str
    duration_seconds: float
    items_processed: int
    items_per_second: float = 0.0
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.duration_seconds > 0:
            self.items_per_second = self.items_processed / self.duration_seconds


@dataclass
class BenchmarkReport:
    timestamp: str
    total_pdfs: int
    total_chunks: int
    total_entities: int
    total_embeddings: int
    total_duration_seconds: float
    stages: list[StageMetrics]
    service_status: dict
    overall_throughput: dict


# ── Helpers ────────────────────────────────────────────────────────────────
def check_service(url: str, name: str) -> dict:
    """Check if a service is healthy."""
    try:
        # Try different health endpoints
        for endpoint in ["/health", "/", "/telemetry"]:
            try:
                r = httpx.get(f"{url}{endpoint}", timeout=5.0)
                if r.is_success:
                    return {"name": name, "healthy": r.is_success, "status_code": r.status_code,
                            "detail": r.text[:200]}
            except Exception:
                continue
        return {"name": name, "healthy": False, "status_code": 0, "detail": "no health endpoint"}
    except Exception as e:
        return {"name": name, "healthy": False, "error": str(e)[:200]}


async def parse_pdf(file_path: Path) -> Optional[str]:
    """Parse a single PDF file to text using the DocumentParser."""
    from oracle.ingestion.coordinator import DocumentParser, IngestionConfig

    config = IngestionConfig(
        discovery_root=str(file_path.parent),
        discovery_patterns=["*.pdf"],
        parsing_timeout=300,
        parsing_max_retries=3,
    )
    parser = DocumentParser(config)
    try:
        result = await parser.parse(file_path)
        if result.success:
            return result.text
        return None
    except Exception:
        return None


def batch_items(items: list, batch_size: int) -> list[list]:
    """Split items into batches."""
    return [items[i:i + batch_size] for i in range(0, len(items), batch_size)]


async def gliner_extract_batch(texts: list[str], client: httpx.AsyncClient) -> list[dict]:
    """Extract entities from a batch of texts using GLiNER REST API."""
    try:
        resp = await client.post(
            f"{GLINER_URL}/extract",
            json={
                "texts": texts,
                "labels": GLINER_LABELS,
                "threshold": GLINER_THRESHOLD,
            },
            timeout=120.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return data.get("results", [])
    except Exception as e:
        print(f"  GLiNER batch error: {e}")
        return [{"entities": []} for _ in texts]


async def tei_embed_batch(texts: list[str], client: httpx.AsyncClient) -> list[list[float]]:
    """Generate embeddings via TEI REST API with matryoshka truncation to 256-dim."""
    try:
        resp = await client.post(
            f"{TEI_URL}/embed",
            json={"inputs": texts, "truncate": True},
            timeout=120.0,
        )
        resp.raise_for_status()
        embeddings = resp.json()

        # Matryoshka truncation: 1024 → 256 with renormalization
        truncated = []
        for emb in embeddings:
            vec = emb[:EMBEDDING_DIM]
            norm = sum(x * x for x in vec) ** 0.5
            if norm > 0:
                vec = [x / norm for x in vec]
            truncated.append(vec)
        return truncated
    except Exception as e:
        print(f"  TEI batch error: {e}")
        return [[0.0] * EMBEDDING_DIM for _ in texts]


async def qdrant_upsert_batch(
    points: list[dict], client: httpx.AsyncClient, collection: str
) -> bool:
    """Upsert vectors to Qdrant."""
    try:
        resp = await client.put(
            f"{QDRANT_URL}/collections/{collection}/points",
            json={"points": points},
            timeout=60.0,
        )
        resp.raise_for_status()
        return True
    except Exception as e:
        print(f"  Qdrant upsert error: {e}")
        return False


# ── Main Benchmark ─────────────────────────────────────────────────────────
async def run_benchmark(pdf_count: int, batch_size: int = 32) -> BenchmarkReport:
    """Run the full pipeline benchmark with detailed per-stage metrics."""
    wall_start = time.perf_counter()
    stages: list[StageMetrics] = []

    print("=" * 70)
    print(f"  ORACLE Large-Scale Pipeline Benchmark: {pdf_count} PDFs")
    print("=" * 70)

    # ── Service Health Check ────────────────────────────────────────────────
    print("\n  Checking services...")
    services = [
        check_service(TEI_URL, "TEI (Embeddings)"),
        check_service(GLINER_URL, "GLiNER (Entity Extraction)"),
        check_service(f"{QDRANT_URL.rstrip('/')}", "Qdrant (Vector Store)"),
    ]
    for s in services:
        status = "✓" if s["healthy"] else "✗"
        print(f"    {status} {s['name']}")

    tei_healthy = services[0]["healthy"]
    gliner_healthy = services[1]["healthy"]
    qdrant_healthy = services[2]["healthy"]

    # ── Prepare Test Corpus ─────────────────────────────────────────────────
    print(f"\n  Preparing test corpus ({pdf_count} PDFs)...")
    if TEST_CORPUS.exists():
        shutil.rmtree(TEST_CORPUS)
    TEST_CORPUS.mkdir(parents=True, exist_ok=True)

    # Copy PDFs from pdfs/ directory
    pdf_files = sorted(PDFS_ROOT.glob("**/*.pdf"))
    selected = pdf_files[:pdf_count]

    corpus_files = []
    for i, pdf in enumerate(selected):
        dest = TEST_CORPUS / f"doc_{i:04d}.pdf"
        shutil.copy2(pdf, dest)
        corpus_files.append(dest)

    print(f"    Copied {len(corpus_files)} PDFs to {TEST_CORPUS}")

    # ── Stage 1: Document Parsing ───────────────────────────────────────────
    print(f"\n  📄 Stage 1: Document Parsing...")
    t0 = time.perf_counter()
    parsed_docs: dict[Path, str] = {}
    parse_failures = 0
    total_chars = 0

    sem = asyncio.Semaphore(batch_size)  # Limit concurrent parsing

    async def parse_one(fp: Path):
        nonlocal parse_failures, total_chars
        async with sem:
            text = await parse_pdf(fp)
            if text:
                parsed_docs[fp] = text
                total_chars += len(text)
            else:
                parse_failures += 1

    await asyncio.gather(*[parse_one(fp) for fp in corpus_files])

    parse_duration = time.perf_counter() - t0
    parse_throughput = len(parsed_docs) / parse_duration if parse_duration > 0 else 0
    stages.append(StageMetrics(
        name="document_parsing",
        duration_seconds=round(parse_duration, 2),
        items_processed=len(parsed_docs),
        extra={
            "failed": parse_failures,
            "total_chars": total_chars,
            "chars_per_sec": round(total_chars / parse_duration, 1) if parse_duration > 0 else 0,
            "avg_doc_size_chars": round(total_chars / len(parsed_docs), 1) if parsed_docs else 0,
        },
    ))
    print(f"    Parsed {len(parsed_docs)}/{len(corpus_files)} docs in {parse_duration:.1f}s")
    print(f"    → {parse_throughput:.1f} docs/sec, {total_chars/parse_duration:.0f} chars/sec" if parse_duration > 0 else "    → N/A")

    if not parsed_docs:
        print("  ❌ No documents parsed — aborting")
        return BenchmarkReport(
            timestamp=datetime.now(timezone.utc).isoformat(),
            total_pdfs=pdf_count, total_chunks=0, total_entities=0,
            total_embeddings=0, total_duration_seconds=time.perf_counter() - wall_start,
            stages=stages, service_status={"services": services},
            overall_throughput={"status": "FAILED", "reason": "No documents parsed"},
        )

    # ── Stage 2: Semantic Chunking ──────────────────────────────────────────
    print(f"\n  ✂️  Stage 2: Semantic Chunking...")
    t0 = time.perf_counter()
    chunker = SemanticChunker(
        chunk_size=512, chunk_overlap=128, max_chunks=100000,
    )
    all_chunks: list[Any] = []
    for fp, text in parsed_docs.items():
        try:
            chunks = await chunker.chunk(text, document_id=fp.name)
            all_chunks.extend(chunks)
        except Exception as e:
            print(f"    Chunking error {fp.name}: {e}")

    chunk_duration = time.perf_counter() - t0
    avg_chunk_tokens = 0
    if all_chunks:
        from oracle.ingestion.chunking import _get_tokenizer
        tok = _get_tokenizer()
        if tok:
            # Encode full chunk text for accurate token counts
            sample_tokens = [len(tok.encode(c.text)) for c in all_chunks[:50]]
            avg_chunk_tokens = sum(sample_tokens) / len(sample_tokens) if sample_tokens else 0
    stages.append(StageMetrics(
        name="semantic_chunking",
        duration_seconds=round(chunk_duration, 2),
        items_processed=len(all_chunks),
        extra={
            "avg_chunks_per_doc": round(len(all_chunks) / len(parsed_docs), 1) if parsed_docs else 0,
            "avg_chunk_size_chars": round(
                sum(len(c.text) for c in all_chunks) / len(all_chunks), 1
            ) if all_chunks else 0,
            "avg_chunk_tokens_est": round(avg_chunk_tokens, 1),
        },
    ))
    print(f"    Created {len(all_chunks)} chunks in {chunk_duration:.1f}s (avg ~{avg_chunk_tokens:.0f} tokens)")
    # Also show char-based estimate for comparison
    if all_chunks:
        avg_chars = sum(len(c.text) for c in all_chunks) / len(all_chunks)
        print(f"    Avg chunk: {avg_chars:.0f} chars (≈ {avg_chars/7:.0f} tokens at 7 chars/token)")
    print(f"    → {len(all_chunks)/chunk_duration:.1f} chunks/sec" if chunk_duration > 0 else "    → N/A")

    # ── Stage 3: Entity Extraction (GLiNER) — optimized for GPU batching ────
    print(f"\n  🏷️  Stage 3: Entity Extraction (GLiNER)...")
    all_entities = []
    chunk_texts = [(c.text, c.metadata.chunk_id) for c in all_chunks
                    if hasattr(c, 'metadata') and c.metadata.chunk_id]

    t0 = time.perf_counter()
    # GLiNER server uses batch_size=256 internally — send batches of 256
    gpu_batch_size = 256
    entity_batches = batch_items([ct[0] for ct in chunk_texts], gpu_batch_size)
    entity_errors = 0

    async with httpx.AsyncClient(timeout=120.0) as client:
        for i in range(0, len(entity_batches), 4):  # Concurrency of 4 for GPU pipelining (memory-safe)
            batch_group = entity_batches[i:i+4]
            results = await asyncio.gather(*[
                gliner_extract_batch(b, client) for b in batch_group
            ])
            for res in results:
                for r in res:
                    entities = r.get("entities", [])
                    all_entities.extend(entities)
            if i % 60 == 0 and i > 0:
                elapsed = time.perf_counter() - t0
                batch_throughput = min(i+4, len(entity_batches)) * gpu_batch_size / elapsed
                print(f"    Progress: {min(i+4, len(entity_batches))}/{len(entity_batches)} batches, "
                      f"{len(all_entities)} entities, {batch_throughput:.0f} chunks/sec" if elapsed > 0 else "")

    entity_duration = time.perf_counter() - t0
    stages.append(StageMetrics(
        name="entity_extraction",
        duration_seconds=round(entity_duration, 2),
        items_processed=len(all_entities),
        extra={
            "chunks_processed": len(chunk_texts),
            "chunks_per_sec": round(len(chunk_texts) / entity_duration, 1) if entity_duration > 0 else 0,
            "avg_entities_per_chunk": round(len(all_entities) / len(chunk_texts), 2) if chunk_texts else 0,
        },
    ))
    print(f"    Extracted {len(all_entities)} entities from {len(chunk_texts)} chunks in {entity_duration:.1f}s")
    print(f"    → {len(chunk_texts)/entity_duration:.1f} chunks/sec, {len(all_entities)/entity_duration:.1f} entities/sec" if entity_duration > 0 else "")

    # ── Stage 4: Embedding Generation (TEI) ─────────────────────────────────
    print(f"\n  🧮 Stage 4: Embedding Generation (TEI)...")
    t0 = time.perf_counter()
    embedding_batches = batch_items([ct[0] for ct in chunk_texts], TEI_BATCH_SIZE)
    all_embeddings: list[list[float]] = []

    async with httpx.AsyncClient(timeout=120.0, limits=httpx.Limits(max_connections=4)) as client:
        # Process 4 batches at a time for concurrency
        for i in range(0, len(embedding_batches), 4):
            batch_group = embedding_batches[i:i+4]
            results = await asyncio.gather(*[tei_embed_batch(b, client) for b in batch_group])
            for embs in results:
                all_embeddings.extend(embs)
            if (i + 4) % 20 == 0:
                elapsed = time.perf_counter() - t0
                done = min(i + 4, len(embedding_batches))
                print(f"    Progress: {done}/{len(embedding_batches)} batches, "
                      f"{done*TEI_BATCH_SIZE/elapsed:.0f} chunks/sec" if elapsed > 0 else "")

    embedding_duration = time.perf_counter() - t0
    stages.append(StageMetrics(
        name="embedding_generation",
        duration_seconds=round(embedding_duration, 2),
        items_processed=len(all_embeddings),
        extra={
            "dimension": EMBEDDING_DIM,
            "tei_batch_size": TEI_BATCH_SIZE,
            "chunks_per_sec": round(len(all_embeddings) / embedding_duration, 1) if embedding_duration > 0 else 0,
        },
    ))
    print(f"    Generated {len(all_embeddings)} {EMBEDDING_DIM}-dim embeddings in {embedding_duration:.1f}s")
    print(f"    → {len(all_embeddings)/embedding_duration:.1f} chunks/sec" if embedding_duration > 0 else "")

    # ── Stage 5: Qdrant Upserts ─────────────────────────────────────────────
    print(f"\n  💾 Stage 5: Qdrant Vector Storage...")
    t0 = time.perf_counter()
    collection = "oracle_embeddings"
    upserted = 0
    upsert_failures = 0

    async with httpx.AsyncClient(timeout=60.0) as client:
        # Reset collection for clean test
        try:
            await client.delete(f"{QDRANT_URL}/collections/{collection}")
        except Exception:
            pass
        await client.put(
            f"{QDRANT_URL}/collections/{collection}",
            json={
                "vectors": {"size": EMBEDDING_DIM, "distance": "Cosine"},
                "quantization_config": {"binary": {"always_ram": True}},
                "on_disk_payload": True,
            },
        )

        # Upsert in batches of 100
        upsert_batch_size = 100
        for i in range(0, len(all_embeddings), upsert_batch_size):
            batch_embs = all_embeddings[i:i+upsert_batch_size]
            points = [
                {
                    "id": str(uuid.uuid4()),
                    "vector": emb,
                    "payload": {"chunk_index": j},
                }
                for emb, j in zip(batch_embs, range(i, i+len(batch_embs)))
            ]
            ok = await qdrant_upsert_batch(points, client, collection)
            if ok:
                upserted += len(points)
            else:
                upsert_failures += len(points)

    qdrant_duration = time.perf_counter() - t0
    stages.append(StageMetrics(
        name="qdrant_upserts",
        duration_seconds=round(qdrant_duration, 2),
        items_processed=upserted,
        extra={
            "failed": upsert_failures,
            "vectors_per_sec": round(upserted / qdrant_duration, 1) if qdrant_duration > 0 else 0,
        },
    ))
    print(f"    Upserted {upserted} vectors in {qdrant_duration:.1f}s")
    print(f"    → {upserted/qdrant_duration:.1f} vectors/sec" if qdrant_duration > 0 else "")

    # Verify Qdrant
    async with httpx.AsyncClient() as client:
        resp = await client.get(f"{QDRANT_URL}/collections/{collection}", timeout=5.0)
        coll_info = resp.json()
        qdrant_points = coll_info.get("result", {}).get("points_count", 0)
    print(f"    Qdrant reports {qdrant_points} points stored")

    # ── Stage 6: FalkorDB Graph Writes ── batch UNWIND ──────────────────────
    print(f"\n  🔗 Stage 6: FalkorDB Knowledge Graph (batch UNWIND)...")
    t0 = time.perf_counter()
    graph_entities = 0
    graph_relationships = 0

    try:
        sys.path.insert(0, str(PROJECT_ROOT))
        from oracle.knowledge_graph.adapter import FalkorDBAdapter

        adapter = FalkorDBAdapter(
            host="127.0.0.1",
            port=17379,
            graph_name="oracle",
        )
        await adapter.connect()

        # Batch-write entities via UNWIND
        entities_for_graph = []
        seen = set()
        for entity in all_entities[:10000]:  # Cap at 10k unique entities
            name = entity.get("text", "").strip()
            label = entity.get("label", "Entity")
            if name and name not in seen:
                seen.add(name)
                entities_for_graph.append({"name": name, "label": label})

        graph_entities = await adapter.write_entities_batch(entities_for_graph)
        print(f"    Written {graph_entities} entity nodes via UNWIND batch")

        # Batch-write edges via UNWIND
        edges_for_graph = []
        edge_seen = set()
        batch = all_entities[:5000]
        for i in range(len(batch)):
            for j in range(i + 1, min(i + 4, len(batch))):
                src = batch[i].get("text", "").strip()
                tgt = batch[j].get("text", "").strip()
                if src and tgt and src != tgt:
                    key = (src, tgt)
                    if key not in edge_seen:
                        edge_seen.add(key)
                        edges_for_graph.append({
                            "source": src,
                            "target": tgt,
                            "relation": "COOCCURS_WITH",
                        })

        graph_relationships = await adapter.write_edges_batch(edges_for_graph)
        print(f"    Written {graph_relationships} edges via UNWIND batch")

        await adapter.close()

    except ImportError:
        print("    ⚠️ FalkorDB adapter not available — skipping graph writes")
    except Exception as e:
        print(f"    ⚠️ FalkorDB error: {e}")

    graph_duration = time.perf_counter() - t0
    stages.append(StageMetrics(
        name="falkordb_writes",
        duration_seconds=round(graph_duration, 2),
        items_processed=graph_relationships,
        extra={
            "entities_written": graph_entities,
            "edges_per_sec": round(graph_relationships / graph_duration, 1) if graph_duration > 0 else 0,
        },
    ))
    print(f"    Written {graph_entities} entity nodes, {graph_relationships} edges in {graph_duration:.1f}s")

    # ── Summary ─────────────────────────────────────────────────────────────
    wall_elapsed = time.perf_counter() - wall_start
    overall = {
        "total_pdfs": pdf_count,
        "parsed_docs": len(parsed_docs),
        "total_chunks": len(all_chunks),
        "total_entities": len(all_entities),
        "total_embeddings": len(all_embeddings),
        "qdrant_points": qdrant_points if 'qdrant_points' in dir() else upserted,
        "graph_entities": graph_entities,
        "graph_relationships": graph_relationships,
        "total_duration_seconds": round(wall_elapsed, 1),
    }

    print("\n" + "=" * 70)
    print("  📊 PIPELINE THROUGHPUT SUMMARY")
    print("=" * 70)
    print(f"  PDFs:       {pdf_count:>8}")
    print(f"  Chunks:     {len(all_chunks):>8}")
    print(f"  Entities:   {len(all_entities):>8}")
    print(f"  Embeddings: {len(all_embeddings):>8}")
    print(f"  Duration:   {wall_elapsed:>8.1f}s")
    print("-" * 70)
    print(f"  {'Stage':<30} {'Items':>8} {'Time':>8} {'Rate':>12}")
    print("-" * 70)

    for s in stages:
        item_label = "docs" if "parsing" in s.name else (
            "chunks" if "chunking" in s.name else (
                "entities" if "extraction" in s.name else (
                    "chunks" if "embedding" in s.name else "vectors"
                )
            )
        )
        print(f"  {s.name:<30} {s.items_processed:>8} {s.duration_seconds:>7.1f}s "
              f"{s.items_per_second:>10.1f} {item_label}/sec")

    print("-" * 70)
    print(f"  End-to-end throughput: {len(all_chunks)/wall_elapsed:.1f} chunks/sec")
    print(f"  Embedding throughput:  {len(all_embeddings)/embedding_duration:.1f} chunks/sec" if embedding_duration > 0 else "")
    print(f"  Entity extraction:     {len(chunk_texts)/entity_duration:.1f} chunks/sec" if 'entity_duration' in dir() and entity_duration > 0 else "")
    print("=" * 70)

    report = BenchmarkReport(
        timestamp=datetime.now(timezone.utc).isoformat(),
        total_pdfs=pdf_count,
        total_chunks=len(all_chunks),
        total_entities=len(all_entities),
        total_embeddings=len(all_embeddings),
        total_duration_seconds=round(wall_elapsed, 1),
        stages=stages,
        service_status={"services": services},
        overall_throughput=overall,
    )

    # Write results
    RESULTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_FILE.write_text(json.dumps({
        "timestamp": report.timestamp,
        "configuration": {
            "pdf_count": pdf_count,
            "embedding_dim": EMBEDDING_DIM,
            "tei_batch_size": TEI_BATCH_SIZE,
            "gliner_batch_size": batch_size,
            "gliner_threshold": GLINER_THRESHOLD,
            "tei_url": TEI_URL,
            "gliner_url": GLINER_URL,
            "qdrant_url": QDRANT_URL,
        },
        "overall": report.overall_throughput,
        "stages": [asdict(s) for s in stages],
        "service_status": report.service_status,
    }, indent=2))

    print(f"\n  📄 Results written to: {RESULTS_FILE}")
    return report


# ── CLI ────────────────────────────────────────────────────────────────────
async def main():
    parser = argparse.ArgumentParser(
        description="ORACLE Large-Scale Pipeline Benchmark with Per-Stage Metrics"
    )
    parser.add_argument("--count", type=int, default=250,
                       help="Number of PDFs to ingest (default: 250)")
    parser.add_argument("--batch-size", type=int, default=32,
                       help="GLiNER batch size (default: 32)")
    parser.add_argument("--full", action="store_true",
                       help="Run full 1000 PDF benchmark")
    args = parser.parse_args()

    count = 1000 if args.full else args.count
    if count > 1000:
        print(f"⚠️  Capping at 1000 PDFs (requested {count})")
        count = 1000

    report = await run_benchmark(count, batch_size=args.batch_size)
    return 0 if report.total_embeddings > 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
