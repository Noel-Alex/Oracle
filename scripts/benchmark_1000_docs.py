#!/usr/bin/env python3
"""Comprehensive 1000-document end-to-end ingestion benchmark.

Full pipeline with all live backends:
  Parse → Chunk → Embed → Extract (GLiNER) → Relex (inline) → Graph (FalkorDB) → Qdrant

Records per-stage throughput, latency p50/p95/p99, errors, data integrity.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

_project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_project_root))

from dotenv import load_dotenv
load_dotenv(_project_root / ".env")

# Suppress most logging
for name in ["oracle", "httpx", "huggingface_hub", "qdrant_client"]:
    import logging
    logging.getLogger(name).setLevel(logging.WARNING)


@dataclass
class StageStats:
    name: str
    elapsed_sec: float = 0.0
    item_count: int = 0
    error_count: int = 0
    throughput_per_sec: float = 0.0
    latencies_ms: List[float] = field(default_factory=list)

    @property
    def p50_ms(self) -> float:
        s = sorted(self.latencies_ms)
        return s[len(s)//2] if s else 0.0

    @property
    def p95_ms(self) -> float:
        s = sorted(self.latencies_ms)
        return s[int(len(s)*0.95)] if s else 0.0

    @property
    def p99_ms(self) -> float:
        s = sorted(self.latencies_ms)
        return s[int(len(s)*0.99)] if s else 0.0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "elapsed_sec": round(self.elapsed_sec, 3),
            "item_count": self.item_count,
            "error_count": self.error_count,
            "throughput_per_sec": round(self.throughput_per_sec, 2),
            "p50_ms": round(self.p50_ms, 2),
            "p95_ms": round(self.p95_ms, 2),
            "p99_ms": round(self.p99_ms, 2),
        }


@dataclass
class BenchmarkResult:
    total_docs: int
    total_elapsed_sec: float
    stages: List[StageStats]
    data_integrity: Dict[str, Any]
    errors: List[str]
    total_entities: int = 0
    total_relations: int = 0
    total_chunks: int = 0

    def to_dict(self) -> dict:
        return {
            "total_docs": self.total_docs,
            "total_chunks": self.total_chunks,
            "total_entities": self.total_entities,
            "total_relations": self.total_relations,
            "total_elapsed_sec": round(self.total_elapsed_sec, 3),
            "overall_throughput_docs_per_sec": round(
                self.total_docs / self.total_elapsed_sec, 3
            ) if self.total_elapsed_sec > 0 else 0,
            "stages": [s.to_dict() for s in self.stages],
            "data_integrity": self.data_integrity,
            "errors": self.errors,
        }

    def print_report(self):
        print("\n" + "=" * 100)
        print(f"  ORACLE 1000-Document Ingestion Benchmark")
        print("=" * 100)
        print(f"  Docs:      {self.total_docs}")
        print(f"  Chunks:    {self.total_chunks}")
        print(f"  Entities:  {self.total_entities}")
        print(f"  Relations: {self.total_relations}")
        print(f"  Wall time: {self.total_elapsed_sec:.1f}s ({self.total_elapsed_sec/60:.1f}m)")
        print(f"  Throughput:{self.total_docs/self.total_elapsed_sec:.2f} docs/sec")
        print("-" * 100)
        print(f"  {'Stage':<25s} {'Items':>8s} {'Time':>8s} {'Thruput/s':>10s} {'p50':>8s} {'p95':>8s} {'p99':>8s} {'Err':>5s}")
        print("-" * 100)
        for s in self.stages:
            t = s.throughput_per_sec
            print(f"  {s.name:<25s} {s.item_count:>8d} {s.elapsed_sec:>7.1f}s {t:>10.1f} {s.p50_ms:>8.1f} {s.p95_ms:>8.1f} {s.p99_ms:>8.1f} {s.error_count:>5d}")
        print("-" * 100)

        # Bottleneck
        if self.stages:
            slowest = max(self.stages, key=lambda s: s.elapsed_sec)
            pct = slowest.elapsed_sec / self.total_elapsed_sec * 100
            print(f"\n  BOTTLENECK: {slowest.name} ({slowest.elapsed_sec:.1f}s, {pct:.1f}% of pipeline)")
            print(f"  Breakdown: " + " | ".join(
                f"{s.name}: {s.elapsed_sec/self.total_elapsed_sec*100:.1f}%" for s in self.stages
            ))

        print(f"\n  --- Data Integrity ---")
        for k, v in self.data_integrity.items():
            print(f"  {k}: {v}")

        if self.errors:
            print(f"\n  --- Errors ({len(self.errors)}) ---")
            for e in self.errors[:15]:
                print(f"    ! {e[:250]}")
        print()


async def _ensure_qdrant_collection(collection_name: str, vector_dim: int = 256):
    """Create Qdrant collection via REST API if it doesn't exist."""
    import httpx
    qdrant_url = os.getenv("QDRANT_URL", "http://localhost:6333")
    # Use Docker-mapped port
    qdrant_url = qdrant_url.replace(":6333", ":16333")
    if "16333" not in qdrant_url:
        qdrant_url = "http://localhost:16333"

    async with httpx.AsyncClient(timeout=10) as c:
        # Check if exists
        r = await c.get(f"{qdrant_url}/collections/{collection_name}")
        if r.status_code == 200:
            return  # Already exists

        # Create it
        r = await c.put(
            f"{qdrant_url}/collections/{collection_name}",
            json={
                "vectors": {"size": vector_dim, "distance": "Cosine"},
            },
        )
        if r.status_code == 200:
            print(f"  [qdrant] Created collection '{collection_name}'")
        else:
            print(f"  [qdrant] WARNING: Could not create collection: {r.text[:200]}")


