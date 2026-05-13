"""
ORACLE Performance Benchmark Harness

A repeatable benchmark suite measuring throughput and latency across all
pipeline components. Produces JSON + Markdown reports under reports/benchmarks/.

Usage:
    python -m benchmarks.benchmark_runner
    python -m benchmarks.benchmark_runner --bench parser --bench chunking
    python -m benchmarks.benchmark_runner --skip nats --skip postgresql
    python -m benchmarks.benchmark_runner --corpus-path /path/to/corpus
"""

import argparse
import asyncio
import json
import os
import platform
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))


# =====================================================================
# Data Models
# =====================================================================

@dataclass
class BenchmarkResult:
    """Result of a single benchmark run."""
    name: str
    status: str  # "passed", "failed", "skipped"
    duration_seconds: float = 0.0
    metrics: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


@dataclass
class ResourceSnapshot:
    """Point-in-time resource usage snapshot."""
    timestamp: float
    cpu_percent: float = 0.0
    ram_used_mb: float = 0.0
    ram_total_mb: float = 0.0
    gpu_memory_used_mb: float = 0.0
    gpu_memory_total_mb: float = 0.0
    gpu_utilization: float = 0.0
    disk_read_mb: float = 0.0
    disk_write_mb: float = 0.0


# =====================================================================
# Resource Monitoring
# =====================================================================

class ResourceMonitor:
    """Tracks GPU, CPU, RAM, and disk usage during benchmarks."""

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
        """Take a point-in-time resource snapshot."""
        snap = ResourceSnapshot(timestamp=time.time())

        if self._has_psutil:
            snap.cpu_percent = self.psutil.cpu_percent(interval=0.1)
            mem = self.psutil.virtual_memory()
            snap.ram_used_mb = mem.used / (1024 * 1024)
            snap.ram_total_mb = mem.total / (1024 * 1024)

            try:
                io = self.psutil.disk_io_counters()
                if io:
                    snap.disk_read_mb = io.read_bytes / (1024 * 1024)
                    snap.disk_write_mb = io.write_bytes / (1024 * 1024)
            except Exception:
                pass

        if self._has_gpu:
            try:
                handle = self.pynvml.nvmlDeviceGetHandleByIndex(0)
                mem_info = self.pynvml.nvmlDeviceGetMemoryInfo(handle)
                snap.gpu_memory_used_mb = mem_info.used / (1024 * 1024)
                snap.gpu_memory_total_mb = mem_info.total / (1024 * 1024)
                util = self.pynvml.nvmlDeviceGetUtilizationRates(handle)
                snap.gpu_utilization = util.gpu
            except Exception:
                pass

        self.snapshots.append(snap)
        return snap

    def delta(self, start_idx: int, end_idx: int) -> Dict[str, Any]:
        """Compute resource deltas between two snapshot indices."""
        if end_idx <= start_idx or start_idx < 0 or end_idx >= len(self.snapshots):
            return {}

        s = self.snapshots[start_idx]
        e = self.snapshots[end_idx]

        return {
            "peak_cpu_percent": max(x.cpu_percent for x in self.snapshots[start_idx:end_idx + 1]),
            "peak_ram_used_mb": max(x.ram_used_mb for x in self.snapshots[start_idx:end_idx + 1]),
            "peak_gpu_utilization": max(x.gpu_utilization for x in self.snapshots[start_idx:end_idx + 1]),
            "peak_gpu_memory_used_mb": max(x.gpu_memory_used_mb for x in self.snapshots[start_idx:end_idx + 1]),
            "disk_read_delta_mb": e.disk_read_mb - s.disk_read_mb,
            "disk_write_delta_mb": e.disk_write_mb - s.disk_write_mb,
        }


# =====================================================================
# Report Generator
# =====================================================================

