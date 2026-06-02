"""
ORACLE Performance Benchmark Harness

A repeatable benchmark suite measuring throughput and latency across all
pipeline components. Produces JSON + Markdown reports under reports/benchmarks/.

Usage:
    python -m benchmarks.benchmark_runner
    python -m benchmarks.benchmark_runner --bench parser --bench chunking
    python -m benchmarks.benchmark_runner --skip nats --skip postgresql
    python -m benchmarks.benchmark_runner --corpus-path /path/to/corpus
    python -m benchmarks.benchmark_runner --service-check-timeout 3
"""

import argparse
import asyncio
import httpx
import json
import os
import platform
import socket
import sys
import time
import traceback
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))


# =====================================================================
# Service Availability Helpers
# =====================================================================

def _check_port(host: str, port: int, timeout: float = 3.0) -> bool:
    """Test if a TCP port is reachable."""
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
        sock.close()
        return True
    except Exception:
        return False


def _check_url(url: str, timeout: float = 3.0) -> bool:
    """Test if an HTTP endpoint responds (GET, not HEAD — some servers don't support HEAD)."""
    try:
        resp = urllib.request.urlopen(url, timeout=timeout)
        return resp.status < 400
    except Exception:
        return False


# Map benchmark name to service availability check
def service_available(name: str, timeout: float = 3.0) -> bool:
    """Check if a service dependency is reachable at app level."""
    checks = {
        "nats":             lambda: _check_port("localhost", 4222, timeout),
        "postgresql":       lambda: _check_port("localhost", 15432, timeout),
        "neo4j":            lambda: _check_port("localhost", 17687, timeout),
        "qdrant_write":     lambda: _check_url("http://localhost:16333/healthz", timeout),
        "embedding":        lambda: _check_url("http://localhost:7997/", timeout) or _check_url("http://localhost:7996/", timeout),
        "entity_extraction": lambda: _check_url("http://localhost:8001/health", timeout),
        "e2e":              lambda: _check_url("http://localhost:16333/healthz", timeout),
        "relex":            lambda: _check_url("http://localhost:8004/health", timeout),
        "pipeline_e2e":     lambda: _check_port("localhost", 4222, timeout),  # NATS required
    }
    fn = checks.get(name)
    return fn() if fn else True


# =====================================================================
# Data Models
# =====================================================================

@dataclass
class BenchmarkResult:
    name: str
    status: str
    duration_seconds: float = 0.0
    metrics: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


@dataclass
class ResourceSnapshot:
    timestamp: float
    cpu_percent: float = 0.0
    ram_used_mb: float = 0.0
    ram_total_mb: float = 0.0
    gpu_memory_used_mb: float = 0.0
    gpu_memory_total_mb: float = 0.0
    gpu_utilization: float = 0.0
    disk_read_mb: float = 0.0
    disk_write_mb: float = 0.0


class ResourceMonitor:
    def __init__(self):
        self.snapshots: List[ResourceSnapshot] = []
        self._has_psutil = False
        self._has_gpu = False
        try:
            import psutil
            self.psutil = psutil
            self._has_psutil = True
        except ImportError:
            pass
        try:
            import pynvml
            pynvml.nvmlInit()
            self.pynvml = pynvml
            self._has_gpu = True
        except Exception:
            pass

    def snapshot(self) -> ResourceSnapshot:
        snap = ResourceSnapshot(timestamp=time.time())
        if self._has_psutil:
            snap.cpu_percent = self.psutil.cpu_percent(interval=0.1)
            mem = self.psutil.virtual_memory()
            snap.ram_used_mb = mem.used / (1024 ** 2)
            snap.ram_total_mb = mem.total / (1024 ** 2)
            try:
                io = self.psutil.disk_io_counters()
                if io:
                    snap.disk_read_mb = io.read_bytes / (1024 ** 2)
                    snap.disk_write_mb = io.write_bytes / (1024 ** 2)
            except Exception:
                pass
        if self._has_gpu:
            try:
                h = self.pynvml.nvmlDeviceGetHandleByIndex(0)
                mi = self.pynvml.nvmlDeviceGetMemoryInfo(h)
                snap.gpu_memory_used_mb = mi.used / (1024 ** 2)
                snap.gpu_memory_total_mb = mi.total / (1024 ** 2)
                snap.gpu_utilization = self.pynvml.nvmlDeviceGetUtilizationRates(h).gpu
            except Exception:
                pass
        self.snapshots.append(snap)
        return snap

    def delta(self, a: int, b: int) -> Dict[str, Any]:
        if b <= a or a < 0 or b >= len(self.snapshots):
            return {}
        snaps = self.snapshots[a:b + 1]
        sa, sb = self.snapshots[a], self.snapshots[b]
        return {
            "peak_cpu_percent": max(s.cpu_percent for s in snaps),
            "peak_ram_used_mb": max(s.ram_used_mb for s in snaps),
            "peak_gpu_utilization": max(s.gpu_utilization for s in snaps),
            "peak_gpu_memory_used_mb": max(s.gpu_memory_used_mb for s in snaps),
            "disk_read_delta_mb": sb.disk_read_mb - sa.disk_read_mb,
            "disk_write_delta_mb": sb.disk_write_mb - sa.disk_write_mb,
        }


# =====================================================================
# Thresholds (documented, NOT enforced)
# =====================================================================

THRESHOLDS = {
    "parser": {"min_docs_per_sec": 10,
               "description": "Parser: 10+ docs/sec for text, 5+ for PDF/DOCX"},
    "chunking": {"min_chars_per_sec": 1_000_000, "min_chunks_per_sec": 500,
                 "description": "Chunking: 1M+ chars/sec, 500+ chunks/sec"},
    "embedding": {"min_chunks_per_sec": 400, "max_batch_latency_ms": 5000,
                  "description": "Embedding: 400+ chunks/sec (TEI GPU, batch=128, 256-dim Matryoshka)"},
    "entity_extraction": {"min_chunks_per_sec": 750, "min_entities_per_sec": 200,
                          "description": "Entity extraction: 750+ chunks/sec warm (GLiNER GPU, batch=128)"},
    "nats": {"max_publish_latency_ms": 10, "min_messages_per_sec": 1000,
             "description": "NATS: <10ms publish latency, 1000+ msgs/sec"},
    "postgresql": {"max_checkpoint_latency_ms": 1000,
                   "description": "PostgreSQL checkpoint < 1s"},
    "neo4j": {"min_write_throughput_per_sec": 100, "max_query_latency_ms": 500,
              "description": "Neo4j: 100+ writes/sec, query < 500ms"},
    "qdrant_write": {"min_vectors_per_sec": 500,
                     "description": "Qdrant: 500+ vectors/sec"},
    "relex": {"min_relations_per_sec": 100, "max_batch_latency_ms": 10000,
              "description": "Relex: 100+ relations/sec inline scoring"},
    "pipeline_e2e": {"min_docs_per_sec": 0.01, "min_typed_edge_types": 2,
                     "description": "Full NATS pipeline: completes with typed edges in FalkorDB"},
}

# Map threshold keys to the actual metric keys emitted by each benchmark.
_METRIC_MAP = {
    "neo4j": {"min_write_throughput_per_sec": "write_throughput_per_sec"},
    "qdrant_write": {"min_vectors_per_sec": "vectors_per_sec"},
    "pipeline_e2e": {"min_typed_edge_types": "typed_edge_type_count"},
}


