#!/usr/bin/env python3
"""
Final end-to-end pipeline test using the actual production AsyncEmbeddingPool.
"""
import asyncio, time, sys
from pathlib import Path
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
from oracle.ingestion.embedding import AsyncEmbeddingPool

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")

async def main():
    print("=" * 70)
    print("FINAL E2E PIPELINE TEST (batch=32, AsyncEmbeddingPool)")
    print("=" * 70)
    
    # Chunk
    text = BIBLE.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64, max_chunks=50000)
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    chunks_data = [(c.text, f"bible_kjv_{i:05d}", {"source": "bible_kjv", "index": i}) for i, c in enumerate(chunks)]
    print(f"Chunks: {len(chunks_data)}")
    
    # Embed with production pool
    start = time.perf_counter()
    pool = AsyncEmbeddingPool(
        max_workers=4,
        worker_config={"batch_size": 32, "tei_url": "http://127.0.0.1:7997"},
    )
    results = await pool.embed_batch(chunks_data, batch_size=32)
    elapsed = time.perf_counter() - start
    
    success = sum(1 for r in results if r.success)
    print(f"\n  Success: {success}/{len(results)}")
    print(f"  Elapsed: {elapsed:.1f}s")
    print(f"  Throughput: {success / elapsed if elapsed > 0 else 0:.1f} items/sec")
    print(f"{'=' * 70}")

if __name__ == "__main__":
    asyncio.run(main())