class ReportGenerator:
    """Produces JSON + Markdown benchmark reports."""

    def __init__(self, output_dir: Path):
        self.output_dir = output_dir
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def generate(self, results: List[BenchmarkResult],
                 resource_deltas: Dict[str, Dict],
                 system_info: Dict[str, Any],
                 total_duration: float) -> Path:
        """Generate JSON and Markdown report files."""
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
            "benchmarks": {},
            "resource_usage": resource_deltas,
            "thresholds": THRESHOLDS,
        }

        for r in results:
            report["benchmarks"][r.name] = {
                "status": r.status,
                "duration_seconds": round(r.duration_seconds, 3),
                "metrics": r.metrics,
                "error": r.error,
                "thresholds_met": _check_thresholds(r),
            }

        # Write JSON
        json_path = self.output_dir / f"benchmark_{timestamp}.json"
        with open(json_path, "w") as f:
            json.dump(report, f, indent=2, default=str)

        # Write Markdown
        md_path = self.output_dir / f"benchmark_{timestamp}.md"
        md_path.write_text(_format_markdown(report))

        # Write latest symlink-friendly copy
        latest_json = self.output_dir / "latest.json"
        latest_md = self.output_dir / "latest.md"
        latest_json.symlink_to(json_path.name) if not latest_json.exists() else None
        latest_md.symlink_to(md_path.name) if not latest_md.exists() else None
        # Overwrite symlinks properly
        for src, dst in [(json_path, latest_json), (md_path, latest_md)]:
            if dst.is_symlink() or dst.exists():
                dst.unlink()
            dst.symlink_to(src.name)

        return json_path


# =====================================================================
# Thresholds (documented but NOT enforced)
# =====================================================================

THRESHOLDS = {
    "parser": {
        "min_docs_per_sec": 10,
        "description": "Parser should process at least 10 docs/sec for plain text, 5 for PDF/DOCX",
    },
    "chunking": {
        "min_chars_per_sec": 1_000_000,
        "min_chunks_per_sec": 500,
        "description": "Chunking should exceed 1M chars/sec and 500 chunks/sec",
    },
    "embedding": {
        "min_chunks_per_sec": 100,
        "max_batch_latency_ms": 5000,
        "description": "Embedding: 100+ chunks/sec, batch latency under 5s",
    },
    "entity_extraction": {
        "min_chunks_per_sec": 50,
        "min_entities_per_sec": 200,
        "description": "GLiNER entity extraction: 50+ chunks/sec, 200+ entities/sec",
    },
    "nats": {
        "max_publish_latency_ms": 10,
        "min_messages_per_sec": 1000,
        "description": "NATS: sub-10ms publish latency, 1000+ msgs/sec",
    },
    "postgresql": {
        "max_checkpoint_latency_ms": 1000,
        "description": "PostgreSQL checkpoint should complete within 1s",
    },
    "neo4j": {
        "min_writes_per_sec": 100,
        "max_query_latency_ms": 500,
        "description": "Neo4j: 100+ writes/sec, query latency under 500ms",
    },
    "qdrant_write": {
        "min_writes_per_sec": 500,
        "description": "Qdrant vector write: 500+ vectors/sec",
    },
}


def _check_thresholds(result: BenchmarkResult) -> Dict[str, Any]:
    """Check if a benchmark result meets documented thresholds."""
    if result.status != "passed" or result.name not in THRESHOLDS:
        return {}

    thresholds = THRESHOLDS[result.name]
    checks = {}

    for key, threshold_val in thresholds.items():
        if key == "description":
            continue
        if key.startswith("min_"):
            actual = result.metrics.get(key.replace("min_", ""), None)
            if actual is not None:
                checks[key] = actual >= threshold_val
        elif key.startswith("max_"):
            actual = result.metrics.get(key.replace("max_", ""), None)
            if actual is not None:
                checks[key] = actual <= threshold_val

    return checks


