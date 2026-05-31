#!/usr/bin/env python3
"""Fine-grained sweep around batch=64, conc=8-16 to find the best 0-failure throughput."""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

TEI_URL = "http://127.0.0.1:7997"
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker

BIBLE = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")


def get_gpu():
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
                           "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            p = [x.strip() for x in r.stdout.strip().split(", ")]
            return {"util": float(p[0]), "vram": float(p[1]), "total": float(p[2])}
    except:
        pass
    return {}


async def test(client, chunks, bs, conc):
    sem = asyncio.Semaphore(conc)
    batches = [chunks[i:i+bs] for i in range(0, len(chunks), bs)]
    success, fail, latencies = 0, 0, []
    start = time.perf_counter()

    async def fire(b):
        async with sem:
            t0 = time.perf_counter()
            try:
                r = await client.post(f"{TEI_URL}/embed", json={"inputs": b}, timeout=60)
                r.raise_for_status()
                return len(b), True, time.perf_counter() - t0
            except Exception:
                return 0, False, 0

    results = await asyncio.gather(*[fire(b) for b in batches])
    elapsed = time.perf_counter() - start
    for count, ok, lat in results:
        if ok:
            success += count
        else:
            fail += 1

    gpu = get_gpu()
    return {
        "bs": bs, "conc": conc, "success": success, "fail": fail,
        "duration": elapsed, "ips": success / elapsed if elapsed > 0 else 0,
        "gpu": gpu.get("util", 0), "vram": gpu.get("vram", 0),
    }


async def main():
    print("=" * 70)
    print("TEI SWEET SPOT (fine-grained, 0-tolerance for failures)")
    print("=" * 70)
    chunks = [c.text for c in (await SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                            chunk_overlap=64, max_chunks=50000).chunk(text=BIBLE.read_text(encoding="utf-8"), document_id="x"))]
    print(f"Chunks: {len(chunks)}")

    configs = [
        (8, 4), (8, 8), (8, 12), (8, 16),
        (16, 4), (16, 8), (16, 12), (16, 16), (16, 20), (16, 24),
        (32, 4), (32, 8), (32, 12), (32, 16), (32, 20), (32, 24),
        (64, 4), (64, 8), (64, 12), (64, 16), (64, 20), (64, 24),
        (128, 4), (128, 8), (128, 12), (128, 16), (128, 20), (128, 24),
    ]

    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for bs, conc in configs:
            r = await test(client, chunks, bs, conc)
            results.append(r)
            ok = "✓" if r["fail"] == 0 else f"✗ ({r['fail']})"
            print(f"  bs={bs:3d}, conc={conc:2d}: {r['ips']:5.1f} ips, {r['success']}/{len(chunks)} ok, {ok}, vram={r['vram']:.0f}MB")

    clean = [r for r in results if r["fail"] == 0]
    best = max(clean, key=lambda x: x["ips"]) if clean else None

    print(f"\n{'=' * 70}")
    if best:
        print(f"  🏆 BEST: bs={best['bs']}, conc={best['conc']}")
        print(f"  🏆 Throughput: {best['ips']:.1f} items/sec (100% success)")
        print(f"  🏆 GPU: {best['gpu']:.0f}%, VRAM: {best['vram']:.0f}MB")
    else:
        print("  ⚠️ NO 0-failure config found")
    print(f"{'=' * 70}")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_sweet_spot_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2, default=str))
    print(f"  📊 Saved: {json_path}")


if __name__ == "__main__":
    asyncio.run(main())