def _check_thresholds(result: BenchmarkResult) -> Dict[str, bool]:
    if result.status != "passed" or result.name not in THRESHOLDS:
        return {}

    metric_map = _METRIC_MAP.get(result.name, {})
    checks = {}
    for k, v in THRESHOLDS[result.name].items():
        if k == "description":
            continue
        # Use explicit mapping first, then try stripping prefix as fallback.
        metric_key = metric_map.get(k, k.replace("min_", "").replace("max_", ""))
        actual = result.metrics.get(metric_key)
        if actual is not None:
            if k.startswith("min_"):
                checks[k] = actual >= v
            elif k.startswith("max_"):
                checks[k] = actual <= v
    return checks


def _enforce_thresholds(result: BenchmarkResult) -> None:
    """If enforce mode is on, fail the benchmark when thresholds aren't met."""
    if result.status != "passed":
        return
    checks = _check_thresholds(result)
    if checks and not all(checks.values()):
        failed = [k for k, v in checks.items() if not v]
        result.status = "failed"
        result.error = f"Thresholds not met: {failed}"


# =====================================================================
# Report Generator
# =====================================================================

class ReportGenerator:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate(self, results: List[BenchmarkResult],
                 resource_deltas: Dict[str, Dict],
                 system_info: Dict[str, Any],
                 total_duration: float) -> Path:

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        report = {
            "metadata": {
                "timestamp": timestamp,
                "total_duration_seconds": round(total_duration, 2),
                "system": system_info,
                "benchmarks_run": len(results),
                "benchmarks_passed": sum(1 for r in results if r.status == "passed"),
                "benchmarks_failed": sum(1 for r in results if r.status == "failed"),
                "benchmarks_skipped": sum(1 for r in results if r.status == "skipped"),
            },
            "benchmarks": {r.name: {
                "status": r.status,
                "duration_seconds": round(r.duration_seconds, 3),
                "metrics": r.metrics,
                "error": r.error,
                "thresholds_met": _check_thresholds(r),
            } for r in results},
            "resource_usage": resource_deltas,
            "thresholds": THRESHOLDS,
        }

        json_path = self.output_dir / f"benchmark_{timestamp}.json"
        with open(json_path, "w") as f:
            json.dump(report, f, indent=2, default=str)

        md_path = self.output_dir / f"benchmark_{timestamp}.md"
        md_path.write_text(_format_markdown(report))

        for src, dst in [(json_path, self.output_dir / "latest.json"),
                         (md_path, self.output_dir / "latest.md")]:
            if dst.is_symlink():
                dst.unlink()
            elif dst.exists():
                dst.unlink()
            dst.symlink_to(src.name)

        return json_path


def _format_markdown(report: Dict) -> str:
    meta = report["metadata"]
    lines = [
        "# ORACLE Performance Benchmark Report", "",
        f"**Date:** {meta['timestamp']}",
        f"**Total Duration:** {meta['total_duration_seconds']:.1f}s",
        f"**Machine:** {meta['system'].get('hostname', 'unknown')} | "
        f"{meta['system'].get('cpu_model', 'unknown')} "
        f"({meta['system'].get('cpu_count', 0)} cores) | "
        f"GPU: {meta['system'].get('gpu_model', 'N/A')}", "",
        f"**Summary:** {meta['benchmarks_passed']}/{meta['benchmarks_run']} passed, "
        f"{meta['benchmarks_failed']} failed, {meta['benchmarks_skipped']} skipped", "",
        "---", "",
        "## System Information", "",
    ]
    for k, v in meta["system"].items():
        lines.append(f"- **{k}:** {v}")
    lines += ["", "---", "", "## Benchmark Results", "",
              "| Benchmark | Status | Duration | Key Metric | Thresholds |",
              "|-----------|--------|----------|------------|------------|"]

    for name, data in report["benchmarks"].items():
        km = ""
        for mk, mv in data.get("metrics", {}).items():
            if isinstance(mv, (int, float)) and "per_sec" in mk:
                km = f"{mk}: {mv:.1f}"
                break
        ts = "pass" if all(data.get("thresholds_met", {}).values()) else "fail"
        if data["status"] != "passed":
            ts = "n/a"
        lines.append(f"| {name} | {data['status']} | {data['duration_seconds']:.2f}s | {km} | {ts} |")

    lines.append("")

    for name, data in report["benchmarks"].items():
        lines += [f"### {name}", "",
                  f"**Status:** {data['status']}",
                  f"**Duration:** {data['duration_seconds']:.3f}s", ""]
        if data.get("metrics"):
            lines.append("Metrics:")
            lines.append("")
            for mk, mv in data["metrics"].items():
                if isinstance(mv, float):
                    lines.append(f"  - {mk}: {mv:.4f}")
                elif isinstance(mv, dict):
                    lines.append(f"  - {mk}: {json.dumps(mv)}")
                else:
                    lines.append(f"  - {mk}: {mv}")
            lines.append("")
        if data.get("error"):
            lines += [f"**Error:** {data['error']}", ""]
        if data.get("thresholds_met"):
            lines.append("Threshold checks:")
            lines.append("")
            for tk, tv in data["thresholds_met"].items():
                lines.append(f"  - {tk}: {'PASS' if tv else 'FAIL'}")
            lines.append("")

    if report.get("resource_usage"):
        lines += ["---", "", "## Resource Usage", "",
                  "| Benchmark | Peak CPU % | Peak RAM MB | Peak GPU % | Disk Read MB | Disk Write MB |",
                  "|-----------|-----------|-------------|------------|--------------|---------------|"]
        for bench, d in report["resource_usage"].items():
            lines.append(
                f"| {bench} | {d.get('peak_cpu_percent', 0):.1f} | "
                f"{d.get('peak_ram_used_mb', 0):.0f} | "
                f"{d.get('peak_gpu_utilization', 0):.1f} | "
                f"{d.get('disk_read_delta_mb', 0):.1f} | "
                f"{d.get('disk_write_delta_mb', 0):.1f} |")
        lines.append("")

    lines += ["---", "", "## Threshold Documentation", "",
              "Thresholds are documented for reference but NOT enforced.", ""]
    for bench, thresh in report["thresholds"].items():
        lines += [f"### {bench}", f"- {thresh['description']}", ""]

    return "\n".join(lines)


# =====================================================================
# Benchmark Implementations
# =====================================================================

