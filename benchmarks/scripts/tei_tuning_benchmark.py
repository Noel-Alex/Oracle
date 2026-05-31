#!/usr/bin/env python3
"""
ORACLE TEI Maximum Throughput Tuning
Stops GLiNER, then systematically explores batch sizes, concurrency,
and input shapes to find the absolute maximum throughput.
"""
import asyncio
import json
import statistics
import subprocess
import time
from pathlib import Path
from datetime import datetime, timezone
import httpx

TEI_URL = "http://127.0.0.1:7997"
REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")


def get_gpu_state():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            parts = [p.strip() for p in result.stdout.strip().split(", ")]
            return {"util": float(parts[0]), "vram_used": float(parts[1]),
                    "vram_total": float(parts[2])}
    except:
        pass
    return {}


def docker_cmd(cmd, name):
    subprocess.run(["docker", cmd, name], capture_output=True, text=True, timeout=30)


def wait_for_gpu_idle(timeout=120):
    print("[Waiting for GPU idle...")
    for i in range(timeout):
        gpu = get_gpu_state()
        if gpu.get("util", 100) < 5:
            print(f"  GPU idle after {i}s]")
            return
        if i % 10 == 0:
            print(f"  GPU util: {gpu.get('util', 0):.0f}%")
        time.sleep(1)


def get_tei_info():
    try:
        import urllib.request
        req = urllib.request.Request(f"{TEI_URL}/info")
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode())
    except Exception as e:
        return {"error": str(e)}


async def benchmark_tei(client, texts, batch_size, concurrency):
    """Benchmark TEI with a specific batch size and concurrency level."""
    # Pre-warm to get GPU ready
    try:
        await client.post(f"{TEI_URL}/embed",
            json={"inputs": ["warmup"]}, timeout=10)
    except:
        pass

    latencies = []
    start = time.perf_counter()
    success_count = 0
    fail_count = 0

    # Send requests with controlled concurrency using semaphore
    sem = asyncio.Semaphore(concurrency)

    async def send_one(text):
        async with sem:
            t0 = time.perf_counter()
            try:
                r = await client.post(f"{TEI_URL}/embed",
                    json={"inputs": [text]}, timeout=30)
                if r.status_code == 200:
                    lat = (time.perf_counter() - t0) * 1000
                    return lat, True
                return 0, False
            except Exception:
                return 0, False

    # Send all requests
    tasks = [send_one(text) for text in texts[:concurrency * 5]]  # 5x concurrency depth
    results = await asyncio.gather(*tasks)

    elapsed = time.perf_counter() - start
    latencies = [lat for lat, ok in results if ok]
    success_count = len([1 for _, ok in results if ok])
    fail_count = len([1 for _, ok in results if not ok])

    gpu = get_gpu_state()
    items_per_sec = success_count / elapsed if elapsed > 0 else 0

    return {
        "batch_size": batch_size,
        "concurrency": concurrency,
        "items": len(tasks),
        "success": success_count,
        "fail": fail_count,
        "duration_s": elapsed,
        "items_per_sec": items_per_sec,
        "avg_latency_ms": statistics.mean(latencies) if latencies else 0,
        "p95_latency_ms": sorted(latencies)[int(len(latencies)*0.95)] if len(latencies) > 1 else (latencies[0] if latencies else 0),
        "gpu_util": gpu.get("util", 0),
        "vram_used": gpu.get("vram_used", 0),
    }


async def benchmark_batch_tease(client, texts):
    """Gradually increase batch size to find the exact failure point."""
    print("\n" + "=" * 70)
    print("TEI BATCH-SIZE TEASE (Finding exact failure threshold)")
    print("=" * 70)
    results = []

    for bs in range(1, 65, 1):
        gpu_before = get_gpu_state()
        sample = texts[:min(bs * 5, len(texts))]
        if not sample:
            break

        start = time.perf_counter()
        latencies = []
        failed = False

        try:
            for i in range(0, len(sample), bs):
                batch = sample[i:i+bs]
                t0 = time.perf_counter()
                r = await client.post(f"{TEI_URL}/embed",
                    json={"inputs": batch}, timeout=60)
                if r.status_code != 200:
                    failed = True
                    break
                latencies.append((time.perf_counter() - t0) * 1000)

            elapsed = time.perf_counter() - start
            gpu_after = get_gpu_state()

            if failed:
                print(f"  batch={bs:2d}: FAILED (non-200)")
                results.append({"batch_size": bs, "success": False, "error": "non-200"})
                break

            result = {
                "batch_size": bs,
                "items": len(sample),
                "duration_s": elapsed,
                "items_per_sec": len(sample) / elapsed if elapsed > 0 else 0,
                "avg_latency_ms": statistics.mean(latencies) if latencies else 0,
                "p95_latency_ms": sorted(latencies)[int(len(latencies)*0.95)] if latencies else 0,
                "gpu_util": gpu_after.get("util", 0),
                "vram_used": gpu_after.get("vram_used", 0),
                "success": True,
            }
            results.append(result)
            print(f"  batch={bs:2d}: {result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.1f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB")

        except Exception as e:
            print(f"  batch={bs:2d}: FAILED — {e}")
            results.append({"batch_size": bs, "success": False, "error": str(e)})
            break

    best = max([r for r in results if r.get("success")],
               key=lambda x: x["items_per_sec"], default=None)
    if best:
        print(f"\n  ✅ Best: batch={best['batch_size']}, {best['items_per_sec']:.1f} items/sec")
    return results


