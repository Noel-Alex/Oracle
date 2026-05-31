#!/usr/bin/env python3
"""TEI Wall-Clock Throughput (including retries) vs 0-failure approach."""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

TEI_URL = "http://127.0.0.1:7997"
BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker


class TEIEmbedder:
    def __init__(self, batch_size, concurrency, max_retries=3):
        self.batch_size = batch_size
        self.concurrency = concurrency
        self.max_retries = max_retries
        self.sem = asyncio.Semaphore(concurrency)
        self.url = TEI_URL

    async def _embed(self, client, batch, retries=0):
        async with self.sem:
            try:
                r = await client.post(f"{self.url}/embed", json={"inputs": batch}, timeout=60)
                r.raise_for_status()
                return True
            except Exception as e:
                if retries < self.max_retries:
                    await asyncio.sleep(0.5 * (2 ** retries))
                    return await self._embed(client, batch, retries + 1)
                return False

    async def run(self, client, texts):
        batches = [texts[i:i + self.batch_size] for i in range(0, len(texts), self.batch_size)]
        success, fail = 0, 0
        start = time.perf_counter()
        for b in batches:
            if await self._embed(client, b):
                success += len(b)
            else:
                fail += 1
        elapsed = time.perf_counter() - start
        return success, fail, elapsed


async def main():
    print("=" * 70)
    print("TEI WALL-CLOCK THROUGHPUT (includes retries)")
    print("=" * 70)
    chunks = [c.text for c in (await SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
            chunk_overlap=64, max_chunks=50000).chunk(text=BIBLE.read_text(encoding="utf-8"), document_id="x"))]
    print(f"Chunks: {len(chunks)}")

    configs = [
        (16, 16, 3),   # Conservative
        (64, 16, 3),   # Medium
        (128, 32, 3),  # Aggressive
        (256, 32, 3),  # Max
    ]

    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for bs, conc, retries in configs:
            print(f"\n  Testing batch={bs}, conc={conc}, retries={retries}...", end="", flush=True)
            embedder = TEIEmbedder(bs, conc, retries)
            success, fail, elapsed = await embedder.run(client, chunks)
            ips = success / elapsed if elapsed > 0 else 0
            print(f" {ips:.1f} ips, {success}/{len(chunks)} ok, {fail} fails, {elapsed:.1f}s")
            results.append({"bs": bs, "conc": conc, "retries": retries, "success": success, "fail": fail,
                           "ips": ips, "elapsed": elapsed})

    best = max(results, key=lambda x: x["ips"])
    print(f"\n{'=' * 70}")
    print(f"  🏆 BEST WALL-CLOCK: batch={best['bs']}, conc={best['conc']}, retries={best['retries']}")
    print(f"  🏆 Throughput: {best['ips']:.1f} items/sec (including retries)")
    print(f"  🏆 Success: {best['success']}/{len(chunks)}, Fails: {best['fail']}")
    print(f"{'=' * 70}")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_wallclock_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2, default=str))
    print(f"  📊 Saved: {json_path}")


if __name__ == "__main__":
    asyncio.run(main())