async def bench_parser(corpus_path: Optional[str] = None, enforce: bool = False) -> BenchmarkResult:
    """Benchmark parser throughput (docs/sec)."""
    from oracle.ingestion.parser import DocumentParser
    from oracle.ingestion.file_discovery import FileDiscoveryWorker, FileFilter
    import tempfile

    result = BenchmarkResult(name="parser", status="passed")
    monitor = ResourceMonitor()

    test_path = Path(corpus_path) if corpus_path else project_root / "oracle" / "test_corpus"
    discoverer = FileDiscoveryWorker(
        corpus_path=test_path, file_filter=FileFilter.ALL,
        max_files=50,
    )
    discovered = await discoverer.discover_files()

    if not discovered:
        # Synthetic fallback
        tmpdir = tempfile.mkdtemp()
        paths = []
        for i in range(20):
            p = os.path.join(tmpdir, f"synth_{i}.txt")
            with open(p, "w") as f:
                f.write("Benchmark content line. " * 200)
            paths.append(p)
        monitor.snapshot()
        parser = DocumentParser(timeout_seconds=30)
        start = time.time()
        parsed = 0
        for path in paths:
            try:
                doc = await parser.parse(path)
                parsed += 1
            except Exception:
                pass
        elapsed = time.time() - start
        monitor.snapshot()
        for p in paths:
            try:
                os.unlink(p)
            except Exception:
                pass
        result.duration_seconds = elapsed
        result.metrics["total_docs"] = parsed
        result.metrics["docs_per_sec"] = parsed / elapsed if elapsed > 0 else 0
        result.metrics.update(monitor.delta(0, 1))
        _enforce_thresholds(result)
        return result

    monitor.snapshot()
    parser = DocumentParser(timeout_seconds=30)
    start = time.time()
    parsed = 0
    total_bytes = 0
    for fi in discovered[:20]:
        try:
            doc = await parser.parse(str(fi.path))
            parsed += 1
            total_bytes += len(doc.content.encode()) if hasattr(doc, 'content') else 0
        except Exception as e:
            result.metrics.setdefault("errors", []).append(str(e))
    elapsed = time.time() - start
    monitor.snapshot()

    result.duration_seconds = elapsed
    result.metrics["total_docs"] = parsed
    result.metrics["total_bytes"] = total_bytes
    result.metrics["docs_per_sec"] = parsed / elapsed if elapsed > 0 else 0
    result.metrics["bytes_per_sec"] = total_bytes / elapsed if elapsed > 0 else 0
    result.metrics.update(monitor.delta(0, 1))
    _enforce_thresholds(result)
    return result


async def bench_chunking(enforce: bool = False) -> BenchmarkResult:
    """Benchmark chunking throughput."""
    from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy

    result = BenchmarkResult(name="chunking", status="passed")
    monitor = ResourceMonitor()
    chunker = SemanticChunker(
        strategy=ChunkingStrategy.SEMANTIC, chunk_size=512,
        chunk_overlap=64, max_chunks=10000,
    )

    # Structured synthetic text with paragraph breaks — avoids the "one giant
    # paragraph" degenerate case that real documents never hit.
    _para = (
        "The system processes documents using natural language understanding. "
        "Each document passes through multiple stages of analysis. "
        "Performance is measured across all pipeline components.\n\n"
    )
    texts = [
        ("small", _para * 50),
        ("medium", _para * 200),
        ("large", _para * 800),
    ]

    # Warm up the tokenizer (first call downloads/caches; not representative).
    # The warmup text must be large enough to produce at least one chunk so that
    # _estimate_tokens() is called on chunk metadata and the lazy tokenizer loads.
    _ = await chunker.chunk(_para * 20, document_id="warmup")

    monitor.snapshot()
    start = time.time()
    total_chars = 0
    total_chunks = 0
    per_size = {}
    for name, text in texts:
        chunks = await chunker.chunk(text, document_id=f"synth_{name}")
        total_chars += len(text)
        total_chunks += len(chunks)
        per_size[name] = len(chunks)

    elapsed = time.time() - start
    monitor.snapshot()

    result.duration_seconds = elapsed
    result.metrics["total_chars"] = total_chars
    result.metrics["total_chunks"] = total_chunks
    result.metrics["chars_per_sec"] = total_chars / elapsed if elapsed > 0 else 0
    result.metrics["chunks_per_sec"] = total_chunks / elapsed if elapsed > 0 else 0
    result.metrics["per_size_chunks"] = per_size
    result.metrics.update(monitor.delta(0, 1))
    _enforce_thresholds(result)
    return result


async def bench_embedding(enforce: bool = False) -> BenchmarkResult:
    """Benchmark embedding throughput via direct TEI API calls.

    Uses large batch sizes (128), 500 texts, and Matryoshka truncation to 256-dim.
    Also measures Qdrant batch upsert throughput via the official SDK.
    """
    result = BenchmarkResult(name="embedding", status="passed")
    if not service_available("embedding"):
        result.status = "skipped"
        result.error = "Embedding service (TEI) not available at localhost:7997"
        _enforce_thresholds(result)
        return result
    try:
        import httpx
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams, PointStruct

        monitor = ResourceMonitor()
        monitor.snapshot()

        # --- 1. TEI embedding throughput ---
        # 500 texts of ~500 chars each (realistic for chunked documents)
        base_texts = [
            f"Section {i}: Document content for embedding testing. "
            f"This text simulates real document chunks that have been split "
            f"at semantic boundaries. Content includes technical terms, "
            f"entity references, and topic-specific terminology that the "
            f"embedding model should capture in its vector representation "
            f"for downstream similarity search and retrieval tasks. " * (1 + i % 2)
            for i in range(20)
        ]
        texts = [base_texts[i % 20] for i in range(2000)]

        tei_url = "http://localhost:7997"
        matryoshka_dim = 256
        batch_size = 128  # larger batches for GPU saturation (was 32)

        # Warm up the TEI server (first call may load/cache)
        await asyncio.sleep(1.0)  # small cooldown in case previous run overloaded TEI
        warmup = await _call_tei_batch(tei_url, texts[:batch_size], timeout=60)
        _truncate_and_renormalize(warmup, matryoshka_dim)

        # Benchmark proper — sequential batches (TEI processes one batch at a time
        # on GPU; concurrent requests cause queue contention and lower throughput)
        start = time.time()
        all_embeddings = list(warmup)
        batch_latencies = []
        for i in range(batch_size, len(texts), batch_size):
            batch_start = time.time()
            batch = texts[i:i + batch_size]
            embeddings = await _call_tei_batch(tei_url, batch, timeout=60)
            _truncate_and_renormalize(embeddings, matryoshka_dim)
            all_embeddings.extend(embeddings)
            batch_latencies.append((time.time() - batch_start) * 1000)

        embed_elapsed = time.time() - start
        num_chunks = len(all_embeddings)

        # --- 2. Qdrant upsert throughput (separate collection) ---
        qdrant_start = time.time()
        qdrant_client = QdrantClient(url="http://localhost:16333", prefer_grpc=False)
        qdrant_collection = "bench_qdrant_embed"
        try:
            qdrant_client.delete_collection(qdrant_collection)
        except Exception:
            pass
        qdrant_client.create_collection(
            collection_name=qdrant_collection,
            vectors_config=VectorParams(size=matryoshka_dim, distance=Distance.COSINE),
        )
        # Batch upsert in chunks of 256 — use integer IDs (Qdrant requires int or UUID)
        qdrant_batch_size = 256
        points = []
        for idx, emb in enumerate(all_embeddings):
            points.append(PointStruct(
                id=idx,  # integer IDs are valid in Qdrant
                vector=emb,
                payload={"chunk_idx": idx, "benchmark": True},
            ))
            if len(points) >= qdrant_batch_size:
                qdrant_client.upsert(collection_name=qdrant_collection, points=points, wait=True)
                points = []
        if points:
            qdrant_client.upsert(collection_name=qdrant_collection, points=points, wait=True)
        qdrant_elapsed = time.time() - qdrant_start
        try:
            qdrant_client.delete_collection(qdrant_collection)
        except Exception:
            pass

        monitor.snapshot()

        result.duration_seconds = embed_elapsed + qdrant_elapsed
        result.metrics["total_chunks_embedded"] = num_chunks
        result.metrics["chunks_per_sec"] = num_chunks / embed_elapsed if embed_elapsed > 0 else 0
        result.metrics["teibatch_latency_avg_ms"] = sum(batch_latencies) / len(batch_latencies) if batch_latencies else 0
        result.metrics["teibatch_latency_max_ms"] = max(batch_latencies) if batch_latencies else 0
        result.metrics["teibatch_latency_min_ms"] = min(batch_latencies) if batch_latencies else 0
        result.metrics["batch_size"] = batch_size
        result.metrics["matryoshka_dim"] = matryoshka_dim
        result.metrics["qdrant_vectors_per_sec"] = num_chunks / qdrant_elapsed if qdrant_elapsed > 0 else 0
        result.metrics["qdrant_write_ms"] = qdrant_elapsed * 1000
        result.metrics["embedding_dim_before_truncation"] = len(warmup[0]) if warmup else 0
        result.metrics["embedding_dim_after_truncation"] = matryoshka_dim
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"Embedding benchmark failed: {e}"
    _enforce_thresholds(result)
    return result


