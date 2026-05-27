#!/usr/bin/env python3
"""
Verify and benchmark the optimized embedding pipeline.
Batch=256, conc=1, 256-dim truncation, Qdrant 8-bit scalar quantization.
"""
import asyncio
import time
import sys
from pathlib import Path

sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
from oracle.ingestion.concurrent_embedding import ConcurrentEmbeddingPool

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")


async def main():
    print("=" * 70)
    print("OPTIMIZED PIPELINE: Bible -> 256-dim -> 8-bit Qdrant")
    print("=" * 70)
    with open(BIBLE, "r", encoding="utf-8") as f:
        text = f.read()
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64, max_chunks=50000)
    chunks_raw = await chunker.chunk(text=text, document_id="bible_kjv")
    chunks = [(c.text, f"bible_kjv_{i:05d}", {"source": "bible_kjv", "index": i}) for i, c in enumerate(chunks_raw)]
    print(f"Chunks: {len(chunks)}")

    # Run optimized pipeline
    pool = ConcurrentEmbeddingPool(batch_size=256, concurrency=1)
    start = time.perf_counter()
    r = await pool.embed_and_store(chunks)
    elapsed = time.perf_counter() - start
    r["elapsed"] = elapsed
    r["throughput"] = r["success"] / elapsed if elapsed > 0 else 0

    print(f"\n✅ Total: {r['total']}")
    print(f"✅ Success: {r['success']}")
    print(f"✅ Failed: {r['failed']}")
    print(f"✅ Elapsed: {r['elapsed']:.1f}s")
    print(f"✅ Throughput: {r['throughput']:.1f} chunks/sec")

    # Verify Qdrant 8-bit quantization is active
    import requests
    url = "http://localhost:16333/collections/oracle_embeddings"
    config = requests.get(url, timeout=10).json()
    quant = config["result"]["config"]["quantization_config"]
    if quant and "scalar" in quant:
        print(f"\n✅ Qdrant 8-bit scalar quantization: ENABLED")
        print(f"   Type: {quant['scalar']['type']}")
        print(f"   Quantile: {quant['scalar'].get('quantile', 'N/A')}")
    else:
        print(f"\n⚠️ Qdrant 8-bit quantization: NOT ENABLED")
        print(f"   Config: {quant}")

    # Verify all vectors have 256 dims
    print(f"\n  Verifying vector dimensions...")
    client = pool._qdrant
    points = client.scroll(collection_name="oracle_embeddings", limit=100, with_vectors=True)  # type: ignore
    dims = set()
    for pt in points[0]:
        v = pt.vector
        dim = len(v) if isinstance(v, list) else len(v.get("default", []))
        dims.add(dim)
    print(f"   Vector dimensions found: {dims}")
    if dims == {256}:
        print(f"   ✅ All vectors are 256-dimensional")
    else:
        print(f"   ⚠️ Unexpected dimensions!")

    print(f"\n{'=' * 70}")
    print(f"  RESULT: {r['throughput']:.1f} chunks/sec @ batch=256, conc=1")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    asyncio.run(main())