def _format_markdown(report: Dict) -> str:
    """Format a benchmark report as Markdown."""
    meta = report["metadata"]
    lines = [
        "# ORACLE Performance Benchmark Report",
        "",
        f"**Date:** {meta['timestamp']}",
        f"**Total Duration:** {meta['total_duration_seconds']:.1f}s",
        f"**Machine:** {meta['system'].get('hostname', 'unknown')} | "
        f"{meta['system'].get('cpu_model', 'unknown')} | "
        f"{meta['system'].get('gpu_model', 'N/A')}",
        "",
        f"**Summary:** {meta['benchmarks_passed']}/{meta['benchmarks_run']} passed, "
        f"{meta['benchmarks_failed']} failed, {meta['benchmarks_skipped']} skipped",
        "",
        "---",
        "",
    ]

    # System info
    sys_info = meta["system"]
    lines.append("## System Information")
    lines.append("")
    for k, v in sys_info.items():
        lines.append(f"- **{k}:** {v}")
    lines.append("")
    lines.append("---")
    lines.append("")

    # Benchmark results
    lines.append("## Benchmark Results")
    lines.append("")
    lines.append("| Benchmark | Status | Duration | Key Metric | Thresholds |")
    lines.append("|-----------|--------|----------|------------|------------|")

    for name, data in report["benchmarks"].items():
        # Pick the most meaningful metric
        key_metric = ""
        metrics = data.get("metrics", {})
        for mk, mv in metrics.items():
            if isinstance(mv, (int, float)) and "per_sec" in mk:
                key_metric = f"{mk}: {mv:.1f}"
                break
        if not key_metric and "duration" in metrics:
            key_metric = f"duration: {metrics['duration']:.3f}s"
            if "count" in metrics:
                key_metric += f" (x{metrics['count']})"

        thresh_status = "pass" if all(data.get("thresholds_met", {}).values()) else "fail"
        if data["status"] == "skipped":
            thresh_status = "n/a"
        elif data["status"] == "failed":
            thresh_status = "n/a"

        lines.append(
            f"| {name} | {data['status']} | {data['duration_seconds']:.2f}s | "
            f"{key_metric} | {thresh_status} |"
        )

    lines.append("")

    # Detailed results
    for name, data in report["benchmarks"].items():
        lines.append(f"### {name}")
        lines.append("")
        lines.append(f"**Status:** {data['status']}")
        lines.append(f"**Duration:** {data['duration_seconds']:.3f}s")
        if data.get("metrics"):
            lines.append("")
            lines.append("Metrics:")
            lines.append("")
            for mk, mv in data["metrics"].items():
                if isinstance(mv, float):
                    lines.append(f"  - {mk}: {mv:.4f}")
                elif isinstance(mv, dict):
                    lines.append(f"  - {mk}: {json.dumps(mv)}")
                else:
                    lines.append(f"  - {mk}: {mv}")
        if data.get("error"):
            lines.append("")
            lines.append(f"**Error:** {data['error']}")
        if data.get("thresholds_met"):
            lines.append("")
            lines.append("Threshold checks:")
            for tk, tv in data["thresholds_met"].items():
                lines.append(f"  - {tk}: {'PASS' if tv else 'FAIL'}")
        lines.append("")

    # Resource usage
    if report.get("resource_usage"):
        lines.append("---")
        lines.append("")
        lines.append("## Resource Usage")
        lines.append("")
        lines.append("| Benchmark | Peak CPU % | Peak RAM MB | Peak GPU % | Disk Read MB | Disk Write MB |")
        lines.append("|-----------|-----------|-------------|------------|--------------|---------------|")
        for bench, delta in report["resource_usage"].items():
            lines.append(
                f"| {bench} | "
                f"{delta.get('peak_cpu_percent', 0):.1f} | "
                f"{delta.get('peak_ram_used_mb', 0):.0f} | "
                f"{delta.get('peak_gpu_utilization', 0):.1f} | "
                f"{delta.get('disk_read_delta_mb', 0):.1f} | "
                f"{delta.get('disk_write_delta_mb', 0):.1f} |"
            )
        lines.append("")

    # Threshold documentation
    lines.append("---")
    lines.append("")
    lines.append("## Threshold Documentation")
    lines.append("")
    lines.append("Thresholds are documented for reference but NOT enforced as hard gates.")
    lines.append("")
    for bench, thresh in report["thresholds"].items():
        desc = thresh.get("description", "No description")
        criteria = [f"{k}={v}" for k, v in thresh.items() if k != "description"]
        lines.append(f"### {bench}")
        lines.append(f"- {desc}")
        if criteria:
            lines.append(f"- Criteria: {', '.join(criteria)}")
        lines.append("")

    return "\n".join(lines)


# =====================================================================
# Benchmark Implementations
# =====================================================================