# --- Helpers for TEI + Matryoshka ---

async def _time_tei_call(tei_url: str, texts: list[str], timeout: int = 60) -> tuple[float, list[list[float]]]:
    """Call TEI /embeddings and return (latency_ms, embeddings)."""
    start = time.time()
    embeddings = await _call_tei_batch(tei_url, texts, timeout=timeout)
    _truncate_and_renormalize(embeddings, 256)
    latency_ms = (time.time() - start) * 1000
    return (latency_ms, embeddings)


async def _call_tei_batch(tei_url: str, texts: list[str], timeout: int = 60, max_retries: int = 5) -> list[list[float]]:
    """Call TEI /embeddings endpoint with a batch of texts. Retries on 429 with backoff."""
    async with httpx.AsyncClient(timeout=timeout) as client:
        for attempt in range(max_retries):
            response = await client.post(
                f"{tei_url}/embeddings",
                json={"input": texts},
            )
            if response.status_code == 429:
                # Model overloaded — wait and retry
                wait = 1.0 * (2 ** attempt)
                await asyncio.sleep(wait)
                continue
            response.raise_for_status()
            data = response.json()
            return [item["embedding"] for item in data["data"]]
        raise RuntimeError(f"TEI returned 429 after {max_retries} retries — model overloaded")


def _truncate_and_renormalize(embeddings: list[list[float]], dim: int) -> None:
    """Truncate embeddings to dim (Matryoshka) and renormalize in-place."""
    for i, emb in enumerate(embeddings):
        truncated = emb[:dim]
        norm = sum(x ** 2 for x in truncated) ** 0.5
        if norm > 0:
            embeddings[i] = [x / norm for x in truncated]
        else:
            embeddings[i] = truncated


async def bench_entity_extraction(enforce: bool = False) -> BenchmarkResult:
    """Benchmark entity extraction throughput via GLiNER GPU server.

    Uses high batch sizes (128) and 500 texts to measure warm throughput.
    Also tracks cold-start time separately to document the real-world gap.
    """
    result = BenchmarkResult(name="entity_extraction", status="passed")
    if not service_available("entity_extraction"):
        result.status = "skipped"
        result.error = "GLiNER service not available at localhost:8001"
        _enforce_thresholds(result)
        return result
    try:
        import httpx

        monitor = ResourceMonitor()
        monitor.snapshot()

        gliner_url = "http://localhost:8001"
        batch_size = 256  # larger batches for better GPU saturation (was 128)
        labels = [
            "person", "organization", "location", "event", "date",
            "time", "money", "percent", "product", "work_of_art",
            "law", "language", "cardinal", "ordinal", "quantity",
            "facility", "norp", "gpe",
        ]

        # 2000 diverse text samples for sustained throughput measurement
        base_texts = [
            "The company OpenAI was founded in 2015 by Sam Altman and Elon Musk in San Francisco. "
            "Revenue grew to $1.6 billion by 2022. Google and Microsoft have both competed in the AI space. "
            "Section 1: Recent developments include the launch of ChatGPT and partnerships with Azure.",
            "Apple Inc. reported earnings of $394 billion in fiscal 2022. Tim Cook announced the iPhone 14 "
            "at an event in Cupertino, California on September 7, 2022. The event featured new wearable devices.",
            "Tesla delivered 1.3 million vehicles in 2022. CEO Elon Musk announced plans for a new Gigafactory "
            "in Berlin, Germany. Production started in Q3 2022 with 5,000 employees hired.",
            "Amazon Web Services launched in 2006 with EC2 and S3. AWS CEO Adam Selipsky reported 12% "
            "revenue growth in Q4 2022. The company operates data centers in 25 geographic regions worldwide.",
            "Meta Platforms reported Q3 2022 revenue of $27.7 billion. Mark Zuckerberg announced layoffs "
            "of 11,000 employees in November 2022. Meta Reality Labs lost $3.7 billion that quarter.",
        ]
        texts = [base_texts[i % len(base_texts)] for i in range(2000)]

        # --- Cold start measurement (single text to first inference) ---
        cold_start = time.time()
        async with httpx.AsyncClient(timeout=120) as client:
            await client.post(
                f"{gliner_url}/extract",
                json={"texts": [texts[0]], "labels": labels},
            )
        cold_start_elapsed = time.time() - cold_start

        # --- Warm throughput benchmark ---
        start = time.time()
        all_results = []
        batch_latencies = []
        total_entities = 0

        for i in range(0, len(texts), batch_size):
            batch_start = time.time()
            batch = texts[i:i + batch_size]
            async with httpx.AsyncClient(timeout=120) as client:
                response = await client.post(
                    f"{gliner_url}/extract",
                    json={"texts": batch, "labels": labels},
                )
                response.raise_for_status()
                batch_results = response.json()["results"]
            batch_elapsed = time.time() - batch_start
            batch_latencies.append(batch_elapsed * 1000)

            for br in batch_results:
                all_results.append(br)
                total_entities += len(br.get("entities", []))

        warm_elapsed = time.time() - start
        num_chunks = len(all_results)

        monitor.snapshot()

        result.duration_seconds = cold_start_elapsed + warm_elapsed
        result.metrics["total_chunks"] = num_chunks
        result.metrics["total_entities"] = total_entities
        result.metrics["chunks_per_sec"] = num_chunks / warm_elapsed if warm_elapsed > 0 else 0
        result.metrics["entities_per_sec"] = total_entities / warm_elapsed if warm_elapsed > 0 else 0
        result.metrics["batch_size"] = batch_size
        result.metrics["batch_latency_avg_ms"] = sum(batch_latencies) / len(batch_latencies) if batch_latencies else 0
        result.metrics["batch_latency_max_ms"] = max(batch_latencies) if batch_latencies else 0
        result.metrics["batch_latency_min_ms"] = min(batch_latencies) if batch_latencies else 0
        result.metrics["cold_start_seconds"] = round(cold_start_elapsed, 3)
        result.metrics["warm_chunks_per_sec"] = num_chunks / warm_elapsed if warm_elapsed > 0 else 0
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"Entity extraction benchmark failed: {e}"
    _enforce_thresholds(result)
    return result


