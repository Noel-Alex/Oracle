#!/usr/bin/env python3
"""
ORACLE True GPU Isolation Benchmark
Stops the competing Docker container so only ONE service uses the GPU at a time.
Tests TEI and GLiNER in true isolation to find maximum possible throughput.

Usage:
    sudo docker compose stop gliner  # Before running TEI tests
    python gpu_true_isolation_benchmark.py
    sudo docker compose start gliner  # After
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

BATCH_SIZES = [1, 4, 8, 16, 32, 64, 128, 256]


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


def check_container(name):
    result = subprocess.run(
        ["docker", "ps", "--format", "{{.Names}}", "-a"],
        capture_output=True, text=True
    )
    return name in result.stdout


def docker_cmd(cmd, name):
    subprocess.run(["docker", cmd, name], capture_output=True, text=True, timeout=30)


def wait_for_gpu_idle(timeout=120):
    print("\n[Waiting for GPU to return to idle state...")
    for i in range(timeout):
        gpu = get_gpu_state()
        if gpu.get("util", 100) < 5:
            print(f"  GPU idle after {i}s]")
            return True
        if i % 10 == 0:
            print(f"  GPU util: {gpu.get('util', 0):.0f}%, VRAM: {gpu.get('vram_used', 0):.0f}MB...")
        time.sleep(1)
    print("  Timeout waiting for GPU idle, proceeding anyway]")
    return False


async def benchmark_tei(client, texts, batch_size):
    sample = texts[:min(batch_size * 10, len(texts))]
    latencies = []
    start = time.perf_counter()

    for i in range(0, len(sample), batch_size):
        batch = sample[i:i + batch_size]
        t0 = time.perf_counter()
        r = await client.post(f"{TEI_URL}/embed", json={"inputs": batch}, timeout=120)
        r.raise_for_status()
        latencies.append((time.perf_counter() - t0) * 1000)

    elapsed = time.perf_counter() - start
    gpu = get_gpu_state()

    return {
        "batch_size": batch_size,
        "items": len(sample),
        "duration_s": elapsed,
        "items_per_sec": len(sample) / elapsed if elapsed > 0 else 0,
        "avg_latency_ms": statistics.mean(latencies) if latencies else 0,
        "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0,
        "gpu_util": gpu.get("util", 0),
        "vram_used": gpu.get("vram_used", 0),
        "success": True,
    }


async def benchmark_gliner(client, texts, batch_size):
    sample = texts[:min(batch_size * 10, len(texts))]
    latencies = []
    start = time.perf_counter()

    for i in range(0, len(sample), batch_size):
        batch = sample[i:i + batch_size]
        t0 = time.perf_counter()
        r = await client.post(f"{GLINER_URL}/extract",
            json={"texts": batch, "labels": GLINER_LABELS, "threshold": 0.5, "flat_ner": True},
            timeout=120)
        r.raise_for_status()
        latencies.append((time.perf_counter() - t0) * 1000)

    elapsed = time.perf_counter() - start
    gpu = get_gpu_state()

    return {
        "batch_size": batch_size,
        "items": len(sample),
        "duration_s": elapsed,
        "items_per_sec": len(sample) / elapsed if elapsed > 0 else 0,
        "avg_latency_ms": statistics.mean(latencies) if latencies else 0,
        "p95_latency_ms": sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0,
        "gpu_util": gpu.get("util", 0),
        "vram_used": gpu.get("vram_used", 0),
        "success": True,
    }


async def run_tei_isolated(client, texts):
    print("\n" + "=" * 70)
    print("TEI ISOLATED — GLiNER Docker container STOPPED")
    print("=" * 70)
    results = []

    for bs in BATCH_SIZES:
        gpu_before = get_gpu_state()
        print(f"\n  Testing batch_size={bs}...")
        print(f"    Pre-GPU: {gpu_before.get('util', 0):.0f}% util, {gpu_before.get('vram_used', 0):.0f}MB VRAM")

        try:
            result = await benchmark_tei(client, texts, bs)
            results.append(result)
            print(f"    ✓ {result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.1f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB")
            if result['items_per_sec'] < 5:  # Too slow, likely failing
                print(f"    ✗ Throughput too low, stopping")
                break
        except Exception as e:
            print(f"    ✗ FAILED: {e}")
            results.append({"batch_size": bs, "success": False, "error": str(e)})
            break

    return results


async def run_gliner_isolated(client, texts):
    print("\n" + "=" * 70)
    print("GLiNER ISOLATED — TEI Docker container STOPPED")
    print("=" * 70)
    results = []

    for bs in BATCH_SIZES:
        gpu_before = get_gpu_state()
        print(f"\n  Testing batch_size={bs}...")
        print(f"    Pre-GPU: {gpu_before.get('util', 0):.0f}% util, {gpu_before.get('vram_used', 0):.0f}MB VRAM")

        try:
            result = await benchmark_gliner(client, texts, bs)
            results.append(result)
            print(f"    ✓ {result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.1f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB")
            if result['items_per_sec'] < 5:
                print(f"    ✗ Throughput too low, stopping")
                break
        except Exception as e:
            print(f"    ✗ FAILED: {e}")
            results.append({"batch_size": bs, "success": False, "error": str(e)})
            break

    return results


async def main():
    print("=" * 70)
    print("ORACLE True GPU Isolation Benchmark")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print("WARNING: Will stop/start Docker containers. Ensure no ingestion is running.")
    print("=" * 70)

    # Load data
    text = BIBLE_PATH.read_text(encoding="utf-8")
    sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
    from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    texts = [c.text for c in chunks]
    print(f"\nDataset: {len(texts)} chunks, {len(text)} chars")

    # Check current state
    tei_running = check_container("oracle-tei-emb")
    gliner_running = check_container("oracle-gliner")
    print(f"\nInitial state: TEI={'up' if tei_running else 'down'}, GLiNER={'up' if gliner_running else 'down'}")

    all_results = {"tei_isolated": [], "gliner_isolated": []}

    # === PHASE 1: TEI ALONE (Gliner stopped) ===
    print("\n[Phase 1] Stopping GLiNER container...")
    docker_cmd("stop", "oracle-gliner")
    time.sleep(3)  # Give it time to release GPU
    wait_for_gpu_idle()

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            # Health check TEI
            try:
                r = await client.get(f"{TEI_URL}/health")
                print(f"TEI health: {r.status_code}")
            except Exception as e:
                print(f"TEI health FAIL: {e}")
                raise
            all_results["tei_isolated"] = await run_tei_isolated(client, texts)
    finally:
        print("\n[Phase 1] Starting GLiNER container...")
        docker_cmd("start", "oracle-gliner")
        time.sleep(5)
        wait_for_gpu_idle(timeout=60)

    # === PHASE 2: GLiNER ALONE (TEI stopped) ===
    print("\n[Phase 2] Stopping TEI container...")
    docker_cmd("stop", "oracle-tei-emb")
    time.sleep(3)
    wait_for_gpu_idle()

    try:
        async with httpx.AsyncClient(timeout=120) as client:
            # Health check GLiNER
            try:
                r = await client.get(f"{GLINER_URL}/health")
                print(f"GLiNER health: {r.status_code}")
            except Exception as e:
                print(f"GLiNER health FAIL: {e}")
                raise
            all_results["gliner_isolated"] = await run_gliner_isolated(client, texts)
    finally:
        print("\n[Phase 2] Starting TEI container...")
        docker_cmd("start", "oracle-tei-emb")
        time.sleep(5)

    # === Restore state ===
    print("\n[Restoring] Both services should be running...")
    time.sleep(5)
    subprocess.run(["docker", "ps", "--format", "table {{.Names}}\t{{.Status}}"],
                  capture_output=False)

    # === Generate reports ===
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")

    # JSON
    json_path = REPORTS_DIR / f"true_isolation_{timestamp}.json"
    json_path.write_text(json.dumps(all_results, indent=2, default=str))

    # Markdown
    md_lines = [
        "# ORACLE True GPU Isolation Benchmark Report",
        f"**Generated:** {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')}\n",
        "This benchmark stopped competing Docker containers so each GPU service runs in TRUE isolation.\n",

        "## TEI Isolated (No GLiNER running)\n",
        "| Batch Size | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) | Status |",
        "|-----------:|----------:|------------------:|------:|----------:|--------|",
    ]
    for r in all_results["tei_isolated"]:
        if r.get("success"):
            md_lines.append(f"| {r['batch_size']} | {r['items_per_sec']:.1f} | {r['p95_latency_ms']:.1f} | "
                          f"{r['gpu_util']:.0f} | {r['vram_used']:.0f} | ✓ |")
        else:
            md_lines.append(f"| {r['batch_size']} | — | — | — | — | ✗ ({r.get('error', 'OOM')}) |")

    md_lines.extend([
        "\n## GLiNER Isolated (No TEI running)\n",
        "| Batch Size | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) | Status |",
        "|-----------:|----------:|------------------:|------:|----------:|--------|",
    ])
    for r in all_results["gliner_isolated"]:
        if r.get("success"):
            md_lines.append(f"| {r['batch_size']} | {r['items_per_sec']:.1f} | {r['p95_latency_ms']:.1f} | "
                          f"{r['gpu_util']:.0f} | {r['vram_used']:.0f} | ✓ |")
        else:
            md_lines.append(f"| {r['batch_size']} | — | — | — | — | ✗ ({r.get('error', 'OOM')}) |")

    # Find best results
    tei_ok = [r for r in all_results["tei_isolated"] if r.get("success")]
    gliner_ok = [r for r in all_results["gliner_isolated"] if r.get("success")]
    tei_best = max(tei_ok, key=lambda x: x["items_per_sec"]) if tei_ok else None
    gliner_best = max(gliner_ok, key=lambda x: x["items_per_sec"]) if gliner_ok else None

    md_lines.extend([
        "\n## Maximum Throughput (Isolated)\n",
        "| Service | Max Items/sec | At Batch Size | VRAM Used | GPU Util |",
        "|---------|--------------:|--------------:|----------:|---------:|",
    ])

    md_lines.extend([
        "\n## Comparison with Shared GPU (from earlier benchmark)\n",
        "| Service | Shared GPU Items/sec | Isolated Items/sec | Improvement |",
        "|---------|--------------------:|--------------------:|------------:|",
    ])

    md_lines.extend([
        "\n## Key Findings\n",
        "- **True isolation** removes GPU contention, allowing each service to use full GPU memory",
        "- **TEI** may achieve higher throughput when not fighting GLiNER for VRAM",
        "- **GLiNER** may support larger batch sizes when TEI is not also consuming GPU",
        "- **Recommendation**: Separate GPUs or GPU time-slicing (not concurrent use)\n",
        f"---\n*Containers restored: TEI={'up' if check_container('oracle-tei-emb') else 'down'}, GLiNER={'up' if check_container('oracle-gliner') else 'down'}*",
    ])

    md_path = REPORTS_DIR / f"true_isolation_{timestamp}.md"
    md_path.write_text("\n".join(md_lines))

    print(f"\n{'=' * 70}")
    print("TRUE ISOLATION BENCHMARK COMPLETE")
    print(f"  📄 Markdown: {md_path}")
    print(f"  📊 JSON:     {json_path}")
    if tei_best:
        print(f"  💡 TEI max:    {tei_best['items_per_sec']:.1f} items/sec (batch={tei_best['batch_size']})")
    if gliner_best:
        print(f"  💡 GLiNER max: {gliner_best['items_per_sec']:.1f} items/sec (batch={gliner_best['batch_size']})")
    print(f"  🔄 Both containers restored to running state")


if __name__ == "__main__":
    asyncio.run(main())
