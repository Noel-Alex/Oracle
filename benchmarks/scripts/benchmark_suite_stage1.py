#!/usr/bin/env python3
"""ORACLE Full Benchmark Suite — find true bottlenecks and maximize throughput."""

from __future__ import annotations

import asyncio
import csv
import json
import os
import subprocess
import sys
import time
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator, List, Optional, Tuple

import httpx

# ── Constants ──
PROJECT_ROOT = Path("/home/nol/Documents/hermes-projects/oracle")
REPORTS_DIR = PROJECT_ROOT / "reports" / "benchmark_suite"
BIBLE_PATH = PROJECT_ROOT / "bible_kjv.txt"
TEST_CORPUS = PROJECT_ROOT / "test_corpus"

GLINER_URL = "http://127.0.0.1:8001"
TEI_URL = "http://127.0.0.1:7997"
QDRANT_URL = "http://127.0.0.1:16333"

BATCH_SIZES = [1, 4, 8, 16, 24, 32, 48, 64]

GLINER_LABELS = [
    "person", "organization", "location", "event", "date", "time",
    "money", "percent", "product", "work_of_art", "law", "language",
    "facility", "norp", "gpe"
]

# Results accumulator ──
all_results: dict = {
    "system_info": {},
    "dataset_stats": {},
    "batch_sweep": {},
    "standalone_gliner": {},
    "standalone_tei": {},
    "qdrant_writes": {},
    "chunking_strategies": {},
    "gliner_optimization": {},
    "timestamp": datetime.now(timezone.utc).isoformat(),
}

saved_report = False  # Set to True when saving


# ── Helper functions ──

def get_gpu_state() -> dict:
    """Query nvidia-smi for GPU utilization and VRAM."""
    try:
        cmd = [
            "nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total",
            "--format=csv,noheader,nounits"
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
        parts = r.stdout.strip().replace(" %", "", 1).split(", ")
        return {
            "utilization_percent": float(parts[0].strip()),
            "vram_used_mb": float(parts[1].strip()),
            "vram_total_mb": float(parts[2].strip()),
        }
    except Exception as e:
        return {"utilization_percent": 0.0, "vram_used_mb": 0.0, "vram_total_mb": 0.0, "error": str(e)}


def log_section(title: str) -> None:
    print(f"\n{''='' * 60}")
    print(f"  {title}")
    print(f"{'='*60}\n")


def save_progress() -> None:
    """Save intermediate results to JSON."""
    out = REPORTS_DIR / "benchmark_progress.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(all_results, indent=2, default=str))
    print(f"  [saved] → {out}")


# ── System info ──

def collect_system_info() -> dict:
    """Collect system and version information."""
    import psutil

    cpu_model = ""
    try:
        for line in open("/proc/cpuinfo"):
            if "model name" in line:
                cpu_model = line.split(":")[1].strip()
                break
    except:
        pass

    ram = psutil.virtual_memory()

    gpu = {}
    for key in ["gpu_name", "driver_version", "memory.total", "memory.used"]:
        try:
            cmd = ["nvidia-smi", "--query-gpu=" + key.replace("_", ","), "--format=csv,noheader,nounits"]
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            if r.returncode == 0:
                gpu[key] = r.stdout.strip()
        except:
            pass

    # Check TEI identity
    tei_info = {}
    try:
        r = subprocess.run(
            ["curl", "-s", "-m", "3", f"{TEI_URL}/info"],
            capture_output=True, text=True, timeout=5
        )
        tei_info["info_response"] = r.stdout.strip()[:200] if r.stdout else ""
    except:
        pass

    info = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "cpu": {"model": cpu_model, "cores": os.cpu_count(), "threads": os.cpu_count()},
        "ram_gb": ram.total / (1024**3),
        "gpu": gpu,
        "os": {"kernel": os.uname().release, "platform": os.uname().sysname},
        "tei": tei_info,
    }
    all_results["system_info"] = info
    return info


# ── Chunking ──

dataset_chunks: list = []


async def create_chunks(prog) -> list:
    """Load Bible text and create chunks using the project's chunker."""
    from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker
    import time as tm
    
    text = BIBLE_PATH.read_text(encoding="utf-8")
    prog(1)
    
    chunker = SemanticChunker(
        strategy=ChunkingStrategy.SEMANTIC,
        chunk_size=512,
        chunk_overlap=64,
        max_chunks=50000,
    )
    start = tm.perf_counter()
    chunks = await chunker.chunk(text=text, document_id="bible_kjv")
    elapsed = tm.perf_counter() - start
    
    prog(2)
    print(f"  Text: {len(text):,} chars → {len(chunks)} chunks")
    print(f"  Chunking time: {elapsed:.3f}s ({len(chunks)/elapsed:.0f} chunks/sec)")
    
    return chunks


