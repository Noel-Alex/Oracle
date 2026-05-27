#!/usr/bin/env python3
"""
ORACLE TEI Honest Maximum Throughput
Measures actual successful embeddings/sec, accounting for failures.
"""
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


async def main():
    print("=" * 70)
    print("TEI HONEST THROUGHPUT — No false numbers")
    print("=" * 70)

    text = BIBLE_PATH.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = [c.text for c in (await chunker.chunk(text=text, document_id="bible_kjv"))]
    print(f"Chunks: {len(chunks)}")

    # Test each (batch, conc) combo reporting ONLY succeeded items/sec
    configs = [
        (16, 16), (32, 16), (64, 16), (128, 16), (256, 16),
        (16, 32), (32, 32), (64, 32), (128, 32), (256, 32),
        (16, 64), (32, 64), (64, 64), (128, 64), (256, 64),
    ]

    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for bs, conc in configs:
            sem = asyncio.Semaphore(conc)
            batches = [chunks[i:i + bs] for i in range(0, len(chunks), bs)]
            success, fail = 0, 0
            start = time.perf_counter()

            async def fire(client, batch):
                async with sem:
                    try:
                        r = await client.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=60)
                        r.raise_for_status()
                        return len(batch), True
                    except Exception:
                        return 0, False

            out = await asyncio.gather(*[fire(client, b) for b in batches])
            elapsed = time.perf_counter() - start
            for count, ok in out:
                if ok:
                    success += count
                else:
                    fail += 1

            gpu = get_gpu()
            result = {
                "batch": bs, "conc": conc, "success": success, "fail": fail,
                "success_items_per_sec": success / elapsed if elapsed > 0 else 0,
                "fail_rate": fail / (len(batches)) if batches else 0,
                "duration": elapsed, "gpu_util": gpu.get("util", 0), "vram": gpu.get("vram", 0),
            }
            results.append(result)
            ok_str = "✓" if result["fail_rate"] == 0 else f"{result['fail_rate']:.0%} fails"
            print(f"  batch={bs:3d}, conc={conc:3d}: {result['success_items_per_sec']:6.1f} embeds/sec, "
                  f"{result['success']}/{len(chunks)} ok, {result['fail']} batches failed, {ok_str}")

    # Best (highest non-zero fail_rate but 0 failures)
    best = max([r for r in results if r["fail"] == 0],
              key=lambda x: x["success_items_per_sec"], default=None)

    print(f"\n{'=' * 70}")
    if best:
        print(f"  🏆 BEST (0 failures): batch={best['batch']}, conc={best['conc']}")
        print(f"  🏆 ACTUAL THROUGHPUT: {best['success_items_per_sec']:.1f} embeds/sec")
        print(f"  🏆 GPU: {best['gpu_util']:.0f}%, VRAM: {best['vram']:.0f}MB")
    else:
        print("  ⚠️  NO config with 0 failures found")
    print(f"{'=' * 70}")

    # Highlight how dishonest raw numbers would be
    worst_fails = max(results, key=lambda x: x["fail"], default=None)
    if worst_fails and best:
        print(f"\nReality check:")
        print(f"  Best stable config: {best['success_items_per_sec']:.1f} embeds/sec (0% failures)")
        print(f"  Most failures:      batch={worst_fails['batch']}, conc={worst_fails['conc']} — {worst_fails['fail']} failed batches")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_honest_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best}, indent=2, default=str))
    print(f"  📊 JSON: {json_path}")


if __name__ == "__main__":
    asyncio.run(main())
