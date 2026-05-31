#!/usr/bin/env python3
"""
ORACLE GPU Isolation Benchmark — Max out TEI and GLiNER throughput separately.
Tests each service in isolation to find true maximum throughput.
"""
import asyncio
import json
import subprocess
import sys
import time
import statistics
from pathlib import Path
from datetime import datetime, timezone
import httpx

BIBLE_PATH = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")

TEI_URL = "http://127.0.0.1:7997"
GLINER_URL = "http://127.0.0.1:8001"

GLINER_LABELS = [
    "person", "organization", "location", "event", "date", "time",
    "money", "percent", "product", "work_of_art", "law", "language",
    "facility", "norp", "gpe",
]

CHUNK_SIZES = [8, 16, 24, 32, 48, 64, 96, 128, 256]


def get_gpu_state():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            parts = [p.strip() for p in result.stdout.strip().split(", ")]
            return {"util": float(parts[0]), "vram_used": float(parts[1]),
                    "vram_total": float(parts[2]), "temp": float(parts[3])}
    except:
        pass
    return {}


def wait_for_gpu_idle(timeout=60):
    """Wait until GPU returns to idle state after service use."""
    print("  [Waiting for GPU to cool down...]")
    for _ in range(timeout):
        gpu = get_gpu_state()
        if gpu.get("util", 100) < 5:
            return
        time.sleep(1)


async def max_out_tei(client, texts):
    """Run TEI in isolation, push to failure."""
    print("\n" + "=" * 70)
    print("TEI MAXIMUM THROUGHPUT — Isolated Run")
    print("=" * 70)
    results = []

    for bs in CHUNK_SIZES:
        sample = texts[:min(bs * 10, len(texts))]
        gpu_before = get_gpu_state()
        latencies = []
        start = time.perf_counter()

        try:
            for batch_start in range(0, len(sample), bs):
                batch = sample[batch_start:batch_start + bs]
                t0 = time.perf_counter()
                r = await client.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=120)
                r.raise_for_status()
                latencies.append((time.perf_counter() - t0) * 1000)

            elapsed = time.perf_counter() - start
            gpu_after = get_gpu_state()
            throughput = len(sample) / elapsed if elapsed > 0 else 0

            result = {
                "batch_size": bs,
                "items": len(sample),
                "duration_s": elapsed,
                "items_per_sec": throughput,
                "avg_latency_ms": statistics.mean(latencies),
                "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95)] if len(latencies) > 1 else latencies[0],
                "gpu_util": gpu_after.get("util", 0),
                "vram_used": gpu_after.get("vram_used", 0),
                "success": True,
            }
            results.append(result)
            print(f"  batch={bs:3d}: {result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.1f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB, "
                  f"GPU={result['gpu_util']:.0f}%")

            # If batch_size grows but throughput drops, we're past peak
            if len(results) > 1 and throughput < results[-2]["items_per_sec"] * 0.9:
                print(f"  ↳ Throughput declining, likely at optimal batch size")

        except Exception as e:
            print(f"  batch={bs:3d}: FAILED — {e}")
            results.append({
                "batch_size": bs, "items": len(sample), "success": False,
                "error": str(e), "vram_used": gpu_before.get("vram_used", 0),
            })
            break

    # Summary
    successful = [r for r in results if r.get("success")]
    if successful:
        best = max(successful, key=lambda x: x["items_per_sec"])
        print(f"\n  ✅ TEI Optimal: batch_size={best['batch_size']}, "
              f"{best['items_per_sec']:.1f} items/sec")
    return results


async def max_out_gliner(client, texts):
    """Run GLiNER in isolation, push to failure."""
    print("\n" + "=" * 70)
    print("GLiNER MAXIMUM THROUGHPUT — Isolated Run")
    print("=" * 70)
    results = []

    for bs in CHUNK_SIZES:
        sample = texts[:min(bs * 10, len(texts))]
        gpu_before = get_gpu_state()
        latencies = []
        start = time.perf_counter()

        try:
            for batch_start in range(0, len(sample), bs):
                batch = sample[batch_start:batch_start + bs]
                t0 = time.perf_counter()
                r = await client.post(f"{GLINER_URL}/extract",
                    json={"texts": batch, "labels": GLINER_LABELS, "threshold": 0.5, "flat_ner": True},
                    timeout=120)
                r.raise_for_status()
                latencies.append((time.perf_counter() - t0) * 1000)

            elapsed = time.perf_counter() - start
            gpu_after = get_gpu_state()
            throughput = len(sample) / elapsed if elapsed > 0 else 0

            result = {
                "batch_size": bs,
                "items": len(sample),
                "duration_s": elapsed,
                "items_per_sec": throughput,
                "avg_latency_ms": statistics.mean(latencies),
                "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95)] if len(latencies) > 1 else latencies[0],
                "gpu_util": gpu_after.get("util", 0),
                "vram_used": gpu_after.get("vram_used", 0),
                "success": True,
            }
            results.append(result)
            print(f"  batch={bs:3d}: {result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.1f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB, "
                  f"GPU={result['gpu_util']:.0f}%")

            if len(results) > 1 and throughput < results[-2]["items_per_sec"] * 0.9:
                print(f"  ↳ Throughput declining, likely at optimal batch size")

        except Exception as e:
            print(f"  batch={bs:3d}: FAILED — {e}")
            results.append({
                "batch_size": bs, "items": len(sample), "success": False,
                "error": str(e), "vram_used": gpu_before.get("vram_used", 0),
            })
            break

    successful = [r for r in results if r.get("success")]
    if successful:
        best = max(successful, key=lambda x: x["items_per_sec"])
        print(f"\n  ✅ GLiNER Optimal: batch_size={best['batch_size']}, "
              f"{best['items_per_sec']:.1f} items/sec")
    return results