async def bench_parser(corpus_path: Optional[str] = None) -> BenchmarkResult:
    """Benchmark parser throughput (docs/sec)."""
    from oracle.ingestion.parser_v2 import DocumentParser
    from oracle.ingestion.file_discovery_v2 import FileDiscoveryWorker, FileFilter

    result = BenchmarkResult(name="parser", status="passed")
    monitor = ResourceMonitor()

    # Discover test files
    test_path = Path(corpus_path) if corpus_path else project_root / "oracle" / "test_corpus"
    discoverer = FileDiscoveryWorker(corpus_path=test_path, file_filter=FileFilter.ALL, max_files=50)
    discovered = await discoverer.discover_files()

    if not discovered:
        # Fall back to synthetic benchmark
        return await _bench_parser_synthetic()

    monitor.snapshot()
    parser = DocumentParser(timeout_seconds=60, retry_attempts=0)
    start = time.time()
    parsed = 0
    total_bytes = 0

    for file_info in discovered[:20]:  # Cap at 20 for speed
        try:
            doc = await parser.parse(str(file_info.path))
            parsed += 1
            total_bytes += len(doc.content.encode("utf-8")) if hasattr(doc, 'content') else 0
        except Exception as e:
            result.metrics.setdefault("errors", []).append(str(e))

    elapsed = time.time() - start
    monitor.snapshot()

    result.duration_seconds = elapsed
    result.metrics["total_docs"] = parsed
    result.metrics["total_bytes"] = total_bytes
    result.metrics["docs_per_sec"] = parsed / elapsed if elapsed > 0 else 0
    result.metrics["bytes_per_sec"] = total_bytes / elapsed if elapsed > 0 else 0

    delta = monitor.delta(0, 1)
    result.metrics.update(delta)
    return result


async def _bench_parser_synthetic() -> BenchmarkResult:
    """Synthetic parser benchmark using generated text."""
    from oracle.ingestion.parser_v2 import DocumentParser
    import tempfile

    result = BenchmarkResult(name="parser", status="passed")
    monitor = ResourceMonitor()

    # Generate synthetic test files
    tmpdir = tempfile.mkdtemp()
    test_files = []
    for i in range(20):
        path = os.path.join(tmpdir, f"synthetic_{i}.txt")
        content = "This is benchmark test content. " * 500  # ~15KB each
        with open(path, "w") as f:
            f.write(content)
        test_files.append(path)

    monitor.snapshot()
    parser = DocumentParser(timeout_seconds=60, retry_attempts=0)
    start = time.time()
    parsed = 0
    total_bytes = 0

    for path in test_files:
        try:
            doc = await parser.parse(path)
            parsed += 1
            total_bytes += len(doc.content.encode("utf-8")) if hasattr(doc, 'content') else 0
        except Exception:
            pass

    elapsed = time.time() - start
    monitor.snapshot()

    # Cleanup
    for path in test_files:
        try:
            os.unlink(path)
        except Exception:
            pass

    result.duration_seconds = elapsed
    result.metrics["total_docs"] = parsed
    result.metrics["total_bytes"] = total_bytes
    result.metrics["docs_per_sec"] = parsed / elapsed if elapsed > 0 else 0
    result.metrics["bytes_per_sec"] = total_bytes / elapsed if elapsed > 0 else 0
    result.metrics.update(monitor.delta(0, 1))
    return result


async def bench_chunking() -> BenchmarkResult:
    """Benchmark chunking throughput (chars/sec, chunks/sec)."""
    from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy
    import tempfile

    result = BenchmarkResult(name="chunking", status="passed")
    monitor = ResourceMonitor()

    # Generate synthetic documents of varying sizes
    chunker = SemanticChunker(
        strategy=ChunkingStrategy.SEMANTIC,
        chunk_size=512,
        chunk_overlap=64,
        max_chunks=10000,
    )

    # Create test texts: small, medium, large
    test_texts = []
    for size_name, repeats in [("small", 100), ("medium", 500), ("large", 2000)]:
        text = "The quick brown fox jumps over the lazy dog. " * repeats
        test_texts.append((size_name, text))

    monitor.snapshot()
    start = time.time()
    total_chars = 0
    total_chunks = 0

    for name, text in test_texts:
        chunks = await chunker.chunk(text, document_id=f"synthetic_{name}")
        total_chars += len(text)
        total_chunks += len(chunks)

    elapsed = time.time() - start
    monitor.snapshot()

    result.duration_seconds = elapsed
    result.metrics["total_chars"] = total_chars
    result.metrics["total_chunks"] = total_chunks
    result.metrics["chars_per_sec"] = total_chars / elapsed if elapsed > 0 else 0
    result.metrics["chunks_per_sec"] = total_chunks / elapsed if elapsed > 0 else 0
    result.metrics.update(monitor.delta(0, 1))
    return result


