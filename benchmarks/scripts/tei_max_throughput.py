#!/usr/bin/env python3
"""
ORACLE TEI Maximum Throughput — Tuned Server
Pushes TEI to its absolute limit with upgraded limits.
Runs full Bible pipeline to measure realistic throughput.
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

REPORTS_DIR = Path("/home/nol/Documents/hermes-projects/oracle/reports/benchmark_suite")
TEI_URL = "http://127.0.0.1:7997"
BIBLE_PATH = Path("/home/nol/Documents/hermes-projects/oracle/bible_kjv.txt")

sys.path.insert(0, "/home/nol/Documents/hermes-projects/oracle")
from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker


def get_gpu_state():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            parts = [p.strip() for p in result.stdout.strip().split(", ")]
            return {"util": float(parts[0]), "vram_used": float(parts[1]), "vram_total": float(parts[2])}
    except:
        pass
    return {}


async def tei_embed(client, texts):
    r = await client.post(f"{TEI_URL}/embed", json={"inputs": texts}, timeout=120)
    r.raise_for_status()
    return r.json()


async def run_pipeline_tuned(texts, batch_size, concurrency):
    """Run full pipeline with a specific batch size and concurrency."""
    sem = asyncio.Semaphore(concurrency)

    async def process_batch(client, batch):
        async with sem:
            start = time.perf_counter()
            result = await tei_embed(client, batch)
            elapsed = time.perf_counter() - start
            return result, elapsed

    all_latencies = []
    all_results = []
    start_total = time.perf_counter()

    async with httpx.AsyncClient(timeout=120) as client:
        # Create tasks for all batches
        batches = [texts[i:i+batch_size] for i in range(0, len(texts), batch_size)]
        tasks = [process_batch(client, batch) for batch in batches]

        for task in asyncio.as_completed(tasks):
            try:
                results, elapsed = await task
                all_latencies.append(elapsed * 1000)
                all_results.extend(results)
            except Exception as e:
                print(f"  Batch failed: {e}")

    elapsed_total = time.perf_counter() - start_total
    gpu = get_gpu_state()

    return {
        "batch_size": batch_size,
        "concurrency": concurrency,
        "items": len(texts),
        "duration_s": elapsed_total,
        "items_per_sec": len(texts) / elapsed_total if elapsed_total > 0 else 0,
        "avg_latency_ms": statistics.mean(all_latencies) if all_latencies else 0,
        "p95_latency_ms": sorted(all_latencies)[int(len(all_latencies)*0.95)] if len(all_latencies) > 1 else (all_latencies[0] if all_latencies else 0),
        "gpu_util": gpu.get("util", 0),
        "vram_used": gpu.get("vram_used", 0),
    }


async def main():
    print("=" * 70)
    print("ORACLE TEI Maximum Throughput — Tuned Server")
    print("Pushing to hundreds of embeddings/sec...")
    print("=" * 70)

    # Load and chunk
    text = BIBLE_PATH.read_text(encoding="utf-8")
    print(f"\nDataset: {len(text):,} characters")

    chunker = SemanticChunker(strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
                              chunk_overlap=64, max_chunks=50000)
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    chunks_text = [c.text for c in chunks]
    print(f"Chunks: {len(chunks_text):,}")

    # Pre-warm GPU
    print("\n[Warming up GPU...]")
    async with httpx.AsyncClient(timeout=60) as client:
        for _ in range(5):
            r = await client.post(f"{TEI_URL}/embed",
                json={"inputs": ["warmup", "test", "hello"]}, timeout=30)
            r.raise_for_status()
    print("GPU warmed up.")

    results = []

    # Test configurations that might get us to 100+/sec
    configs = [
        # (batch_size, concurrency)
        (16, 8),   # baseline
        (16, 16),  # higher concurrency
        (16, 32),  # max old limits
        (32, 8),   # larger batches
        (32, 16),  # larger + concurrent
        (32, 32),  # push it
        (64, 8),   # big batches
        (64, 16),  # big + concurrent
        (64, 32),  # push it harder
        (128, 8),  # huge batches
        (128, 16), # huge + concurrent
        (128, 32), # maximum pressure
        (256, 16), # max batch size
        (256, 32), # max everything
    ]

    for bs, conc in configs:
        gpu_before = get_gpu_state()
        print(f"\n  batch={bs:3d}, concurrency={conc:3d}: ", end="", flush=True)

        result = await run_pipeline_tuned(chunks_text, bs, conc)
        results.append(result)

        if result["items_per_sec"] > 0:
            print(f"{result['items_per_sec']:.1f} items/sec, "
                  f"p95={result['p95_latency_ms']:.0f}ms, "
                  f"VRAM={result['vram_used']:.0f}MB, "
                  f"GPU={result['gpu_util']:.0f}%")
        else:
            print(f"FAIL")

    # Best configuration
    best = max(results, key=lambda x: x["items_per_sec"])
    print(f"\n{'=' * 70}")
    print(f"  🏆 BEST: batch={best['batch_size']}, conc={best['concurrency']}")
    print(f"  🏆 Throughput: {best['items_per_sec']:.1f} items/sec")
    print(f"  🏆 P95 latency: {best['p95_latency_ms']:.1f}ms")
    print(f"  🏆 VRAM: {best['vram_used']:.0f}MB")

    # Save
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    json_path = REPORTS_DIR / f"tei_tuned_{timestamp}.json"
    json_path.write_text(json.dumps({
        "tei_info": {
            "model": "jinaai/jina-embeddings-v5-text-small-retrieval",
            "max_concurrent_requests": 256,
            "max_batch_tokens": 32768,
            "max_client_batch_size": 256,
            "max_batch_requests": 128,
        },
        "results": results,
        "best": best,
    }, indent=2, default=str))

    print(f"  📊 JSON: {json_path}")
    print(f"{'=' * 70}")

    # Markdown report
    md_lines = [
        f"# ORACLE TEI Maximum Throughput — Tuned Server ({timestamp})",
        "\nTEI restarted with upgraded limits:\n",
        "- `max_concurrent_requests`: 256 (was 32)",
        "- `max_batch_tokens`: 32,768 (was 16,384)",
        "- `max_client_batch_size`: 256 (was 128)",
        "- `max_batch_requests`: 128",
        "\n## Results\n",
        "| Batch | Conc. | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) |",
        "|------:|------:|----------:|------------------:|------:|----------:|",
    ]
    for r in results:
        md_lines.append(f"| {r['batch_size']} | {r['concurrency']} | {r['items_per_sec']:.1f} | {r['p95_latency_ms']:.0f} | {r['gpu_util']:.0f} | {r['vram_used']:.0f} |")

    md_lines.extend([
        f"\n**Best: batch={best['batch_size']}, conc={best['concurrency']} → {best['items_per_sec']:.1f} items/sec**\n",
        f"\n---\n*TEI tuned with max_concurrent_requests=256, max_batch_tokens=32768*\n",
    ])
    md_path = REPORTS_DIR / f"tei_tuned_{timestamp}.md"
    md_path.write_text("\n".join(md_lines))
    print(f"  📄 Markdown: {md_path}")

    # Restore GLiNER
    print("\n[Starting GLiNER container...]")
    subprocess.run(["docker", "start", "oracle-gliner"], capture_output=True)
    print("GLiNER restored.")


if __name__ == "__main__":
    asyncio.run(main())
