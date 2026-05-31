#!/usr/bin/env python3
"""
ORACLE TEI Stress Test — Push to the absolute limit with higher concurrencies.
Then install the best config as the production default.
"""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
TEI_URL = "http://127.0.0.1:7997"
BIBLE_PATH = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker


def get_gpu_state():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
                           "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            p = [x.strip() for x in r.stdout.strip().split(", ")]
            return {"util": float(p[0]), "vram_used": float(p[1]), "vram_total": float(p[2])}
    except:
        pass
    return {}


async def tei_embed(client, texts):
    r = await client.post(f"{TEI_URL}/embed", json={"inputs": texts}, timeout=120)
    r.raise_for_status()
    return r.json()


async def run_test(chunks, batch, conc):
    sem = asyncio.Semaphore(conc)
    total_start = time.perf_counter()
    success, fail, latency_sum = 0, 0, 0.0

    async def worker(client, batch_texts):
        nonlocal success, fail, latency_sum
        async with sem:
            t0 = time.perf_counter()
            try:
                await tei_embed(client, batch_texts)
                latency_sum += time.perf_counter() - t0
                success += len(batch_texts)
            except Exception:
                fail += 1

    all_batches = [chunks[i:i+batch] for i in range(0, len(chunks), batch)]

    async with httpx.AsyncClient(timeout=120) as client:
        tasks = [worker(client, b) for b in all_batches]
        await asyncio.gather(*tasks)

    elapsed = time.perf_counter() - total_start
    gpu = get_gpu_state()
    return {
        "batch": batch, "conc": conc, "items": len(chunks),
        "duration": elapsed, "success": success, "fail": fail,
        "items_per_sec": success / elapsed if elapsed > 0 else 0,
        "gpu_util": gpu.get("util", 0), "vram": gpu.get("vram_used", 0),
    }


async def main():
    print("=" * 70)
    print("TEI STRESS TEST — Finding Absolute Maximum")
    print("=" * 70)

    # Load chunks
    text = BIBLE_PATH.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = [c.text for c in (await chunker.chunk(text=text, document_id="bible_kjv"))]
    print(f"Chunks: {len(chunks)}")

    configurations = [
        (256, 40), (256, 48), (256, 56), (256, 64),
        (256, 80), (256, 96), (256, 128),
        (512, 32), (512, 40), (512, 48), (512, 56), (512, 64),
        (512, 80), (512, 96), (512, 128),
    ]

    results = []
    for i, (bs, conc) in enumerate(configurations):
        print(f"  [{i+1}/{len(configurations)}] batch={bs}, conc={conc}...", end="", flush=True)
        result = await run_test(chunks, bs, conc)
        results.append(result)
        print(f" {result['items_per_sec']:.1f} items/sec, {result['success']}/{result['items']} items, {result['fail']} fails, VRAM={result['vram']:.0f}MB")

    # Find best
    best = max([r for r in results if r["fail"] == 0],
              key=lambda x: x["items_per_sec"], default=None)

    if best:
        print(f"\n{'=' * 70}")
        print(f"  🏆 BEST: batch={best['batch']}, conc={best['conc']}")
        print(f"  🏆 Throughput: {best['items_per_sec']:.1f} items/sec")
        print(f"  🏆 VRAM: {best['vram']:.0f}MB")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_stress_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2, default=str))
    print(f"  📊 JSON: {json_path}")

    if best:
        # Suggest docker-compose.yml patch
        print(f"\n[Docker config update for production]")
        print(f"  Current: --max-client-batch-size 256 --max-concurrent-requests 256")
        print(f"  Best found: batch={best['batch']}, concurrency implied by client={best['conc']}")
        print(f"  Recommendation: Run pipeline with batch_size={best['batch']}, worker_concurrency={best['conc']}")


if __name__ == "__main__":
    asyncio.run(main())