async def bench_embedding() -> BenchmarkResult:
    """Benchmark embedding throughput (chunks/sec, batch latency, Qdrant write)."""
    result = BenchmarkResult(name="embedding", status="passed")
    monitor = ResourceMonitor()

    try:
        from oracle.ingestion.embedding import AsyncEmbeddingPool

        texts = [
            f"This is benchmark test sentence number {i} for embedding throughput measurement." * 10
            for i in range(20)
        ]
        chunks_data = [(t, f"chunk_{i}", {"source": "benchmark"}) for i, t in enumerate(texts)]

        monitor.snapshot()
        pool = AsyncEmbeddingPool(
            max_workers=2,
            worker_config={
                "model_name": "jina-embeddings-v5-text-small",
                "embedding_dim": 1024,
                "batch_size": 8,
                "timeout_seconds": 120,
            },
        )

        start = time.time()
        batch_results = await pool.embed_batch(chunks_data, batch_size=8)
        elapsed = time.time() - start
        monitor.snapshot()

        result.duration_seconds = elapsed
        result.metrics["total_chunks"] = len(batch_results)
        result.metrics["chunks_per_sec"] = len(batch_results) / elapsed if elapsed > 0 else 0
        result.metrics["batch_latency_ms"] = elapsed * 1000
        result.metrics["embedding_dim"] = len(batch_results[0].embedding) if batch_results else 0
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "failed"
        result.error = f"Embedding benchmark failed: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_entity_extraction() -> BenchmarkResult:
    """Benchmark entity extraction throughput (chunks/sec, entities/sec)."""
    result = BenchmarkResult(name="entity_extraction", status="passed")
    monitor = ResourceMonitor()

    try:
        from oracle.ingestion.entity_extraction import AsyncEntityExtractionPool

        chunks_data = [
            (
                f"Elon Musk founded SpaceX in 2002 in Hawthorne, California. "
                f"Tesla Motors was established in 2003 by Martin Eberhard and Marc Tarpenning.",
                f"chunk_{i}",
            )
            for i in range(10)
        ]

        monitor.snapshot()
        pool = AsyncEntityExtractionPool(
            max_workers=1,
            worker_config={
                "model_name": "urchade/gliner_multi-v2.1",
                "batch_size": 4,
                "timeout_seconds": 120,
                "entity_types": ["person", "organization", "location", "event", "date"],
            },
            batch_size=4,
        )

        start = time.time()
        results = await pool.extract_batch(chunks_data, batch_size=4)
        elapsed = time.time() - start
        monitor.snapshot()

        total_entities = sum(len(r.entities) for r in results)

        result.duration_seconds = elapsed
        result.metrics["total_chunks"] = len(results)
        result.metrics["total_entities"] = total_entities
        result.metrics["chunks_per_sec"] = len(results) / elapsed if elapsed > 0 else 0
        result.metrics["entities_per_sec"] = total_entities / elapsed if elapsed > 0 else 0
        result.metrics["batch_latency_ms"] = elapsed * 1000
        result.metrics.update(monitor.delta(0, 1))
    except Exception as e:
        result.status = "failed"
        result.error = f"Entity extraction benchmark failed: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_nats() -> BenchmarkResult:
    """Benchmark NATS publish/consume latency and messages/sec."""
    result = BenchmarkResult(name="nats", status="passed")
    monitor = ResourceMonitor()

    try:
        from oracle.ingestion.nats_bus import OracleNATSBus, NatsConfig, TaskMessage, ResultMessage
        import uuid

        config = NatsConfig(url="nats://localhost:4222")
        bus = OracleNATSBus(cfg=config)

        await bus.connect()

        monitor.snapshot()

        # Publish benchmark
        num_messages = 100
        start = time.time()
        for i in range(num_messages):
            msg = TaskMessage(
                task_id=f"bench-{uuid.uuid4().hex[:8]}",
                task_type="benchmark",
                investigation_id="bench-run",
                payload={"index": i},
            )
            await bus.publish_task(msg)
        publish_elapsed = time.time() - start

        monitor.snapshot()

        await bus.close()

        result.duration_seconds = publish_elapsed
        result.metrics["total_messages"] = num_messages
        result.metrics["publish_latency_ms"] = (publish_elapsed / num_messages) * 1000
        result.metrics["messages_per_sec"] = num_messages / publish_elapsed if publish_elapsed > 0 else 0
        result.metrics["total_time_seconds"] = publish_elapsed
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"NATS not available at localhost:4222: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_postgresql() -> BenchmarkResult:
    """Benchmark PostgreSQL checkpoint latency."""
    result = BenchmarkResult(name="postgresql", status="passed")
    monitor = ResourceMonitor()

    try:
        import asyncpg

        conn = await asyncpg.connect(
            host="localhost",
            port=15432,
            database="oracle",
            user="oracle",
            password="oracle",
        )

        monitor.snapshot()

        # CREATE TABLE IF NOT EXISTS benchmark_data
        await conn.execute("""
            CREATE TABLE IF NOT EXISTS benchmark_data (
                id SERIAL PRIMARY KEY,
                key TEXT NOT NULL,
                value TEXT,
                created_at TIMESTAMPTZ DEFAULT NOW()
            )
        """)

        # Write throughput
        num_writes = 100
        start = time.time()
        for i in range(num_writes):
            await conn.execute(
                "INSERT INTO benchmark_data (key, value) VALUES ($1, $2)",
                f"bench_key_{i}", f"bench_value_{i}",
            )
        write_elapsed = time.time() - start

        # Read latency
        start = time.time()
        rows = await conn.fetch("SELECT * FROM benchmark_data ORDER BY id DESC LIMIT 10")
        read_elapsed = (time.time() - start) * 1000

        # Checkpoint simulation (force WAL flush)
        start = time.time()
        await conn.execute("CHECKPOINT")
        checkpoint_elapsed = (time.time() - start) * 1000

        monitor.snapshot()

        # Cleanup
        await conn.execute("DROP TABLE IF EXISTS benchmark_data")
        await conn.close()

        result.duration_seconds = write_elapsed + read_elapsed / 1000 + checkpoint_elapsed / 1000
        result.metrics["write_throughput_per_sec"] = num_writes / write_elapsed if write_elapsed > 0 else 0
        result.metrics["read_latency_ms"] = read_elapsed
        result.metrics["checkpoint_latency_ms"] = checkpoint_elapsed
        result.metrics["num_writes"] = num_writes
        result.metrics["rows_read"] = len(rows)
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"PostgreSQL not available at localhost:15432: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_neo4j() -> BenchmarkResult:
    """Benchmark Neo4j write throughput and query latency."""
    result = BenchmarkResult(name="neo4j", status="passed")
    monitor = ResourceMonitor()

    try:
        from neo4j import AsyncGraphDatabase

        driver = AsyncGraphDatabase.driver(
            "bolt://localhost:17687",
            auth=("neo4j", "password"),
        )

        async with driver.session() as session:
            # Test connection
            await session.run("RETURN 1")

            monitor.snapshot()

            # Write throughput
            num_writes = 50
            start = time.time()
            for i in range(num_writes):
                await session.run(
                    "CREATE (n:Benchmark {id: $id, name: $name, value: $value})",
                    id=i, name=f"bench_{i}", value=i * 3.14,
                )
            write_elapsed = time.time() - start

            # Query latency
            start = time.time()
            await session.run("MATCH (n:Benchmark) WHERE n.value > $threshold RETURN n LIMIT 10",
                              threshold=10)
            query_elapsed = (time.time() - start) * 1000

            # Cleanup
            await session.run("MATCH (n:Benchmark) DELETE n")
            monitor.snapshot()

        await driver.close()

        result.duration_seconds = write_elapsed + query_elapsed / 1000
        result.metrics["write_throughput_per_sec"] = num_writes / write_elapsed if write_elapsed > 0 else 0
        result.metrics["query_latency_ms"] = query_elapsed
        result.metrics["num_writes"] = num_writes
        result.metrics["write_total_seconds"] = write_elapsed
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"Neo4j not available at bolt://localhost:17687: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_qdrant_write() -> BenchmarkResult:
    """Benchmark Qdrant vector write throughput."""
    result = BenchmarkResult(name="qdrant_write", status="passed")
    monitor = ResourceMonitor()

    try:
        from qdrant_client import QdrantClient
        from qdrant_client.models import (
            Distance, VectorParams, PointStruct,
        )
        import uuid

        client = QdrantClient(url="http://localhost:16333")

        collection = "benchmark_vectors"
        dim = 128

        # Ensure collection
        try:
            client.create_collection(
                collection_name=collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
        except Exception:
            client.delete_collection(collection)
            client.create_collection(
                collection_name=collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

        num_points = 100
        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector=[0.1 * (j + 1) for j in range(dim)],
                payload={"index": i, "benchmark": True},
            )
            for i in range(num_points)
        ]

        monitor.snapshot()

        start = time.time()
        client.upsert(collection_name=collection, points=points)
        elapsed = time.time() - start

        monitor.snapshot()

        # Cleanup
        client.delete_collection(collection)

        result.duration_seconds = elapsed
        result.metrics["total_vectors"] = num_points
        result.metrics["vectors_per_sec"] = num_points / elapsed if elapsed > 0 else 0
        result.metrics["write_latency_ms"] = elapsed * 1000
        result.metrics.update(monitor.delta(0, 1))

    except Exception as e:
        result.status = "skipped"
        result.error = f"Qdrant not available at localhost:16333: {e}"
        result.metrics["error_type"] = type(e).__name__

    return result


