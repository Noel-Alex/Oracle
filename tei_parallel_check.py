#!/usr/bin/env python3
"""Check exact concurrent request limit"""
import asyncio, sys
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
import httpx, time

async def get_chunks():
    text = open("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt", "r").read()
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512, chunk_overlap=64, max_chunks=50000)
    return [c.text for c in await chunker.chunk(text=text, document_id="bible_kjv")]

async def test_conc(chunks, conc):
    sem = asyncio.Semaphore(conc)
    batches = [chunks[i:i+64] for i in range(0, len(chunks), 64)]
    async def fire(batch):
        async with sem:
            try:
                async with httpx.AsyncClient(timeout=120) as c:
                    r = await c.post("http://127.0.0.1:7997/embed", json={"inputs": batch}, timeout=60)
                    return r.status_code == 200
            except:
                return False
    results = await asyncio.gather(*[fire(b) for b in batches[:conc+2]])  # test conc+2 batches
    ok = sum(results)
    print(f"  conc={conc}: {ok}/{len(results)} succeeded")
    return ok

async def main():
    print("Checking exact concurrent request limit...")
    chunks = await get_chunks()
    for c in [1, 2, 3, 4, 5, 6, 7, 8]:
        await test_conc(chunks, c)

if __name__ == "__main__":
    asyncio.run(main())
