#!/usr/bin/env python3
"""Validate that batch=256, conc=32 actually works without failures."""
import asyncio
import json
import subprocess
import sys
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

TEI_URL = "http://127.0.0.1:7997"
BIBLE_PATH = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker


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


async def test_config(client, chunks, batch_size, conc):
    sem = asyncio.Semaphore(conc)
    batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]
    success_count, fail_count = 0, 0
    start = time.perf_counter()

    async def fire(batch):
        async with sem:
            try:
                r = await client.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=30)
                r.raise_for_status()
                return len(batch), True
            except Exception:
                return 0, False

    results = await asyncio.gather(*[fire(b) for b in batches])
    elapsed = time.perf_counter() - start
    for count, ok in results:
        if ok:
            success_count += count
        else:
            fail_count += 1

    gpu = get_gpu()
    return {
        "batch_size": batch_size, "conc": conc,
        "success": success_count, "fail": fail_count, "duration": elapsed,
        "items_per_sec": success_count / elapsed if elapsed > 0 else 0,
        "gpu_util": gpu.get("util", 0), "vram": gpu.get("vram", 0),
    }


async def main():
    print("=" * 70)
    print("TEI CONFIG VALIDATION (No failure tolerance)")
    print("=" * 70)

    text = BIBLE_PATH.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = [c.text for c in (await chunker.chunk(text=text, document_id="bible_kjv"))]
    print(f"Chunks: {len(chunks)} (~700 tokens avg each)")

    configs = [
        (16, 16), (16, 32), (32, 16), (32, 32),
        (64, 16), (64, 32), (128, 16), (128, 32),
        (256, 16), (256, 24), (256, 32), (256, 40), (256, 48),
    ]

    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for bs, conc in configs:
            result = await test_config(client, chunks, bs, conc)
            results.append(result)
            ok = "✓" if result["fail"] == 0 else f"✗ ({result['fail']} fail)"
            print(f"  batch={bs:3d}, conc={conc}: {result['items_per_sec']:6.1f} items/sec, "
                  f"{result['success']}/{len(chunks)} ok, {ok}")

    # Best 0-failure config
    clean = [r for r in results if r["fail"] == 0]
    best = max(clean, key=lambda x: x["items_per_sec"]) if clean else None

    print(f"\n{'=' * 70}")
    if best:
        print(f"  🏆 BEST CLEAN: batch={best['batch_size']}, conc={best['conc']}")
        print(f"  🏆 Throughput: {best['items_per_sec']:.1f} items/sec (100% success)")
    else:
        print("  ⚠️ NO clean config found — all configs had failures")
    print(f"{'=' * 70}")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_validation_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2))
    print(f"  📊 Saved: {json_path}")

    return best


if __name__ == "__main__":
    asyncio.run(main())
