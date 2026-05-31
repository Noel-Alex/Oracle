#!/usr/bin/env python3
"""
Benchmark: sequential vs concurrent embedding pipeline.
Tests real-world throughput for the Bible with 256-dim 8-bit Qdrant storage.
"""
import asyncio
import time
import sys
import os
from pathlib import Path

sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
from oracle.ingestion.concurrent_embedding import ConcurrentEmbeddingPool

# Old sequential pool
from oracle.ingestion.embedding import AsyncEmbeddingPool

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
REPORTS_DIR.mkdir(parents=True, exist_ok=True)


async def get_chunks():
    with open(BIBLE, "r", encoding="utf-8") as f:
        text = f.read()
    chunker = SemanticChunker(
        strategy=ChunkingStrategy.SEMANTIC,
        chunk_size=512,
        chunk_overlap=64,
        max_chunks=50000,
    )
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    return [(c.text, f"bible_kjv_{i:05d}", {"source": "bible_kjv", "index": i}) for i, c in enumerate(chunks)]


async def bench_sequential(chunks):
    print("\n[SEQUENTIAL] Using original AsyncEmbeddingPool...")
    pool = AsyncEmbeddingPool()
    start = time.perf_counter()
    results = await pool.embed_batch(chunks, batch_size=32)
    elapsed = time.perf_counter() - start
    success = sum(1 for r in results if r.success)
    return {"mode": "sequential", "success": success, "total": len(chunks), "elapsed": elapsed, "throughput": success / elapsed}


async def bench_concurrent(chunks, batch_size=16, conc=16):
    print(f"\n[CONCURRENT] Using ConcurrentEmbeddingPool (batch={batch_size}, conc={conc})...")
    pool = ConcurrentEmbeddingPool(batch_size=batch_size, concurrency=conc)
    start = time.perf_counter()
    result = await pool.embed_and_store(chunks)
    elapsed = time.perf_counter() - start
    result["mode"] = f"concurrent_bs{batch_size}_c{conc}"
    result["elapsed"] = elapsed
    result["throughput"] = result["success"] / elapsed if elapsed > 0 else 0
    return result


async def main():
    print("=" * 70)
    print("BENCHMARK: Sequential vs Concurrent Embedding Pipeline")
    print("=" * 70)
    chunks = await get_chunks()
    print(f"Total chunks: {len(chunks)}")

    # Sequential (with existing code, only if desired; very slow)
    # Uncomment to run, but it will take minutes
    # seq_result = await bench_sequential(chunks)
    # print(f"Sequential: {seq_result}")

    results = []

    # Concurrent sweeps: test multiple configs
    configs = [
        (8, 8), (16, 8), (16, 16), (32, 8), (32, 16), (64, 8), (64, 16), (128, 16), (256, 32)
    ]

    for bs, conc in configs:
        print(f"\n  Testing batch={bs}, conc={conc}...")
        # Duplicate chunks to get more data for throughput measurement
        test_chunks = chunks * 5  # 5x the data for better throughput measurement
        r = await bench_concurrent(test_chunks, batch_size=bs, conc=conc)
        results.append(r)
        print(f"    -> {r['throughput']:.1f} chunks/sec, {r['success']}/{r['total']} ok, {r['elapsed']:.1f}s")

    best = max(results, key=lambda x: x["throughput"])
    print(f"\n{'=' * 70}")
    print(f"  WINNER: {best['mode']} = {best['throughput']:.1f} chunks/sec")
    print(f"{'=' * 70}")

    # Save report
    import json
    from datetime import datetime, timezone
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"concurrent_embedding_benchmark_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2, default=str))
    print(f"  Saved: {json_path}")


if __name__ == "__main__":
    asyncio.run(main())