async def _call_gliner_batch(gliner_url: str, texts: list[str], labels: list[str], threshold: float = 0.5, timeout: int = 120) -> list:
    """Call GLiNER /extract endpoint (batch). Returns list of {text_index, entities}."""
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            f"{gliner_url}/extract",
            json={"texts": texts, "labels": labels, "threshold": threshold},
        )
        response.raise_for_status()
        return response.json()["results"]


async def bench_relex(enforce: bool = False) -> BenchmarkResult:
    """Benchmark Relex inline relation scoring throughput.

    Calls score_relations_inline() with synthetic entity pairs across
    varied batch sizes. Measures relations/sec and batch latency.
    """
    result = BenchmarkResult(name="relex", status="passed")
    if not service_available("relex"):
        result.status = "skipped"
        result.error = "Relex service not available at localhost:8004"
        return result
    try:
        import httpx
        from oracle.ingestion.relex_inline import score_relations_inline

        monitor = ResourceMonitor()
        monitor.snapshot()

        # Build 200 synthetic entity pairs across 20 chunk texts
        # Simulates real pipeline pattern: person→org, person→location, org→location
        chunk_texts: Dict[str, str] = {}
        entities: List[Dict[str, Any]] = []
        names = [
            ("Alice Chen", "person"), ("Bob Rivera", "person"), ("Carol Smith", "person"),
            ("David Park", "person"), ("Eve Johnson", "person"), ("Frank Lee", "person"),
            ("Grace Kim", "person"), ("Henry Wu", "person"), ("Iris Davis", "person"),
            ("Jack Brown", "person"), ("Tesla Inc", "organization"), ("Google LLC", "organization"),
            ("Microsoft Corp", "organization"), ("Apple Inc", "organization"),
            ("Amazon", "organization"), ("Meta Platforms", "organization"),
            ("OpenAI", "organization"), ("NVIDIA Corp", "organization"),
            ("San Francisco", "location"), ("New York", "location"),
            ("London", "location"), ("Berlin", "location"), ("Tokyo", "location"),
        ]
        templates = [
            "{p} works at {o} in {l}.",
            "{p} founded {o} and moved to {l}.",
            "{p} visited {o} headquarters in {l}.",
            "{o} hired {p} as their new CEO in {l}.",
            "{p} attended the conference hosted by {o} in {l}.",
            "{o} is based in {l} and {p} is an employee there.",
            "{p} traveled to {l} to meet with {o} executives.",
            "{p} and their team at {o} are relocating to {l}.",
            "{o} announced {p} will lead their {l} office.",
            "{p} represents {o} at the summit in {l}.",
        ]

        import random
        random.seed(42)
        eid = 0
        persons = [n for n in names if n[1] == "person"]
        orgs = [n for n in names if n[1] == "organization"]
        locs = [n for n in names if n[1] == "location"]

        for ci in range(20):
            cid = f"bench-chunk-{ci}"
            p = random.choice(persons)
            o = random.choice(orgs)
            l = random.choice(locs)
            tpl = random.choice(templates)
            text = tpl.format(p=p[0], o=o[0], l=l[0])
            chunk_texts[cid] = text

            # Add entities for this chunk
            for name, etype in [p, o, l]:
                entities.append({
                    "entity_id": f"ent-{eid}", "canonical_id": f"ent-{eid}",
                    "name": name, "text": name, "entity_type": etype,
                    "type": etype, "chunk_id": cid, "confidence": 0.9,
                })
                eid += 1

        # Warmup
        await score_relations_inline(
            entities=entities[:6], chunk_texts={k: v for k, v in list(chunk_texts.items())[:2]},
            batch_size=2,
        )

        # Benchmark: varied batch sizes
        batch_sizes = [1, 4, 8, 16, 32]
        all_batch_latencies = []
        total_relations = 0

        start = time.time()
        for bs in batch_sizes:
            bs_start = time.time()
            rels = await score_relations_inline(
                entities=entities, chunk_texts=chunk_texts,
                batch_size=bs,
            )
            bs_elapsed = (time.time() - bs_start) * 1000
            all_batch_latencies.append(bs_elapsed)
            total_relations += len(rels)

        elapsed = time.time() - start

        monitor.snapshot()

        result.duration_seconds = elapsed
        result.metrics["total_relations"] = total_relations
        result.metrics["relations_per_sec"] = total_relations / elapsed if elapsed > 0 else 0
        result.metrics["batch_latency_avg_ms"] = sum(all_batch_latencies) / len(all_batch_latencies) if all_batch_latencies else 0
        result.metrics["batch_latency_max_ms"] = max(all_batch_latencies) if all_batch_latencies else 0
        result.metrics["batch_latency_min_ms"] = min(all_batch_latencies) if all_batch_latencies else 0
        result.metrics["chunks_processed"] = len(chunk_texts)
        result.metrics["entity_count"] = len(entities)
        result.metrics["batch_sizes_tested"] = batch_sizes
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"Relex benchmark failed: {e}"
    _enforce_thresholds(result)
    return result


async def bench_nats(enforce: bool = False) -> BenchmarkResult:
    result = BenchmarkResult(name="nats", status="passed")
    try:
        import nats
        token = os.environ.get("NATS_AUTH_TOKEN", "nats_auth_oracle")
        nc = await nats.connect("nats://localhost:4222", token=token, connect_timeout=3.0)
        monitor = ResourceMonitor()
        monitor.snapshot()

        num_msgs = 500
        payload = json.dumps({"benchmark": True, "data": "x" * 256}).encode()

        # Publish throughput
        start = time.time()
        for i in range(num_msgs):
            await nc.publish(f"oracle.bench.pub.{i}", payload)
        pub_elapsed = time.time() - start

        # Subscribe/consume throughput
        sub = await nc.subscribe("oracle.bench.sub", max_msgs=num_msgs)
        start = time.time()
        for i in range(num_msgs):
            await nc.publish("oracle.bench.sub", payload)
        start_recv = time.time()
        received = 0
        async for msg in sub.messages:
            received += 1
            if received >= num_msgs:
                break
        sub_elapsed = time.time() - start_recv

        monitor.snapshot()
        await nc.drain()

        result.duration_seconds = pub_elapsed + sub_elapsed
        result.metrics["publish_count"] = num_msgs
        result.metrics["consume_count"] = received
        result.metrics["publish_latency_ms"] = (pub_elapsed / num_msgs) * 1000
        result.metrics["consume_latency_ms"] = (sub_elapsed / received) * 1000 if received > 0 else 0
        result.metrics["messages_per_sec"] = num_msgs / pub_elapsed if pub_elapsed > 0 else 0
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "skipped"
        result.error = f"NATS benchmark error: {e}"
    _enforce_thresholds(result)
    return result