# ── Stage benchmarks ──

async def benchmark_gliner_batches(client: httpx.AsyncClient, texts: list[str], batch_size: int) -> dict:
    """Benchmark GLiNER at a given batch size."""
    latencies = []
    batch_count = 0
    gpu_before = get_gpu_state()
    
    for batch in [texts[i:i+batch_size] for i in range(0, len(texts), batch_size)]:
        payload = {
            "texts": batch,
            "labels": GLINER_LABELS,
            "threshold": 0.5,
            "flat_ner": True,
        }
        r = await client.post(f"{GLINER_URL}/extract", json=payload, timeout=60)
        r.raise_for_status()
        batch_count += 1
    
    gpu_after = get_gpu_state()
    
    return {
        "batch_size": batch_size,
        "num_batches": batch_count,
        "gpu_vram_before": gpu_before["vram_used_mb"],
        "gpu_vram_after": gpu_after["vram_used_mb"],
        "gpu_util_before": gpu_before["utilization_percent"],
        "gpu_util_after": gpu_after["utilization_percent"],
    }


async def benchmark_tei_batches(client: httpx.AsyncClient, texts: list[str], batch_size: int) -> dict:
    """Benchmark TEI at a given batch size."""
    gpu_before = get_gpu_state()
    
    total_time = 0.0
    batch_count = 0
    
    for batch in [texts[i:i+batch_size] for i in range(0, len(texts), batch_size)]:
        payload = {"inputs": batch}
        t0 = time.perf_counter()
        r = await client.post(f"{TEI_URL}/embed", json=payload, timeout=60)
        total_time += time.perf_counter() - t0
        r.raise_for_status()
        batch_count += 1
    
    gpu_after = get_gpu_state()
    
    return {
        "batch_size": batch_size,
        "num_batches": batch_count,
        "total_time_s": total_time,
        "gpu_vram_before": gpu_before["vram_used_mb"],
        "gpu_vram_after": gpu_after["vram_used_mb"],
        "gpu_util_before": gpu_before["utilization_percent"],
        "gpu_util_after": gpu_after["utilization_percent"],
        "throughput_cps": (len(texts) / total_time) if total_time > 0 else 0,
    }


# ── Batch sweep ──

async def run_batch_sweep(texts: list[str]) -> None:
    """Run GLiNER and TEI at every batch size in the sweep list."""
    log_section("Batch-size sweep (GLiNER + TEI)")
    
    results = {}
    async with httpx.AsyncClient() as client:
        for bs in BATCH_SIZES:
            print(f"  → batch_size={bs} ", end="", flush=True)
            
            # GLiNER
            r_gliner = await benchmark_gliner_batches(client, texts[:10], bs)
            print(f"[gliner]", end="", flush=True)
            
            # TEI
            r_tei = await benchmark_tei_batches(client, texts[:10], bs)
            print(f"[tei]", end="", flush=True)
            
            results[bs] = {"gliner": r_gliner, "tei": r_tei}
            print(f" done")
            save_progress()
    
    all_results["batch_sweep"] = results


# ── Example usage flow ──

async def main() -> None:
    print("="*60)
    print("ORACLE Full Benchmark Suite")
    print(f"Started: {datetime.now(timezone.utc).isoformat()}")
    print("="*60)
    
    # 1. System info
    log_section("System Information")
    sys_info = collect_system_info()
    print(f"  CPU: {sys_info['cpu']['model']} ({sys_info['cpu']['cores']} cores)")
    print(f"  RAM: {sys_info['ram_gb']:.1f} GB")
    if sys_info['gpu']:
        print(f"  GPU: {sys_info['gpu']}")
    save_progress()
    
    # 2. Load chunks
    log_section("Dataset Loading")
    import asyncio
    loop = asyncio.get_event_loop()
    chunks = await create_chunks(lambda x: None)
    chunk_texts = [c.text for c in chunks]
    print(f"  Loaded {len(chunk_texts)} chunks")
    
    # 3. Batch sweep
    await run_batch_sweep(chunk_texts)
    
    # 4. Save final
    log_section("Finalizing")
    save_progress()
    print("Suite complete.")
    print(f"Results: {REPORTS_DIR / 'benchmark_progress.json'}")


if __name__ == "__main__":
    asyncio.run(main())
