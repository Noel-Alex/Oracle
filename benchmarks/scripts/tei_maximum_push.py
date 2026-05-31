#!/usr/bin/env python3
"""
ORACLE TEI Maximum Push — Find the absolute ceiling with ultra-high TEI limits.
Uses aggressive batching and concurrency to saturate the GPU fully.
"""
import asyncio
import json
import statistics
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


async def embed_batch(client, batch):
    r = await client.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=120)
    r.raise_for_status()
    return r.json()


async def run_test(client, chunks, batch_size, concurrency):
    sem = asyncio.Semaphore(concurrency)
    batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]
    latencies = []
    start = time.perf_counter()

    async def fire(batch):
        async with sem:
            t0 = time.perf_counter()
            try:
                await embed_batch(client, batch)
                return (time.perf_counter() - t0, True)
            except Exception:
                return (0, False)

    results = await asyncio.gather(*[fire(b) for b in batches])
    elapsed = time.perf_counter() - start
    gpu = get_gpu()

    ok = [(lat, ok) for lat, ok in results if ok]
    latencies = [lat for lat, _ in ok]

    return {
        "batch": batch_size, "conc": concurrency, "items": len(chunks),
        "duration": elapsed, "success": len(ok), "fail": len(results) - len(ok),
        "items_per_sec": len(chunks) / elapsed if elapsed > 0 else 0,
        "avg_lat_ms": (statistics.mean(latencies) * 1000) if latencies else 0,
        "p95_lat_ms": (sorted(latencies)[int(len(latencies) * 0.95)] * 1000) if len(latencies) > 1 else (latencies[0] * 1000 if latencies else 0),
        "gpu_util": gpu.get("util", 0), "vram": gpu.get("vram", 0),
    }


async def main():
    print("=" * 70)
    print("TEI MAXIMUM PUSH — Ultra-High Limits Active")
    print("=" * 70)
    info = json.loads(subprocess.run(["curl", "-s", "-m", "5", f"{TEI_URL}/info"],
                                     capture_output=True, text=True, timeout=10).stdout)
    print(f"TEI limits: max_conc={info['max_concurrent_requests']}, max_batch_tokens={info['max_batch_tokens']}, max_client_batch={info['max_client_batch_size']}, max_batch_req={info['max_batch_requests']}")

    # Load chunks
    text = BIBLE_PATH.read_text(encoding="utf-8")
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = [c.text for c in (await chunker.chunk(text=text, document_id="bible_kjv"))]
    print(f"Chunks: {len(chunks)}")

    # Configurations to push harder
    configs = [
        (128, 32), (128, 40), (128, 48), (128, 56), (128, 64),
        (256, 32), (256, 40), (256, 48), (256, 56), (256, 64),
        (256, 80), (256, 96), (256, 128), (256, 160), (256, 192),
        (512, 32), (512, 40), (512, 48), (512, 56), (512, 64),
        (512, 80), (512, 96), (512, 128), (512, 160), (512, 192),
    ]

    results = []
    async with httpx.AsyncClient(timeout=120) as client:
        for bs, conc in configs:
            gpu_before = get_gpu()
            print(f"  batch={bs:3d}, conc={conc:3d}: ", end="", flush=True)

            result = await run_test(client, chunks, bs, conc)
            results.append(result)
            print(f"{result['items_per_sec']:.1f} items/sec, "
                  f"{result['success']}/{result['items']} ok, {result['fail']} fails, "
                  f"avg_lat={result['avg_lat_ms']:.0f}ms, p95={result['p95_lat_ms']:.0f}ms, "
                  f"GPU={result['gpu_util']:.0f}%, VRAM={result['vram']:.0f}MB")

            if result["fail"] > result["success"]:
                print(f"    -> Too many failures, stopping this batch_size")
                break

    # Best result
    best = max([r for r in results if r["fail"] == 0 and r["items_per_sec"] > 0],
              key=lambda x: x["items_per_sec"], default=None)

    if best:
        print(f"\n{'=' * 70}")
        print(f"  🏆 BEST: batch={best['batch']}, conc={best['conc']}")
        print(f"  🏆 Throughput: {best['items_per_sec']:.1f} items/sec")
        print(f"  🏆 Latency: p95={best['p95_lat_ms']:.0f}ms")
        print(f"  🏆 GPU: {best['gpu_util']:.0f}%, VRAM: {best['vram']:.0f}MB")
        print(f"{'=' * 70}")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_maximum_{timestamp}.json"
    json_path.write_text(json.dumps({"results": results, "best": best, "tei_config": {
        "max_concurrent_requests": info["max_concurrent_requests"],
        "max_batch_tokens": info["max_batch_tokens"],
        "max_client_batch_size": info["max_client_batch_size"],
        "max_batch_requests": info["max_batch_requests"],
    }}, indent=2, default=str))
    print(f"  📊 JSON: {json_path}")

    # Markdown
    md = f"""# ORACLE TEI Maximum Push ({timestamp})

## TEI Limits
- `max_concurrent_requests`: {info['max_concurrent_requests']}
- `max_batch_tokens`: {info['max_batch_tokens']}
- `max_client_batch_size`: {info['max_client_batch_size']}
- `max_batch_requests`: {info['max_batch_requests']}

## Results

| Batch | Conc. | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) |
|------:|------:|----------:|------------------:|------:|----------:|
"""
    for r in results:
        md += f"| {r['batch']} | {r['conc']} | {r['items_per_sec']:.1f} | {r['p95_lat_ms']:.0f} | {r['gpu_util']:.0f} | {r['vram']:.0f} |\n"

    if best:
        md += f"\n**Best: batch={best['batch']}, conc={best['conc']} -> {best['items_per_sec']:.1f} items/sec**\n"

    md_path = REPORTS_DIR / f"tei_maximum_{timestamp}.md"
    md_path.write_text(md)
    print(f"  📄 Markdown: {md_path}")


if __name__ == "__main__":
    asyncio.run(main())