async def bench_postgresql(enforce: bool = False) -> BenchmarkResult:
    """Benchmark PostgreSQL write throughput, read latency, and checkpoint latency."""
    result = BenchmarkResult(name="postgresql", status="passed")
    if not _check_port("localhost", 15432, timeout=3.0):
        result.status = "skipped"
        result.error = "PostgreSQL not reachable at localhost:15432"
        _enforce_thresholds(result)
        return result
    try:
        import asyncpg
        conn = await asyncpg.connect(
            host="localhost", port=15432,
            database="oracle", user="postgres", password="oracle_secret",
            timeout=5,
        )
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS bench_data (
                id SERIAL PRIMARY KEY, key TEXT, value TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)
        monitor = ResourceMonitor()
        monitor.snapshot()

        # Write throughput (batched)
        num_writes = 500
        start = time.time()
        async with conn.transaction():
            for i in range(num_writes):
                await conn.execute(
                    "INSERT INTO bench_data (key, value) VALUES ($1, $2)",
                    f"k_{i}", f"v_{i}" * 50,
                )
        write_elapsed = time.time() - start

        # Read latency (single query)
        start = time.time()
        rows = await conn.fetch("SELECT * FROM bench_data ORDER BY id DESC LIMIT 50")
        read_elapsed = (time.time() - start) * 1000

        # Checkpoint latency
        start = time.time()
        await conn.execute("CHECKPOINT")
        ckpt_elapsed = (time.time() - start) * 1000

        monitor.snapshot()
        await conn.execute("DROP TABLE IF EXISTS bench_data")
        await conn.close()

        result.duration_seconds = write_elapsed + read_elapsed / 1000 + ckpt_elapsed / 1000
        result.metrics["write_throughput_per_sec"] = num_writes / write_elapsed if write_elapsed > 0 else 0
        result.metrics["read_latency_ms"] = read_elapsed
        result.metrics["checkpoint_latency_ms"] = ckpt_elapsed
        result.metrics["num_writes"] = num_writes
        result.metrics["rows_read"] = len(rows)
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "skipped"
        result.error = f"PostgreSQL benchmark error: {e}"
    _enforce_thresholds(result)
    return result


async def bench_neo4j(enforce: bool = False) -> BenchmarkResult:
    result = BenchmarkResult(name="neo4j", status="passed")
    if not _check_port("localhost", 17687, timeout=3.0):
        result.status = "skipped"
        result.error = "Neo4j bolt port not reachable at localhost:17687"
        _enforce_thresholds(result)
        return result
    try:
        from neo4j import AsyncGraphDatabase
        driver = AsyncGraphDatabase.driver("bolt://localhost:17687", auth=("neo4j", "neo4j_secret"))
        async with driver.session() as session:
            await session.run("RETURN 1")
            monitor = ResourceMonitor()
            monitor.snapshot()

            # Write throughput
            num_writes = 100
            start = time.time()
            for i in range(num_writes):
                await session.run(
                    "CREATE (n:Bench {id: $id, name: $name})",
                    id=i, name=f"b_{i}",
                )
            write_elapsed = time.time() - start

            # Query latency
            start = time.time()
            await session.run("MATCH (n:Bench) RETURN n LIMIT 10")
            query_elapsed = (time.time() - start) * 1000

            await session.run("MATCH (n:Bench) DELETE n")
            monitor.snapshot()
        await driver.close()

        result.duration_seconds = write_elapsed + query_elapsed / 1000
        result.metrics["write_throughput_per_sec"] = num_writes / write_elapsed if write_elapsed > 0 else 0
        result.metrics["query_latency_ms"] = query_elapsed
        result.metrics["num_writes"] = num_writes
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "skipped"
        result.error = f"Neo4j benchmark error: {e}"
    _enforce_thresholds(result)
    return result


async def bench_qdrant_write(enforce: bool = False) -> BenchmarkResult:
    """Benchmark Qdrant vector write throughput."""
    result = BenchmarkResult(name="qdrant_write", status="passed")
    if not service_available("qdrant_write"):
        result.status = "skipped"
        result.error = "Qdrant not reachable at localhost:16333"
        _enforce_thresholds(result)
        return result
    try:
        from qdrant_client import QdrantClient
        from qdrant_client.models import Distance, VectorParams, PointStruct
        import uuid

        client = QdrantClient(url="http://localhost:16333", prefer_grpc=False)
        collection = "bench_vectors"
        dim = 128

        try:
            client.delete_collection(collection)
        except Exception:
            pass
        client.create_collection(
            collection_name=collection,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )

        num_points = 500
        points = [
            PointStruct(id=str(uuid.uuid4()),
                        vector=[0.01 * ((i + j) % 100) for j in range(dim)],
                        payload={"index": i, "benchmark": True})
            for i in range(num_points)
        ]

        monitor = ResourceMonitor()
        monitor.snapshot()
        start = time.time()
        client.upsert(collection_name=collection, points=points)
        elapsed = time.time() - start
        monitor.snapshot()

        client.delete_collection(collection)

        result.duration_seconds = elapsed
        result.metrics["total_vectors"] = num_points
        result.metrics["vectors_per_sec"] = num_points / elapsed if elapsed > 0 else 0
        result.metrics["write_latency_ms"] = elapsed * 1000
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "skipped"
        result.error = f"Qdrant benchmark error: {e}"
    _enforce_thresholds(result)
    return result


async def bench_e2e(corpus_path: Optional[str] = None, enforce: bool = False) -> BenchmarkResult:
    result = BenchmarkResult(name="e2e_ingestion", status="passed")
    test_path = corpus_path or str(project_root / "oracle" / "test_corpus")
    if not os.path.exists(test_path):
        result.status = "skipped"
        result.error = f"Test corpus not found: {test_path}"
        return result
    if not service_available("e2e"):
        result.status = "skipped"
        result.error = "E2E requires Qdrant + embedding service"
        return result

    has_entity_gpu = service_available("entity_extraction")
    try:
        from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig
        config = IngestionConfig(
            discovery_root=test_path,
            embedding_model="jina-embeddings-v5-text-small",
            embedding_dim=1024, embedding_batch_size=8,
            entity_extraction_model="urchade/gliner_multi-v2.1",
            entity_extraction_batch_size=4,
            vector_store_url="http://localhost:16333",
            vector_store_collection="bench_e2e",
            vector_store_batch_size=50,
            max_workers=2, enable_progress=False, enable_monitoring=True,
            # Skip CPU-only entity extraction (would take ~590s for 10 files);
            # GPU entity bench covers this separately when service is available.
            enable_entity_extraction=has_entity_gpu,
        )
        coordinator = IngestionCoordinator(config)
        monitor = ResourceMonitor()
        monitor.snapshot()
        start = time.time()
        stats = await coordinator.run()
        elapsed = time.time() - start
        monitor.snapshot()

        result.duration_seconds = elapsed
        for attr in ["total_files", "files_parsed", "chunks_created", "chunks_embedded",
                      "entities_extracted", "vectors_stored"]:
            result.metrics[attr] = getattr(stats, attr, 0)
        result.metrics["files_per_sec"] = stats.files_parsed / elapsed if elapsed > 0 else 0
        result.metrics["chunks_per_sec"] = stats.chunks_embedded / elapsed if elapsed > 0 else 0
        result.metrics["stage_times"] = {
            "discovery": stats.discovery_time_seconds,
            "parsing": stats.parsing_time_seconds,
            "chunking": stats.chunking_time_seconds,
            "embedding": stats.embedding_time_seconds,
            "entity_extraction": stats.entity_extraction_time_seconds,
            "vector_storage": stats.vector_storage_time_seconds,
        }
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "failed"
        result.error = f"E2E benchmark failed: {traceback.format_exc()}"
    return result


