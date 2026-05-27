#!/usr/bin/env python3
"""
Batch size sweet spot sweep for 0-failure throughput.
Tests batch=32, 48, 64, 96 at conc=1.
"""
import asyncio, time, sys
from pathlib import Path
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
import httpx

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
TEI_URL = "http://127.0.0.1:7997"

async def get_chunks():
    text = BIBLE.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64, max_chunks=50000)
    return [c.text for c in await chunker.chunk(text=text, document_id="bible_kjv")]

async def bench(chunks, batch_size, conc=1):
    batches = [chunks[i:i+batch_size] for i in range(0, len(chunks), batch_size)]
    sem = asyncio.Semaphore(conc)
    start = time.perf_counter()
    async def fire(batch):
        async with sem:
            try:
                async with httpx.AsyncClient(timeout=120) as c:
                    r = await c.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=60)
                    r.raise_for_status()
                    return len(batch), True
            except Exception:
                return 0, False
    results = await asyncio.gather(*[fire(b) for b in batches])
    elapsed = time.perf_counter() - start
    success = sum(count for count, ok in results if ok)
    return {"batch_size": batch_size, "conc": conc, "success": success, 
            "elapsed": elapsed, "throughput": success / elapsed if elapsed > 0 else 0}

async def main():
    print("=" * 70)
    print("BATCH SWEET SPOT (conc=1, 0 failures)")
    print("=" * 70)
    chunks = await get_chunks()
    print(f"Chunks: {len(chunks)}")
    for bs in [32, 48, 64, 80, 96]:
        print(f"  batch={bs}...", end="", flush=True)
        r = await bench(chunks * 3, bs, conc=1)
        print(f" {r['throughput']:.1f} items/sec, {r['success']}/{len(chunks)*3} ok, {r['elapsed']:.1f}s")
    print(f"\n{'=' * 70}\n  max_batch_tokens=131072 (TEI limit)")
    print(f"{'=' * 70}")

if __name__ == "__main__":
    asyncio.run(main())