async def bench_e2e(corpus_path: Optional[str] = None) -> BenchmarkResult:
    """End-to-end sample corpus ingestion time."""
    result = BenchmarkResult(name="e2e_ingestion", status="passed")
    monitor = ResourceMonitor()

    try:
        from oracle.ingestion.coordinator import IngestionCoordinator, IngestionConfig

        test_path = corpus_path or str(project_root / "oracle" / "test_corpus")
        if not os.path.exists(test_path):
            result.status = "skipped"
            result.error = f"Test corpus not found: {test_path}"
            return result

        config = IngestionConfig(
            discovery_root=test_path,
            embedding_model="jina-embeddings-v5-text-small",
            embedding_dim=1024,
            embedding_batch_size=8,
            entity_extraction_model="urchade/gliner_multi-v2.1",
            entity_extraction_batch_size=4,
            vector_store_url="http://localhost:16333",
            vector_store_collection="benchmark_e2e",
            vector_store_batch_size=50,
            max_workers=2,
            enable_progress=False,
            enable_monitoring=True,
        )

        coordinator = IngestionCoordinator(config)

        monitor.snapshot()
        start = time.time()
        stats = await coordinator.run()
        elapsed = time.time() - start
        monitor.snapshot()

        result.duration_seconds = elapsed
        result.metrics["total_files"] = stats.total_files
        result.metrics["files_parsed"] = stats.files_parsed
        result.metrics["chunks_created"] = stats.chunks_created
        result.metrics["chunks_embedded"] = stats.chunks_embedded
        result.metrics["entities_extracted"] = stats.entities_extracted
        result.metrics["vectors_stored"] = stats.vectors_stored
        result.metrics["files_per_sec"] = stats.files_parsed / elapsed if elapsed > 0 else 0
        result.metrics["chunks_per_sec"] = stats.chunks_embedded / elapsed if elapsed > 0 else 0
        result.metrics.update(monitor.delta(0, 1))

        # Stage-level breakdown
        result.metrics["stage_times"] = {
            "discovery": stats.discovery_time_seconds,
            "parsing": stats.parsing_time_seconds,
            "chunking": stats.chunking_time_seconds,
            "embedding": stats.embedding_time_seconds,
            "entity_extraction": stats.entity_extraction_time_seconds,
            "vector_storage": stats.vector_storage_time_seconds,
        }

    except Exception as e:
        result.status = "failed"
        result.error = f"E2E benchmark failed: {traceback.format_exc()}"
        result.metrics["error_type"] = type(e).__name__

    return result