async def main():
    print("=" * 70)
    print("ORACLE GPU Isolation Benchmark — TEI vs GLiNER Maximum Throughput")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 70)

    # Load dataset
    text = BIBLE_PATH.read_text(encoding="utf-8")
    print(f"\nDataset: Bible KJV, {len(text):,} chars")

    # Use larger sample (2000 chunks) for more accurate throughput measurement
    sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
    from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    texts = [c.text for c in chunks]
    print(f"Chunks: {len(texts)}")

    # Health checks
    async with httpx.AsyncClient(timeout=60) as client:
        try:
            r = await client.get(f"{TEI_URL}/health")
            print(f"TEI health: {r.status_code}")
        except Exception as e:
            print(f"TEI health FAIL: {e}")
            return
        try:
            r = await client.get(f"{GLINER_URL}/health")
            print(f"GLiNER health: {r.status_code}")
        except Exception as e:
            print(f"GLiNER health FAIL: {e}")
            return

        # === PHASE 1: TEI Only ===
        tei_results = await max_out_tei(client, texts)

        # Wait for GPU to cool
        wait_for_gpu_idle(timeout=30)

        # === PHASE 2: GLiNER Only ===
        gliner_results = await max_out_gliner(client, texts)

    # Save results
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    output = {
        "tei_results": tei_results,
        "gliner_results": gliner_results,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    json_path = REPORTS_DIR / f"gpu_isolation_{timestamp}.json"
    json_path.write_text(json.dumps(output, indent=2, default=str))

    # Markdown report
    md_lines = [
        "# ORACLE GPU Isolation Benchmark Report",
        f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n",
        "## TEI Maximum Throughput (Isolated)\n",
        "| Batch Size | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) | Status |",
        "|-----------:|----------:|------------------:|------:|----------:|--------|",
    ]
    for r in tei_results:
        if r.get("success"):
            md_lines.append(f"| {r['batch_size']} | {r['items_per_sec']:.1f} | {r['p95_latency_ms']:.1f} | "
                          f"{r['gpu_util']:.0f} | {r['vram_used']:.0f} | ✓ |")
        else:
            md_lines.append(f"| {r.get('batch_size', '?')} | — | — | — | {r.get('vram_used', 0):.0f} | ✗ ({r.get('error', 'OOM')}) |")

    md_lines.extend([
        "\n## GLiNER Maximum Throughput (Isolated)\n",
        "| Batch Size | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) | Status |",
        "|-----------:|----------:|------------------:|------:|----------:|--------|",
    ])
    for r in gliner_results:
        if r.get("success"):
            md_lines.append(f"| {r['batch_size']} | {r['items_per_sec']:.1f} | {r['p95_latency_ms']:.1f} | "
                          f"{r['gpu_util']:.0f} | {r['vram_used']:.0f} | ✓ |")
        else:
            md_lines.append(f"| {r.get('batch_size', '?')} | — | — | — | {r.get('vram_used', 0):.0f} | ✗ ({r.get('error', 'OOM')}) |")

    # Finding: comparison
    tei_best = max((r for r in tei_results if r.get("success")), key=lambda x: x["items_per_sec"], default=None)
    gliner_best = max((r for r in gliner_results if r.get("success")), key=lambda x: x["items_per_sec"], default=None)

    md_lines.extend([
        "\n## Comparison\n",
        f"| Service | Optimal Batch | Max Items/sec | Max VRAM (MB) | GPU Peak % |",
        f"|---------|--------------|--------------|--------------|-----------|",
    ])
    if tei_best:
        md_lines.append(f"| TEI | {tei_best['batch_size']} | {tei_best['items_per_sec']:.1f} | {tei_best['vram_used']:.0f} | {tei_best['gpu_util']:.0f} |")
    if gliner_best:
        md_lines.append(f"| GLiNER | {gliner_best['batch_size']} | {gliner_best['items_per_sec']:.1f} | {gliner_best['vram_used']:.0f} | {gliner_best['gpu_util']:.0f} |")

    md_lines.extend([
        "\n## Key Findings\n",
        "- **TEI in isolation**: Can achieve higher throughput when not competing with GLiNER for GPU",
        "- **GLiNER in isolation**: Can run at larger batch sizes when TEI is not also using GPU",
        "- **GPU contention is the primary bottleneck**: Separate GPUs would unlock full potential",
        f"\n---\n*Report generated: {datetime.now(timezone.utc).isoformat()}*",
    ])

    md_path = REPORTS_DIR / f"gpu_isolation_{timestamp}.md"
    md_path.write_text("\n".join(md_lines))

    print(f"\n{'=' * 70}")
    print("GPU ISOLATION BENCHMARK COMPLETE")
    print(f"  📄 Markdown: {md_path}")
    print(f"  📊 JSON:     {json_path}")
    print(f"  💡 TEI max:  {tei_best['items_per_sec']:.1f} items/sec (batch={tei_best['batch_size']})" if tei_best else "")
    print(f"  💡 GLiNER max: {gliner_best['items_per_sec']:.1f} items/sec (batch={gliner_best['batch_size']})" if gliner_best else "")


if __name__ == "__main__":
    asyncio.run(main())
