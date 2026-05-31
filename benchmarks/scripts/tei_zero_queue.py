#!/usr/bin/env python3
"""
TEI Throughput with ZERO queue buildup.
Hypothesis: batch=256, concurrency=1 (sequential) gives max throughput
because GPU processes serially anyway. Longer queue = longer wait, worse throughput.
"""
import asyncio
import time
import sys
from pathlib import Path

sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
from oracle.ingestion.concurrent_embedding import ConcurrentEmbeddingPool

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")


async def get_chunks():
    with open(BIBLE, "r", encoding="utf-8") as f:
        text = f.read()
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64, max_chunks=50000)
    return [(c.text, f"bible_kjv_{i:05d}", {"source": "bible_kjv", "index": i}) for i, c in enumerate(await chunker.chunk(text=text, document_id="bible_kjv"))]


async def bench(chunks, batch_size, conc):
    pool = ConcurrentEmbeddingPool(batch_size=batch_size, concurrency=conc)
    start = time.perf_counter()
    r = await pool.embed_and_store(chunks)
    r["elapsed"] = time.perf_counter() - start
    return r


async def main():
    chunks = await get_chunks()
    print(f"Chunks: {len(chunks)}")
    configs = [
        (256, 1), (256, 2), (128, 1), (128, 2), (64, 1), (64, 2), (32, 1), (32, 2),
        (16, 1), (32, 4), (64, 4), (128, 4), (256, 4)
    ]
    for bs, conc in configs:
        print(f"\n  Testing batch={bs}, conc={conc}...", end="", flush=True)
        # Duplicate chunks 5x for better measurement
        test = chunks * 5
        r = await bench(test, bs, conc)
        print(f" {r['throughput']:.1f} items/sec, {r['success']}/{r['total']} ok, {r['elapsed']:.1f}s")


if __name__ == "__main__":
    asyncio.run(main())