async def benchmark_concurrency_sweep(client, texts):
    """Vary concurrency to find optimal in-flight requests."""
    print("\n" + "=" * 70)
    print("TEI CONCURRENCY SWEEP (Finding optimal in-flight requests)")
    print("=" * 70)
    results = []

    for conc in [1, 2, 4, 8, 16, 24, 32, 40, 48, 56, 64]:
        print(f"  concurrency={conc}...", end="", flush=True)
        result = await benchmark_tei(client, texts, batch_size=1, concurrency=conc)
        results.append(result)
        print(f" {result['items_per_sec']:.1f} items/sec, {result['vram_used']:.0f}MB, {result['fail']} failures")

    best = max([r for r in results if r["success"] > 0 and r["fail"] == 0],
               key=lambda x: x["items_per_sec"], default=None)
    if best:
        print(f"\n  ✅ Best concurrency: {best['concurrency']}, {best['items_per_sec']:.1f} items/sec")
    return results


async def main():
    print("=" * 70)
    print("ORACLE TEI Maximum Throughput Tuning")
    print("Goal: Push TEI to its absolute limit in true GPU isolation")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print("=" * 70)

    # Check TEI info first
    tei_info = get_tei_info()
    print(f"\nTEI Config: {json.dumps(tei_info, indent=2)}")

    # Load data
    text = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt").read_text(encoding="utf-8")
    sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
    from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    texts = [c.text for c in chunks]

    # Stop GLiNER for true isolation
    print("\nStopping GLiNER container...")
    docker_cmd("stop", "oracle-gliner")
    wait_for_gpu_idle()

    try:
        async with httpx.AsyncClient(timeout=60) as client:
            # Health check
            try:
                r = await client.get(f"{TEI_URL}/health")
                print(f"TEI health: {r.status_code}")
            except Exception as e:
                print(f"TEI health FAIL: {e}")
                return

            # Phase 1: Batch-size tease
            batch_results = await benchmark_batch_tease(client, texts)

            # Phase 2: Concurrency sweep (using best batch from phase 1)
            best_batch = max([r for r in batch_results if r.get("success")],
                             key=lambda x: x["items_per_sec"], default=None)
            print(f"\nBest batch size from tease: {best_batch['batch_size'] if best_batch else 'N/A'}")

            # Now try concurrency with the best batch size
            conc_results = await benchmark_concurrency_sweep(client, texts)

            # Phase 3: Try the winning combo at large scale
            if best_batch:
                print("\n" + "=" * 70)
                print(f"FINAL PUSH: batch={best_batch['batch_size']}, testing large corpus")
                print("=" * 70)
                large_sample = texts[:1000]
                start = time.perf_counter()
                for i in range(0, min(1000, len(large_sample)), best_batch["batch_size"]):
                    batch = large_sample[i:i+best_batch["batch_size"]]
                    r = await client.post(f"{TEI_URL}/embed",
                        json={"inputs": batch}, timeout=60)
                    r.raise_for_status()
                elapsed = time.perf_counter() - start
                print(f"  1000 chunks in {elapsed:.2f}s = {1000/elapsed:.1f} items/sec")

        # Generate report
        all_results = {
            "tei_info": tei_info,
            "batch_tease": batch_results,
            "concurrency_sweep": conc_results,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        json_path = REPORTS_DIR / f"tei_tuning_{timestamp}.json"
        json_path.write_text(json.dumps(all_results, indent=2, default=str))

        print(f"\n{'=' * 70}")
        print("TEI TUNING COMPLETE")
        print(f"  📊 JSON: {json_path}")
        if best_batch:
            print(f"  💡 Best batch size: {best_batch['batch_size']}")
            print(f"  💡 Best throughput: {best_batch['items_per_sec']:.1f} items/sec")

    finally:
        print("\nStarting GLiNER container...")
        docker_cmd("start", "oracle-gliner")
        time.sleep(5)
        print("GLiNER container restored.")


if __name__ == "__main__":
    import sys
    asyncio.run(main())