# =====================================================================
# Main Runner
# =====================================================================

ALL_BENCHMARKS = {
    "parser": bench_parser,
    "chunking": bench_chunking,
    "embedding": bench_embedding,
    "entity_extraction": bench_entity_extraction,
    "nats": bench_nats,
    "postgresql": bench_postgresql,
    "neo4j": bench_neo4j,
    "qdrant_write": bench_qdrant_write,
    "e2e": bench_e2e,
}


def get_system_info() -> Dict[str, Any]:
    """Collect system information for report metadata."""
    info = {
        "hostname": platform.node(),
        "cpu_model": platform.processor(),
        "cpu_count": os.cpu_count() or 0,
        "python_version": platform.python_version(),
        "platform": platform.platform(),
    }

    # GPU info
    try:
        import pynvml
        pynvml.nvmlInit()
        handle = pynvml.nvmlDeviceGetHandleByIndex(0)
        info["gpu_model"] = pynvml.nvmlDeviceGetName(handle)
        mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
        info["gpu_memory_total_mb"] = mem.total // (1024 * 1024)
    except Exception:
        info["gpu_model"] = "N/A"

    return info


async def run_benchmarks(
    bench_names: Optional[List[str]] = None,
    skip_names: Optional[List[str]] = None,
    corpus_path: Optional[str] = None,
) -> List[BenchmarkResult]:
    """Execute the requested benchmarks."""
    if bench_names:
        targets = {k: v for k, v in ALL_BENCHMARKS.items() if k in bench_names}
    else:
        targets = dict(ALL_BENCHMARKS)

    if skip_names:
        for name in skip_names:
            targets.pop(name, None)

    results = []
    for name, func in targets.items():
        try:
            if name == "parser":
                r = await func(corpus_path=corpus_path)
            elif name == "e2e":
                r = await func(corpus_path=corpus_path)
            else:
                r = await func()
            results.append(r)
        except Exception as e:
            results.append(BenchmarkResult(
                name=name,
                status="failed",
                error=traceback.format_exc(),
                metrics={"error_type": type(e).__name__},
            ))

    return results


