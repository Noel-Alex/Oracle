#!/usr/bin/env python3
"""
TEI Pipelined Throughput Benchmark v2
Tests the correct batch_size=64 (respecting max_batch_tokens=32768)
with varying concurrency to find the optimal pipelining level.
"""
import asyncio
import time
import sys
from pathlib import Path

sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
TEI_URL = "http://127.0.0.1:7997"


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
    return [c.text for c in chunks]


async def bench_pipelined(chunks, batch_size, conc):
    import httpx
    batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]
    sem = asyncio.Semaphore(conc)
    start = time.perf_counter()

    async def fire(batch):
        async with sem:
            try:
                async with httpx.AsyncClient(timeout=120) as client:
                    resp = await client.post(
                        f"{TEI_URL}/embed",
                        json={"inputs": batch},
                        timeout=60,
                    )
                    resp.raise_for_status()
                    return len(batch), True
            except Exception:
                return 0, False

    results = await asyncio.gather(*[fire(b) for b in batches])
    elapsed = time.perf_counter() - start
    success = sum(count for count, ok in results if ok)
    fail = sum(1 for count, ok in results if not ok)
    return {
        "batch_size": batch_size,
        "conc": conc,
        "success": success,
        "fail": fail,
        "elapsed": elapsed,
        "throughput": success / elapsed if elapsed > 0 else 0,
    }


async def main():
    print("=" * 70)
    print("TEI PIPELINED THROUGHPUT v2 (batch=64, respecting max_batch_tokens)")
    print("=" * 70)
    chunks = await get_chunks()
    print(f"Chunks: {len(chunks)}")

    configs = [
        (64, 1),   # Baseline (sequential)
        (64, 4),   # Light pipelining
        (64, 8),   # Moderate pipelining
        (64, 12),  # Higher pipelining
        (64, 16),  # Aggressive pipelining
        (64, 24),  # Very aggressive
        (64, 32),  # Max pipelining
    ]

    for batch_size, conc in configs:
        print(f"\n  batch={batch_size}, conc={conc}...", end="", flush=True)
        # Duplicate 4x for better measurement
        test = chunks * 4
        r = await bench_pipelined(test, batch_size, conc)
        print(f" {r['throughput']:.1f} items/sec, {r['success']}/{len(test)} ok, {r['fail']} fail, {r['elapsed']:.1f}s")

    print(f"\n{'=' * 70}")
    print("  Test complete. The sweet spot is where throughput peaks without failures.")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    asyncio.run(main())