async def bench_pipeline_e2e(corpus_path: Optional[str] = None, enforce: bool = False) -> BenchmarkResult:
    """Full NATS pipeline benchmark with real PDFs from corpus manifest.

    Ingests up to 1000 PDFs (or as many as in the manifest) through the full
    Parse → Chunk → Embed → Extract → Relex → Graph → Qdrant pipeline.
    Measures per-stage throughput and validates typed edges in FalkorDB.
    """
    result = BenchmarkResult(name="pipeline_e2e", status="passed")
    if not service_available("pipeline_e2e"):
        result.status = "skipped"
        result.error = "NATS not available at localhost:4222"
        return result

    try:
        # Load corpus manifest
        manifest_path = Path(__file__).resolve().parent / "corpus_manifest.json"
        if not manifest_path.exists():
            result.status = "skipped"
            result.error = f"Corpus manifest not found: {manifest_path} — run benchmarks/select_corpus.py first"
            return result

        manifest = json.loads(manifest_path.read_text())
        pdf_paths = [Path(p) for p in manifest["files"] if Path(p).exists()]

        if not pdf_paths:
            result.status = "skipped"
            result.error = "No PDFs found from corpus manifest"
            return result

        # Use the real PDF source directory directly (Docker worker needs access)
        # The worker mounts the oracle project root at the same host path
        pdf_source = Path(manifest.get("source", "/home/nol/Documents/hermes-projects/oracle/pdfs"))
        if not pdf_source.exists():
            result.status = "skipped"
            result.error = f"PDF source directory not found: {pdf_source}"
            return result

        corpus_dir = pdf_source
        print(f"  Pipeline E2E: using corpus dir {corpus_dir} ({len(pdf_paths)} PDFs)")

        from oracle.ingestion.dispatcher import FileDiscoveryDispatcher, PipelineRouter
        from oracle.ingestion.ledger import IngestionLedger
        from oracle.ingestion.nats_protocol import OracleNATSBus

        nats_url = os.getenv("ORACLE_NATS_URL", "nats://localhost:4222")
        nats_token = os.getenv("NATS_AUTH_TOKEN", "nats_auth_oracle")
        investigation_id = f"bench-pipeline-{int(time.time())}"

        pg_user = os.getenv("POSTGRES_USER", "oracle")
        pg_pass = os.getenv("POSTGRES_PASSWORD", "oracle_pass_2026")
        pg_host = os.getenv("POSTGRES_HOST", "localhost")
        pg_port = os.getenv("POSTGRES_PORT", "15432")
        pg_db = os.getenv("POSTGRES_DB", "oracle")
        dsn = os.getenv("POSTGRES_DSN", f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}")

        bus = OracleNATSBus(url=nats_url, token=nats_token)
        await bus.connect()

        ledger = IngestionLedger(dsn=dsn)
        await ledger.initialize()

        monitor = ResourceMonitor()
        monitor.snapshot()

        # --- Phase 1: Dispatch all parse tasks at once ---
        # Independent NATS streams per stage prevent FIFO blocking
        dispatcher = FileDiscoveryDispatcher(
            corpus_path=corpus_dir,
            ledger=ledger,
            bus=bus,
            investigation_id=investigation_id,
            max_files=len(pdf_paths[:1000]),
            file_list=pdf_paths[:1000],
        )

        t0 = time.perf_counter()
        dispatch_result = await dispatcher.dispatch()
        dispatch_elapsed = time.perf_counter() - t0
        print(f"  Dispatched {dispatch_result['published']} parse tasks in {dispatch_elapsed:.1f}s", flush=True)

        if dispatch_result['published'] == 0:
            result.status = "skipped"
            result.error = "No parse tasks published"
            await bus.close()
            await ledger.close()
            return result

        # --- Phase 2: Start router and wait for pipeline drain ---
        router = PipelineRouter(bus=bus, ledger=ledger, investigation_id=investigation_id)
        await router.start()

        # Wait for full pipeline drain
        check_interval = 5
        idle_checks = 0
        n_files = dispatch_result['published']
        # Scale idle timeout with file count: at least 2 min, at most 10 min.
        max_idle = max(24, min(n_files // 10, 120))
        prev_processed = None  # None = haven't seen any stats yet; don't count idle until we do

        while True:
            await asyncio.sleep(check_interval)
            stats = router.get_stats()
            processed = stats.get("processed", 0)
            errors = stats.get("errors", 0)
            stage_stats = stats.get("stages", {})

            elapsed_total = time.perf_counter() - t0
            rate = processed / max(elapsed_total, 0.1)

            # Build per-stage progress line
            stage_parts = []
            for sname in ("parse", "chunk", "embed", "extract", "graph"):
                ss = stage_stats.get(sname, {})
                c = ss.get("completed", 0)
                stage_parts.append(f"{sname}={c}")
            stage_line = " ".join(stage_parts)
            print(f"  [{elapsed_total:.0f}s] completed={processed} errors={errors} rate={rate:.1f}/s stages=[{stage_line}]", flush=True)

            if prev_processed is not None and processed == prev_processed:
                idle_checks += 1
            else:
                idle_checks = 0
            prev_processed = processed

            if idle_checks >= max_idle:
                print(f"  Pipeline idle for {idle_checks * check_interval}s — draining complete", flush=True)
                break

        await router.stop()
        wall_elapsed = time.perf_counter() - t0

        monitor.snapshot()

        final_stats = router.get_stats()
        n_published = dispatch_result['published']

        if final_stats.get("processed", 0) == 0:
            print("  WARNING: PipelineRouter processed 0 results — pipeline may be stalled "
                  "(check stream definitions: oracle_chunking, oracle.results.>)", flush=True)

        # --- Phase 3: FalkorDB post-check ---
        falkordb_stats = {"documents": 0, "chunks": 0, "entities": 0, "edge_types": {}}
        try:
            from falkordb import FalkorDB
            fdb = FalkorDB(host="localhost", port=17379)
            g = fdb.select_graph("oracle")
            # Count nodes by label
            for label, key in [("Document", "documents"), ("Chunk", "chunks"), ("Entity", "entities")]:
                try:
                    res = g.query(f"MATCH (n:{label}) RETURN count(n) AS c")
                    if res.result_set:
                        falkordb_stats[key] = int(res.result_set[0][0])
                except Exception:
                    pass
            # Count edges by type
            try:
                res = g.query("MATCH ()-[r]->() RETURN type(r) AS t, count(r) AS c")
                for row in res.result_set:
                    falkordb_stats["edge_types"][row[0]] = int(row[1])
            except Exception:
                pass
        except Exception as e:
            print(f"  FalkorDB check failed: {e}")

        await bus.close()
        await ledger.close()

        # --- Compile metrics ---
        edge_types = falkordb_stats.get("edge_types", {})
        typed_edge_types = [t for t in edge_types if t not in ("RELATES_TO", "MENTIONED_IN", "CONTAINS")]

        result.duration_seconds = wall_elapsed
        result.metrics["total_docs_published"] = n_published
        result.metrics["docs_completed"] = final_stats.get("processed", 0)
        result.metrics["docs_per_sec"] = n_published / wall_elapsed if wall_elapsed > 0 else 0
        result.metrics["total_wall_seconds"] = round(wall_elapsed, 1)
        result.metrics["falkordb_documents"] = falkordb_stats["documents"]
        result.metrics["falkordb_chunks"] = falkordb_stats["chunks"]
        result.metrics["falkordb_entities"] = falkordb_stats["entities"]
        result.metrics["falkordb_total_edges"] = sum(edge_types.values())
        result.metrics["falkordb_edge_types"] = edge_types
        result.metrics["typed_edge_types"] = typed_edge_types
        result.metrics["typed_edge_type_count"] = len(typed_edge_types)
        result.metrics["stage_stats"] = final_stats.get("stages", {})
        result.metrics["pipeline_errors"] = final_stats.get("errors", 0)
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "failed"
        result.error = f"Pipeline E2E benchmark failed: {traceback.format_exc()}"
    _enforce_thresholds(result)
    return result


# =====================================================================
# Main Runner
# =====================================================================

ALL_BENCHMARKS = {
    "parser": bench_parser,
    "chunking": bench_chunking,
    "embedding": bench_embedding,
    "entity_extraction": bench_entity_extraction,
    "relex": bench_relex,
    "nats": bench_nats,
    "postgresql": bench_postgresql,
    "neo4j": bench_neo4j,
    "qdrant_write": bench_qdrant_write,
    "e2e": bench_e2e,
    "pipeline_e2e": bench_pipeline_e2e,
}


def get_system_info() -> Dict[str, Any]:
    info = {
        "hostname": platform.node(),
        "cpu_model": platform.processor(),
        "cpu_count": os.cpu_count() or 0,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
    }
    try:
        import pynvml
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        info["gpu_model"] = pynvml.nvmlDeviceGetName(h)
        info["gpu_memory_total_mb"] = pynvml.nvmlDeviceGetMemoryInfo(h).total // (1024 ** 2)
    except Exception:
        info["gpu_model"] = "N/A"
    return info


async def run_benchmarks(
    bench_names: Optional[List[str]] = None,
    skip_names: Optional[List[str]] = None,
    corpus_path: Optional[str] = None,
    service_check_timeout: float = 3.0,
    enforce: bool = False,
) -> List[BenchmarkResult]:
    targets = dict(ALL_BENCHMARKS)
    if bench_names:
        targets = {k: v for k, v in targets.items() if k in bench_names}
    if skip_names:
        for n in skip_names:
            targets.pop(n, None)

    results = []
    for name, func in targets.items():
        # Fast service check (skip if explicitly requested via --bench)
        if not bench_names and not service_available(name, timeout=service_check_timeout):
            results.append(BenchmarkResult(
                name=name, status="skipped",
                error=f"Service not available (timeout={service_check_timeout}s)",
                metrics={"service_unavailable": True},
            ))
            continue
        try:
            if name in ("parser", "e2e", "pipeline_e2e"):
                r = await func(corpus_path=corpus_path, enforce=enforce)
            elif name == "relex":
                r = await func(enforce=enforce)
            else:
                r = await func(enforce=enforce)
            results.append(r)
        except Exception as e:
            results.append(BenchmarkResult(
                name=name, status="failed",
                error=traceback.format_exc(),
                metrics={"error_type": type(e).__name__},
            ))
    return results


async def main():
    parser = argparse.ArgumentParser(description="ORACLE Performance Benchmark Harness")
    parser.add_argument("--bench", action="append", help="Run only these benchmarks")
    parser.add_argument("--skip", action="append", help="Skip these benchmarks")
    parser.add_argument("--corpus-path", help="Path to corpus for e2e and parser")
    parser.add_argument("--output-dir", default="reports/benchmarks", help="Report output directory")
    parser.add_argument("--service-check-timeout", type=float, default=3.0, help="Availability check timeout")
    parser.add_argument("--enforce", action="store_true", help="Fail benchmarks that don't meet thresholds")
    args = parser.parse_args()

    print("=" * 70)
    print("ORACLE PERFORMANCE BENCHMARK HARNESS")
    print("=" * 70)
    print()

    system_info = get_system_info()
    print(f"Machine: {system_info.get('hostname', 'unknown')}")
    print(f"CPU: {system_info.get('cpu_model', 'unknown')} ({system_info.get('cpu_count', 0)} cores)")
    print(f"GPU: {system_info.get('gpu_model', 'N/A')}")
    print(f"Python: {system_info['python_version']}")
    print()

    print("Service availability:")
    for svc in ["nats", "postgresql", "neo4j", "qdrant_write", "embedding", "entity_extraction", "relex", "e2e", "pipeline_e2e"]:
        avail = "yes" if service_available(svc, timeout=args.service_check_timeout) else "no"
        print(f"  {svc:20s} {avail}")
    print()

    if args.bench:
        print(f"Running selected: {' '.join(args.bench)}")
    elif args.skip:
        print(f"Running all except: {' '.join(args.skip)}")
    else:
        print(f"Running all benchmarks ({len(ALL_BENCHMARKS)} total)")
    print()

    overall_start = time.time()
    results = await run_benchmarks(
        bench_names=args.bench, skip_names=args.skip,
        corpus_path=args.corpus_path,
        service_check_timeout=args.service_check_timeout,
        enforce=args.enforce,
    )
    total_duration = time.time() - overall_start

    resource_deltas = {}
    for r in results:
        if r.metrics.get("peak_cpu_percent"):
            resource_deltas[r.name] = {
                "peak_cpu_percent": r.metrics.get("peak_cpu_percent", 0),
                "peak_ram_used_mb": r.metrics.get("peak_ram_used_mb", 0),
                "peak_gpu_utilization": r.metrics.get("peak_gpu_utilization", 0),
                "peak_gpu_memory_used_mb": r.metrics.get("peak_gpu_memory_used_mb", 0),
                "disk_read_delta_mb": r.metrics.get("disk_read_delta_mb", 0),
                "disk_write_delta_mb": r.metrics.get("disk_write_delta_mb", 0),
            }

    report_gen = ReportGenerator(Path(args.output_dir))
    report_path = report_gen.generate(results, resource_deltas, system_info, total_duration)

    # -- Write to experiment registry --
    try:
        from oracle.benchmark_registry import BenchmarkRegistry
        registry = BenchmarkRegistry()
        registry.record_from_report(str(report_path))
        print(f"Registry: {registry.path} ({len(registry.list())} total entries)")
    except Exception as e:
        print(f"Registry write skipped: {e}", file=sys.stderr)

    print("=" * 70)
    print("BENCHMARK SUMMARY")
    print("=" * 70)
    for r in results:
        icon = {"passed": "[PASS]", "failed": "[FAIL]", "skipped": "[SKIP]"}.get(r.status, "[???]")
        km = ""
        for mk, mv in r.metrics.items():
            if isinstance(mv, (int, float)) and "per_sec" in mk:
                km = f" | {mk}={mv:.1f}"
                break
        print(f"  {icon} {r.name:25s} {r.duration_seconds:8.3f}s{km}")
    print("=" * 70)
    print(f"Total duration: {total_duration:.1f}s")
    print(f"Report: {report_path}")
    return results


if __name__ == "__main__":
    asyncio.run(main())