async def run_benchmark(corpus_path: str, max_docs: int = 1000, max_workers: int = 4):
    """Run full end-to-end ingestion benchmark."""

    t_start = time.perf_counter()
    errors: List[str] = []
    stages: List[StageStats] = []

    # ---------------------------------------------------------------
    # Stage 1: File Discovery
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    corpus = Path(corpus_path)
    files = sorted(corpus.rglob("*.txt"))[:max_docs]
    files += sorted(corpus.rglob("*.md"))[:max_docs]
    files = files[:max_docs]

    s1 = StageStats(name="discovery", item_count=len(files), elapsed_sec=time.perf_counter()-t0)
    s1.throughput_per_sec = s1.item_count / s1.elapsed_sec if s1.elapsed_sec > 0 else 0
    stages.append(s1)
    print(f"  [1/8] discovery: {s1.item_count} files")

    if not files:
        return BenchmarkResult(0, 0, stages, {}, ["No files found"])

    # ---------------------------------------------------------------
    # Stage 2: Parse
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.parser import DocumentParser

    parser = DocumentParser(timeout_seconds=300, retry_attempts=2)
    parsed = []
    p_lats, p_errs = [], 0
    sem = asyncio.Semaphore(max_workers)

    async def parse_one(fp):
        nonlocal p_errs
        async with sem:
            t = time.perf_counter()
            try:
                doc = await parser.parse(str(fp))
                p_lats.append((time.perf_counter()-t)*1000)
                if doc and doc.text.strip():
                    parsed.append(doc)
                    return
            except Exception:
                pass
            p_errs += 1

    await asyncio.gather(*[parse_one(f) for f in files])
    s2 = StageStats(name="parse", item_count=len(parsed), error_count=p_errs,
                    elapsed_sec=time.perf_counter()-t0, latencies_ms=p_lats)
    s2.throughput_per_sec = s2.item_count / s2.elapsed_sec if s2.elapsed_sec > 0 else 0
    stages.append(s2)
    print(f"  [2/8] parse: {s2.item_count} docs ({s2.throughput_per_sec:.0f}/s), {p_errs} errs")

    if not parsed:
        return BenchmarkResult(0, 0, stages, {}, ["No docs parsed"])

    # ---------------------------------------------------------------
    # Stage 3: Chunk
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy

    chunker = SemanticChunker(strategy=ChunkingStrategy.PARAGRAPH_BASED,
                             chunk_size=512, chunk_overlap=64, max_chunks=10000)
    all_chunks, c_lats = [], []
    for doc in parsed:
        t = time.perf_counter()
        chunks = await chunker.chunk(doc.text, str(doc.metadata.file_path))
        c_lats.append((time.perf_counter()-t)*1000)
        all_chunks.extend(chunks)

    s3 = StageStats(name="chunk", item_count=len(all_chunks), elapsed_sec=time.perf_counter()-t0,
                    latencies_ms=c_lats)
    s3.throughput_per_sec = s3.item_count / s3.elapsed_sec if s3.elapsed_sec > 0 else 0
    stages.append(s3)
    print(f"  [3/8] chunk: {s3.item_count} chunks ({s3.throughput_per_sec:.0f}/s)")

    # ---------------------------------------------------------------
    # Stage 4: Embed (TEI)
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.embedding import AsyncEmbeddingPool

    emb_pool = AsyncEmbeddingPool(max_workers=max_workers, worker_config={
        "model_name": "jinaai/jina-embeddings-v5-text-small-retrieval",
        "embedding_dim": 256, "batch_size": 32, "timeout_seconds": 300,
    })
    # chunk_id already contains source_document, use it directly
    emb_inputs = [(c.text, c.metadata.chunk_id,
                   {"document_id": c.metadata.source_document}) for c in all_chunks]
    emb_results = await emb_pool.embed_batch(emb_inputs, batch_size=32)

    # Convert EmbeddingResult -> VectorPoint for Qdrant storage
    # Use UUID5 for deterministic Qdrant-compatible point IDs
    from oracle.ingestion.vector_store import VectorPoint
    embeds: List[VectorPoint] = []
    embed_chunk_ids = []  # Track which chunk_ids got embedded
    for er in emb_results:
        if er and er.success and er.embedding:
            uid = str(uuid.uuid5(uuid.NAMESPACE_DNS, er.chunk_id))
            embeds.append(VectorPoint(
                id=uid,
                vector=er.embedding,
                payload={"chunk_id": er.chunk_id, "source": "benchmark_1000"},
            ))
            embed_chunk_ids.append(er.chunk_id)

    s4 = StageStats(name="embed", item_count=len(embeds), elapsed_sec=time.perf_counter()-t0)
    s4.throughput_per_sec = s4.item_count / s4.elapsed_sec if s4.elapsed_sec > 0 else 0
    stages.append(s4)
    print(f"  [4/8] embed: {s4.item_count} vectors ({s4.throughput_per_sec:.0f}/s)")

    # ---------------------------------------------------------------
    # Stage 5: Extract (GLiNER)
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool

    ext_pool = AsyncEntityExtractionPool(max_workers=1, worker_config={
        "model_name": "urchade/gliner_multi-v2.1",
        "batch_size": 32,
        "timeout_seconds": 300,
        "entity_types": ["person", "organization", "location", "event", "date"],
        "min_confidence": 0.0,  # bi-encoder v2 uses cosine similarity (near-zero scores)
        "enable_deduplication": False,  # Disable for throughput benchmark
    }, batch_size=32)
    # Use chunk_id directly (already contains source_document path)
    ext_inputs = [(c.text, c.metadata.chunk_id) for c in all_chunks]
    ext_results = await ext_pool.extract_batch(ext_inputs, batch_size=32)

    total_entities = 0
    all_entities_per_chunk = []
    for r in ext_results:
        raw_ents = r.entities if r and r.entities else []
        # Convert Entity objects to dicts, add entity_id for graph/relex
        ents = []
        for e in raw_ents:
            ed = e.to_dict() if hasattr(e, 'to_dict') else e
            # Generate stable entity_id from chunk_id + text + type
            if isinstance(ed, dict):
                ed['entity_id'] = str(uuid.uuid5(
                    uuid.NAMESPACE_DNS,
                    f"{ed.get('chunk_id', '')}_{ed.get('text', '')}_{ed.get('entity_type', '')}"
                ))
                # Ensure 'name' key for downstream compatibility
                if 'name' not in ed:
                    ed['name'] = ed.get('text', '')
                # Normalize entity_type — ensure it's a string
                et = ed.get('entity_type', '')
                if hasattr(et, 'value'):
                    ed['entity_type'] = et.value
            ents.append(ed)
        total_entities += len(ents)
        all_entities_per_chunk.append(ents)

    s5 = StageStats(name="extract", item_count=len(ext_results), elapsed_sec=time.perf_counter()-t0)
    s5.throughput_per_sec = s5.item_count / s5.elapsed_sec if s5.elapsed_sec > 0 else 0
    stages.append(s5)
    print(f"  [5/8] extract: {s5.item_count} chunks → {total_entities} entities ({total_entities/s5.elapsed_sec:.0f} ents/s)")

    # ---------------------------------------------------------------
    # Stage 6: Relex Inline
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.relex_inline import score_relations_inline

    relex_results, rx_errs = [], 0
    # Build chunk_texts map using actual chunk_ids
    chunk_texts_map = {c.metadata.chunk_id: c.text for c in all_chunks}
    sem = asyncio.Semaphore(4)

    async def relex_one(idx):
        nonlocal rx_errs
        ents = all_entities_per_chunk[idx] if idx < len(all_entities_per_chunk) else []
        if len(ents) < 2:
            return []
        async with sem:
            try:
                chunk_id = all_chunks[idx].metadata.chunk_id
                texts = {chunk_id: all_chunks[idx].text}
                return await score_relations_inline(
                    entities=ents, chunk_texts=texts,
                    batch_size=8,
                    relation_threshold=0.0,  # Low threshold for benchmark coverage
                )
            except Exception as e:
                rx_errs += 1
                return []

    batches = await asyncio.gather(*[relex_one(i) for i in range(len(all_entities_per_chunk))])
    for b in batches:
        relex_results.extend(b)

    s6 = StageStats(name="relex", item_count=len(relex_results), error_count=rx_errs,
                    elapsed_sec=time.perf_counter()-t0)
    s6.throughput_per_sec = s6.item_count / s6.elapsed_sec if s6.elapsed_sec > 0 else 0
    stages.append(s6)
    print(f"  [6/8] relex: {s6.item_count} relations ({s6.throughput_per_sec:.0f} rel/s), {rx_errs} errs")

    # ---------------------------------------------------------------
    # Stage 7: Graph Write (FalkorDB)
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from oracle.ingestion.entity_classifier import classify_entities_batch
    from oracle.ingestion.relationship_inference import RelationshipInferenceEngine
    from oracle.knowledge_graph import write_graph, _entity_id
    from oracle.knowledge_graph.adapter import FalkorDBAdapter

    # Connect to FalkorDB (port 17379 from Docker mapping)
    falkor_adapter = FalkorDBAdapter(
        host=os.getenv("FALKORDB_HOST", "localhost"),
        port=int(os.getenv("FALKORDB_PORT", "17379")),
        password=os.getenv("FALKORDB_PASSWORD", ""),
    )
    await falkor_adapter.connect()

    inf_engine = RelationshipInferenceEngine()
    g_ents, g_rels, g_errs = 0, 0, 0

    for idx, ents in enumerate(all_entities_per_chunk):
        if not ents:
            continue
        try:
            classified = classify_entities_batch(ents)
            chunk_ents = classified if isinstance(classified, list) else ents

            # Compute FalkorDB entity_ids (same formula as _merge_entity_relations)
            name_to_ent_id = {}
            for e in chunk_ents:
                name = e.get("name", e.get("text", ""))
                et = e.get("type", e.get("entity_type", "Unknown"))
                cid = e.get("chunk_id", "")
                if name:
                    name_to_ent_id[name] = _entity_id(name, str(et), cid)

            g_ents += len(chunk_ents)

            # infer_all_from_chunk signature: (entities, chunk_text, chunk_id)
            result = inf_engine.infer_all_from_chunk(
                chunk_ents,
                all_chunks[idx].text if idx < len(all_chunks) else "",
                f"bm_chunk_{idx}",
            )
            if hasattr(result, 'typed_relationships'):
                pattern_rels = result.typed_relationships
            elif isinstance(result, dict):
                pattern_rels = result.get("typed_relationships", [])
            else:
                pattern_rels = []

            # Map entity names → entity_ids in typed relationships
            mapped_rels = []
            for rel in pattern_rels:
                src_name = rel.get("source_entity_name", "")
                tgt_name = rel.get("target_entity_name", "")
                src_id = name_to_ent_id.get(src_name, "")
                tgt_id = name_to_ent_id.get(tgt_name, "")
                if src_id and tgt_id:
                    mapped_rels.append({
                        "source_entity_id": src_id,
                        "target_entity_id": tgt_id,
                        "relationship_type": rel.get("relationship_type", "ASSOCIATED_WITH"),
                        "confidence": rel.get("confidence", 0.0),
                        "method": rel.get("method", "pattern_based"),
                        "signal_words": rel.get("signal_words", []),
                        "source_chunk": rel.get("evidence_chunk_id", ""),
                    })

            try:
                await write_graph(
                    driver=falkor_adapter,
                    file_path=all_chunks[idx].metadata.source_document if idx < len(all_chunks) else f"bm_doc_{idx}",
                    entities=chunk_ents,
                    inferred_relationships=mapped_rels,
                )
                g_rels += len(mapped_rels)
            except Exception:
                g_errs += 1
        except Exception:
            g_errs += 1

    await falkor_adapter.close()

    s7 = StageStats(name="graph", item_count=g_ents, error_count=g_errs,
                    elapsed_sec=time.perf_counter()-t0)
    s7.throughput_per_sec = g_ents / s7.elapsed_sec if s7.elapsed_sec > 0 else 0
    stages.append(s7)
    print(f"  [7/8] graph: {g_ents} entities, {g_rels} typed rels ({g_ents/s7.elapsed_sec:.0f} ents/s), {g_errs} errs")

    # ---------------------------------------------------------------
    # Stage 8: Qdrant Store
    # ---------------------------------------------------------------
    t0 = time.perf_counter()
    from qdrant_client import QdrantClient
    from qdrant_client.models import PointStruct

    qdrant_port = int(os.getenv("QDRANT_GRPC_PORT", "16334").replace(":", ""))
    qdrant_host = os.getenv("QDRANT_HOST", "localhost")

    # Ensure collection exists
    await _ensure_qdrant_collection("benchmark_1000_docs", 256)

    qc = QdrantClient(host=qdrant_host, port=int(os.getenv("QDRANT_REST_PORT", "16333")))
    stored, q_errs = 0, 0

    # Convert VectorPoints to PointStructs and upsert
    point_structs = []
    for vp in embeds:
        point_structs.append(PointStruct(
            id=vp.id,
            vector=vp.vector,
            payload=vp.payload,
        ))

    for i in range(0, len(point_structs), 100):
        batch = point_structs[i:i+100]
        try:
            qc.upsert(collection_name="benchmark_1000_docs", points=batch)
            stored += len(batch)
        except Exception as e:
            q_errs += len(batch)
            if q_errs <= len(batch):  # Log first error only
                errors.append(f"qdrant: {e}"[:200])

    s8 = StageStats(name="qdrant", item_count=stored, error_count=q_errs,
                    elapsed_sec=time.perf_counter()-t0)
    s8.throughput_per_sec = s8.item_count / s8.elapsed_sec if s8.elapsed_sec > 0 else 0
    stages.append(s8)
    print(f"  [8/8] qdrant: {stored} vectors ({s8.throughput_per_sec:.0f}/s), {q_errs} errs")

    # ---------------------------------------------------------------
    # Data Integrity
    # ---------------------------------------------------------------
    integrity = {}
    try:
        from oracle.knowledge_graph.adapter import FalkorDBAdapter
        falkor = FalkorDBAdapter(
            host=os.getenv("FALKORDB_HOST", "localhost"),
            port=int(os.getenv("FALKORDB_PORT", "17379")),
            password=os.getenv("FALKORDB_PASSWORD", ""),
        )
        await falkor.connect()
        r = await falkor.run_query("MATCH (n) RETURN count(n) as c")
        integrity["falkordb_total_nodes"] = r[0]["c"] if r else "error"
        r = await falkor.run_query("MATCH ()-[e]->() RETURN count(e) as c")
        integrity["falkordb_total_edges"] = r[0]["c"] if r else "error"
        r = await falkor.run_query("MATCH ()-[e]->() WHERE type(e) <> 'RELATES_TO' RETURN count(e) as c")
        integrity["falkordb_typed_edges"] = r[0]["c"] if r else "error"
        await falkor.close()
    except Exception as e:
        integrity["falkordb"] = f"error: {e}"[:200]

    try:
        import httpx
        async with httpx.AsyncClient() as client:
            r = await client.get("http://localhost:16333/collections/benchmark_1000_docs")
            if r.status_code == 200:
                data = r.json()
                integrity["qdrant_points"] = data.get("result", {}).get("points_count", "?")
            else:
                integrity["qdrant_points"] = f"HTTP {r.status_code}"
    except Exception as e:
        integrity["qdrant"] = f"error: {e}"[:120]

    total_elapsed = time.perf_counter() - t_start
    return BenchmarkResult(
        total_docs=len(parsed), total_chunks=len(all_chunks),
        total_entities=total_entities, total_relations=g_rels + len(relex_results),
        total_elapsed_sec=total_elapsed,
        stages=stages, data_integrity=integrity, errors=errors,
    )


async def main():
    corpus = Path(__file__).resolve().parent.parent / "benchmark_corpus"
    if not corpus.exists():
        print(f"ERROR: No corpus at {corpus}")
        sys.exit(1)

    n = len(list(corpus.rglob("*.txt")))
    print(f"\n{'='*80}")
    print(f"  ORACLE 1000-Doc Ingestion Benchmark")
    print(f"  Corpus: {corpus} ({n} files)")
    print(f"{'='*80}\n")

    result = await run_benchmark(str(corpus), max_docs=1000, max_workers=4)
    result.print_report()

    out = Path(__file__).resolve().parent.parent / "reports" / "benchmark_1000_docs.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(result.to_dict(), indent=2))
    print(f"  Results saved: {out}")

    return 0 if result.total_docs > 0 else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