async def main():
    parser = argparse.ArgumentParser(description="ORACLE Performance Benchmark Harness")
    parser.add_argument("--bench", action="append", help="Run only these benchmarks (can repeat)")
    parser.add_argument("--skip", action="append", help="Skip these benchmarks (can repeat)")
    parser.add_argument("--corpus-path", help="Path to corpus for e2e and parser benchmarks")
    parser.add_argument("--output-dir", default="reports/benchmarks", help="Output directory for reports")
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

    bench_names = args.bench
    skip_names = args.skip
    if bench_names:
        print(f"Running selected benchmarks: {' '.join(bench_names)}")
    elif skip_names:
        remaining = set(ALL_BENCHMARKS.keys()) - set(skip_names)
        print(f"Running all benchmarks except: {' '.join(skip_names)}")
    else:
        print(f"Running all benchmarks ({len(ALL_BENCHMARKS)} total)")

    print()

    overall_start = time.time()
    results = await run_benchmarks(
        bench_names=bench_names,
        skip_names=skip_names,
        corpus_path=args.corpus_path,
    )
    total_duration = time.time() - overall_start

    # Build resource deltas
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

    # Generate reports
    report_gen = ReportGenerator(Path(args.output_dir))
    report_path = report_gen.generate(results, resource_deltas, system_info, total_duration)

    # Print summary
    print("=" * 70)
    print("BENCHMARK SUMMARY")
    print("=" * 70)
    for r in results:
        status_icon = {"passed": "[PASS]", "failed": "[FAIL]", "skipped": "[SKIP]"}.get(r.status, "[???]")
        key_metric = ""
        for mk, mv in r.metrics.items():
            if isinstance(mv, (int, float)) and "per_sec" in mk:
                key_metric = f" | {mk}={mv:.1f}"
                break
        print(f"  {status_icon} {r.name:25s} {r.duration_seconds:8.3f}s{key_metric}")
    print("=" * 70)
    print(f"Total duration: {total_duration:.1f}s")
    print(f"Report written to: {report_path}")
    print()

    return results


if __name__ == "__main__":
    asyncio.run(main())
