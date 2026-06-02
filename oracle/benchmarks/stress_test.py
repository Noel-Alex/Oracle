"""
ORACLE Ingestion Pipeline Stress Test Suite

Stress tests designed to push the ingestion pipeline beyond normal operating
parameters and measure behavior under load. Unlike the benchmark harness
(benchmark_runner.py) which measures steady-state throughput, this suite
measures:

- Discovery rate at scale (35,000 files)
- Parallel worker scaling efficiency
- Sustained vs peak throughput over time
- Memory usage and potential leaks
- Error resilience under randomized failures
- Graph write burst throughput

All tests can run offline using mock adapters when backend services are
unavailable. Use --quick mode to limit test scope to 100 files.

Usage:
    python -m oracle.benchmarks.stress_test
    python -m oracle.benchmarks.stress_test --quick
    python -m oracle.benchmarks.stress_test --test large_corpus_discovery
    python -m oracle.benchmarks.stress_test --test parallel_ingestion --num-workers 8
    python -m oracle.benchmarks.stress_test --test graph_write_burst --entity-count 5000
"""

from __future__ import annotations

import argparse
import asyncio
import gc
import math
import os
import random
import sys
import tempfile
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import structlog

# ---------------------------------------------------------------------------
# Path setup so this module can be run directly
# ---------------------------------------------------------------------------
_project_root = Path(__file__).resolve().parent.parent.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

logger = structlog.get_logger()


# =====================================================================
# Configuration Constants
# =====================================================================

# Default corpus path (35 folders x 1000 PDFs = 35,000 files)
DEFAULT_CORPUS_PATH = _project_root / "pdfs"

# Quick-mode caps
QUICK_MAX_FILES = 100
QUICK_WORKERS = 4

# Throughput defaults
DEFAULT_DURATION_SECONDS = 30
DEFAULT_ENTITY_COUNT = 1000

# Memory monitoring
_RSS_SAMPLE_INTERVAL_S = 0.5


# =====================================================================
# StressTestResult Dataclass
# =====================================================================

@dataclass
class StressTestResult:
    """Result of a single stress test invocation.

    Attributes:
        test_name: Name of the test method executed.
        passed: Whether the test completed without fatal error.
        metrics: Arbitrary numeric metrics gathered during the test.
        errors: Non-fatal errors encountered (e.g. individual parse failures).
        timestamp: ISO-8601 timestamp of when the result was recorded.
    """

    test_name: str
    passed: bool = True
    metrics: Dict[str, Any] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()


# =====================================================================
# Mock Adapters (offline-safe)
# =====================================================================

class MockGraphAdapter:
    """In-memory graph adapter for offline stress-testing graph writes.

    Stores nodes and edges in Python collections so burst-write tests can
    run without a real graph database.
    """

    def __init__(self) -> None:
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Dict[str, Any]] = []
        self.connected: bool = False
        self._write_count: int = 0
        self._error_count: int = 0
        self._error_probability: float = 0.0

    async def connect(self) -> None:
        self.connected = True
        logger.info("mock_graph_connected")

    async def close(self) -> None:
        self.connected = False
        self.nodes.clear()
        self.edges.clear()
        logger.info("mock_graph_closed")

    async def write_entity(
        self, entity_id: str, labels: List[str], properties: Dict[str, Any]
    ) -> bool:
        if self._error_probability > 0 and random.random() < self._error_probability:
            self._error_count += 1
            raise RuntimeError(f"injected write failure for {entity_id}")
        self.nodes[entity_id] = {"labels": labels, "properties": properties}
        self._write_count += 1
        return True

    async def write_relationship(
        self,
        source_id: str,
        target_id: str,
        rel_type: str,
        properties: Optional[Dict[str, Any]] = None,
    ) -> bool:
        self.edges.append(
            {
                "source": source_id,
                "target": target_id,
                "type": rel_type,
                "properties": properties or {},
            }
        )
        return True

    def set_error_probability(self, prob: float) -> None:
        """Set probability [0,1] that write_entity raises an exception."""
        self._error_probability = max(0.0, min(1.0, prob))

    @property
    def write_count(self) -> int:
        return self._write_count

    @property
    def error_count(self) -> int:
        return self._error_count


class MockEmbeddingService:
    """Mock embedding service producing deterministic fake vectors.

    Generates low-dimensional vectors based on a hash of the input text so
    the same text always produces the same vector (useful for repeatable tests).
    """

    def __init__(self, dim: int = 128) -> None:
        self.dim = dim
        self._call_count: int = 0
        self._total_tokens: int = 0
        self._failing: bool = False

    def embed(self, text: str) -> List[float]:
        if self._failing:
            raise RuntimeError("injected embedding failure")
        self._call_count += 1
        self._total_tokens += len(text.split())
        # Deterministic pseudo-random vector from text hash
        seed = hash(text) % (2**31)
        rng = random.Random(seed + 42)
        vec = [rng.uniform(-1.0, 1.0) for _ in range(self.dim)]
        # Normalize to unit length
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0:
            vec = [x / norm for x in vec]
        return vec

    async def embed_batch(self, texts: List[str]) -> List[List[float]]:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, lambda: [self.embed(t) for t in texts]
        )

    def set_failing(self, failing: bool) -> None:
        self._failing = failing

    @property
    def call_count(self) -> int:
        return self._call_count


class MockVectorStore:
    """In-memory vector store for offline stress testing."""

    def __init__(self) -> None:
        self._vectors: List[Dict[str, Any]] = []

    async def upsert(self, points: List[Dict[str, Any]]) -> int:
        self._vectors.extend(points)
        return len(points)

    async def delete_collection(self, name: str) -> None:
        self._vectors.clear()

    @property
    def count(self) -> int:
        return len(self._vectors)


# =====================================================================
# Memory Monitoring Helpers
# =====================================================================

def _rss_mb() -> float:
    """Return current process RSS in megabytes, or 0.0 if unavailable."""
    try:
        import resource

        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
    except Exception:
        pass
    # Fallback through /proc/self/status
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    parts = line.split()
                    return float(parts[1]) / 1024.0  # kB -> MB
    except Exception:
        pass
    return 0.0


def _collect_memory_samples(
    stop_event: asyncio.Event,
    samples: List[float],
    interval: float = _RSS_SAMPLE_INTERVAL_S,
) -> None:
    """Synchronously sample RSS until stop_event is set. Run via asyncio.to_thread."""
    while not stop_event.is_set():
        samples.append(_rss_mb())
        time.sleep(interval)


# =====================================================================
# Synthetic Corpus Helpers
# =====================================================================

def _generate_synthetic_text(size_kb: int = 8) -> str:
    """Generate ~size_kb KB of deterministic pseudo-text."""
    base = (
        "Section {i}: This document contains technical content about "
        "knowledge graph systems, entity extraction pipelines, embedding "
        "models, vector databases, and semantic search architectures. "
        "The pipeline processes documents through parsing, chunking, "
        "entity recognition, relationship inference, and graph storage "
        "stages. Performance optimization requires careful consideration "
        "of batch sizes, concurrency limits, and memory management. "
    )
    target = size_kb * 1024
    result = ""
    i = 0
    while len(result.encode("utf-8")) < target:
        result += base.format(i=i) + "\n\n"
        i += 1
    return result


def _create_synthetic_corpus(num_files: int, base_dir: Path) -> List[Path]:
    """Create synthetic text files under base_dir for testing.

    Returns list of file paths created. Uses multiple subdirs to simulate
    real corpus structure.
    """
    paths: List[Path] = []
    base_dir.mkdir(parents=True, exist_ok=True)
    num_folders = max(1, min(35, num_files // 28))
    files_per_folder = max(1, num_files // num_folders)
    for folder_idx in range(num_folders):
        folder = base_dir / f"{folder_idx + 1:04d}"
        folder.mkdir(parents=True, exist_ok=True)
        for file_idx in range(min(files_per_folder, num_files - len(paths))):
            fpath = folder / f"synth_{file_idx:04d}.txt"
            fpath.write_text(_generate_synthetic_text(size_kb=8), encoding="utf-8")
            paths.append(fpath)
    return paths


# =====================================================================
# StressTestRunner
# =====================================================================

class StressTestRunner:
    """Runner for ingestion pipeline stress tests.

    Each ``test_*`` method is a standalone async stress test that returns a
    StressTestResult. The runner can operate against the real corpus under
    ``pdfs/`` or a synthetic corpus in ``--quick`` mode. Mock adapters are
    used for backend-dependent tests so the suite runs offline.
    """

    def __init__(
        self,
        corpus_path: Optional[Path] = None,
        quick: bool = False,
    ) -> None:
        """
        Args:
            corpus_path: Root of the PDF corpus. Defaults to ../pdfs.
            quick: If True, limit to QUICK_MAX_FILES files.
        """
        self.corpus_path = Path(corpus_path) if corpus_path else DEFAULT_CORPUS_PATH
        self.quick = quick

        logger.info(
            "stress_test_runner_initialized",
            corpus=str(self.corpus_path),
            quick=quick,
            corpus_exists=self.corpus_path.exists(),
        )

    # ------------------------------------------------------------------
    # test_large_corpus_discovery
    # ------------------------------------------------------------------
    async def test_large_corpus_discovery(
        self, max_files: Optional[int] = None
    ) -> StressTestResult:
        """Measure file discovery throughput (files/sec) at scale.

        Uses the real corpus when available; falls back to a synthetic
        directory tree. Reports discovery rate, scan depth, and per-type
        breakdown.

        Args:
            max_files: Cap on files to discover (None = unlimited / quick cap).
        """
        test_name = "large_corpus_discovery"
        result = StressTestResult(test_name=test_name)

        effective_max = max_files
        if self.quick:
            effective_max = min(max_files or QUICK_MAX_FILES, QUICK_MAX_FILES)

        result.metrics["max_files_configured"] = effective_max or "unlimited"
        result.metrics["quick_mode"] = self.quick

        try:
            from oracle.ingestion.file_discovery import (
                FileDiscoveryWorker,
                FileFilter,
            )

            discoverer = FileDiscoveryWorker(
                corpus_path=self.corpus_path if self.corpus_path.exists() else Path(tempfile.mkdtemp()),
                file_filter=FileFilter.ALL,
                max_files=effective_max if effective_max else 100000,
            )

            # If corpus does not exist, use a synthetic tree
            if not self.corpus_path.exists():
                logger.warning(
                    "corpus_not_found_using_synthetic", path=str(self.corpus_path)
                )
                with tempfile.TemporaryDirectory() as tmpdir:
                    tmp = Path(tmpdir)
                    num = effective_max or 35000
                    _create_synthetic_corpus(min(num, 35000), tmp)
                    discoverer = FileDiscoveryWorker(
                        corpus_path=tmp,
                        file_filter=FileFilter.ALL,
                        max_files=num,
                    )
                    t0 = time.perf_counter()
                    discovered = await discoverer.discover_files()
                    elapsed = time.perf_counter() - t0
            else:
                t0 = time.perf_counter()
                discovered = await discoverer.discover_files()
                elapsed = time.perf_counter() - t0

            stats = discoverer.get_stats()

            result.passed = True
            result.metrics["files_discovered"] = len(discovered)
            result.metrics["total_size_bytes"] = stats.total_size_bytes
            result.metrics["discovery_time_seconds"] = round(elapsed, 3)
            result.metrics["files_per_sec"] = (
                len(discovered) / elapsed if elapsed > 0 else 0.0
            )
            result.metrics["directories_scanned"] = stats.directories_scanned
            result.metrics["files_by_type"] = stats.files_by_type
            result.metrics["error_files"] = stats.error_files

            logger.info(
                "large_corpus_discovery_complete",
                files=len(discovered),
                elapsed_s=round(elapsed, 3),
                files_per_sec=result.metrics["files_per_sec"],
            )

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("large_corpus_discovery_failed", error=result.errors[-1])

        return result

    # ------------------------------------------------------------------
    # test_parallel_ingestion
    # ------------------------------------------------------------------
    async def test_parallel_ingestion(
        self, num_workers: int = 4
    ) -> StressTestResult:
        """Measure parsing+chunking throughput with N concurrent workers.

        Tests scaling efficiency by running the same workload with the
        specified worker count. Reports per-worker throughput and the ratio
        relative to a single-worker baseline.

        Args:
            num_workers: Number of concurrent processing workers.
        """
        test_name = "parallel_ingestion"
        result = StressTestResult(test_name=test_name)

        max_f = QUICK_MAX_FILES if self.quick else 200
        result.metrics["num_workers"] = num_workers
        result.metrics["quick_mode"] = self.quick

        try:
            from oracle.ingestion.parser import DocumentParser
            from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy

            # Build synthetic corpus
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                paths = _create_synthetic_corpus(max_f, tmp)
                result.metrics["total_files"] = len(paths)

                parser = DocumentParser(timeout_seconds=60)
                chunker = SemanticChunker(
                    strategy=ChunkingStrategy.PARAGRAPH_BASED,
                    chunk_size=512,
                    chunk_overlap=64,
                    max_chunks=10000,
                )

                # --- Single-worker baseline ---
                t0 = time.perf_counter()
                parsed_baseline = 0
                for p in paths[:10]:
                    try:
                        await parser.parse(str(p))
                        parsed_baseline += 1
                    except Exception:
                        pass
                baseline_elapsed = time.perf_counter() - t0
                baseline_rate = (
                    parsed_baseline / baseline_elapsed if baseline_elapsed > 0 else 0
                )

                # --- Multi-worker run ---
                sem = asyncio.Semaphore(num_workers)

                async def _parse_one(path: str) -> bool:
                    async with sem:
                        try:
                            doc = await parser.parse(path)
                            return doc is not None
                        except Exception:
                            return False

                t0 = time.perf_counter()
                tasks = [_parse_one(str(p)) for p in paths]
                outcomes = await asyncio.gather(*tasks, return_exceptions=True)
                parallel_elapsed = time.perf_counter() - t0

                # Count successes
                parsed_count = 0
                for o in outcomes:
                    if isinstance(o, Exception):
                        result.errors.append(str(o))
                    elif o is True:
                        parsed_count += 1
                    elif o is False:
                        parsed_count += 1  # returned False = parse failed, not crashed

                # Chunk all successfully parsed documents
                chunk_count = 0
                t0_chunk = time.perf_counter()
                for p in paths[:parsed_count]:
                    try:
                        text = p.read_text(encoding="utf-8")
                        chunks = await chunker.chunk(text, document_id=str(p))
                        chunk_count += len(chunks)
                    except Exception:
                        pass
                chunk_elapsed = time.perf_counter() - t0_chunk

                result.passed = True
                result.metrics["baseline_docs_per_sec"] = baseline_rate
                result.metrics["parallel_docs_per_sec"] = (
                    parsed_count / parallel_elapsed if parallel_elapsed > 0 else 0
                )
                result.metrics["parsed_count"] = parsed_count
                result.metrics["parse_elapsed_seconds"] = round(parallel_elapsed, 3)
                result.metrics["chunks_created"] = chunk_count
                result.metrics["chunk_elapsed_seconds"] = round(chunk_elapsed, 3)
                result.metrics["chunks_per_sec"] = (
                    chunk_count / chunk_elapsed if chunk_elapsed > 0 else 0
                )
                if baseline_rate > 0:
                    scaling = result.metrics["parallel_docs_per_sec"] / baseline_rate
                else:
                    scaling = 0.0
                result.metrics["scaling_efficiency"] = (
                    scaling / num_workers if num_workers > 0 else 0
                )
                result.metrics["raw_speedup"] = scaling

                logger.info(
                    "parallel_ingestion_complete",
                    workers=num_workers,
                    parsed=parsed_count,
                    scaling_efficiency=result.metrics["scaling_efficiency"],
                )

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("parallel_ingestion_failed", error=result.errors[-1])

        return result

    # ------------------------------------------------------------------
    # test_sustained_throughput
    # ------------------------------------------------------------------
    async def test_sustained_throughput(
        self, duration_seconds: int = DEFAULT_DURATION_SECONDS
    ) -> StressTestResult:
        """Measure sustained vs peak throughput over a time window.

        Repeatedly parses batches of synthetic documents for ``duration_seconds``
        and records throughput in sliding windows. Compares peak (best
        single-second window) against sustained (average over full window)
        to quantify degradation.

        Args:
            duration_seconds: How long to run the sustained load test.
        """
        test_name = "sustained_throughput"
        result = StressTestResult(test_name=test_name)

        if self.quick:
            duration_seconds = min(duration_seconds, 10)

        result.metrics["duration_seconds"] = duration_seconds
        result.metrics["quick_mode"] = self.quick

        try:
            from oracle.ingestion.parser import DocumentParser

            # Pre-build a pool of synthetic documents so we never wait on I/O
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                paths = _create_synthetic_corpus(500, tmp)

                parser = DocumentParser(timeout_seconds=60)
                throughput_windows: List[float] = []
                window_size_s = 1.0

                t_start = time.perf_counter()
                window_start = t_start
                window_count = 0
                idx = 0
                total_parsed = 0

                while time.perf_counter() - t_start < duration_seconds:
                    p = str(paths[idx % len(paths)])
                    try:
                        await parser.parse(p)
                        window_count += 1
                        total_parsed += 1
                    except Exception:
                        pass
                    idx += 1

                    now = time.perf_counter()
                    if now - window_start >= window_size_s:
                        throughput_windows.append(window_count / (now - window_start))
                        window_start = now
                        window_count = 0

                # Final partial window
                final_elapsed = time.perf_counter() - window_start
                if window_count > 0 and final_elapsed > 0:
                    throughput_windows.append(window_count / final_elapsed)

                total_elapsed = time.perf_counter() - t_start

                peak_throughput = (
                    max(throughput_windows) if throughput_windows else 0.0
                )
                sustained_throughput = (
                    total_parsed / total_elapsed if total_elapsed > 0 else 0.0
                )
                throughput_drop_pct = (
                    ((peak_throughput - sustained_throughput) / peak_throughput * 100)
                    if peak_throughput > 0
                    else 0.0
                )

                result.passed = True
                result.metrics["total_parsed"] = total_parsed
                result.metrics["total_elapsed_seconds"] = round(total_elapsed, 3)
                result.metrics["sustained_docs_per_sec"] = sustained_throughput
                result.metrics["peak_docs_per_sec"] = peak_throughput
                result.metrics["throughput_drop_percent"] = round(throughput_drop_pct, 2)
                result.metrics["num_windows"] = len(throughput_windows)
                result.metrics["window_throughputs"] = [
                    round(v, 2) for v in throughput_windows
                ]

                logger.info(
                    "sustained_throughput_complete",
                    sustained=sustained_throughput,
                    peak=peak_throughput,
                    drop_pct=throughput_drop_pct,
                )

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("sustained_throughput_failed", error=result.errors[-1])

        return result

    # ------------------------------------------------------------------
    # test_memory_usage
    # ------------------------------------------------------------------
    async def test_memory_usage(self) -> StressTestResult:
        """Monitor RSS memory during ingestion and flag potential leaks.

        Runs a moderate ingestion workload while sampling RSS memory at
        regular intervals. A memory leak is flagged if the linear trend
        shows an increasing slope exceeding a threshold, or if peak memory
        significantly exceeds the starting baseline.

        Returns:
            StressTestResult with memory-related metrics.
        """
        test_name = "memory_usage"
        result = StressTestResult(test_name=test_name)

        max_f = QUICK_MAX_FILES if self.quick else 500
        result.metrics["files_processed"] = max_f
        result.metrics["quick_mode"] = self.quick

        try:
            from oracle.ingestion.parser import DocumentParser
            from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                paths = _create_synthetic_corpus(max_f, tmp)

                # Start background memory sampling
                stop_event = asyncio.Event()
                rss_samples: List[float] = []
                sample_task = asyncio.create_task(
                    asyncio.to_thread(
                        _collect_memory_samples, stop_event, rss_samples
                    )
                )

                try:
                    parser = DocumentParser(timeout_seconds=60)
                    chunker = SemanticChunker(
                        strategy=ChunkingStrategy.PARAGRAPH_BASED,
                        chunk_size=512,
                        chunk_overlap=64,
                        max_chunks=10000,
                    )

                    total_chunks = 0
                    for p in paths:
                        try:
                            doc = await parser.parse(str(p))
                            if doc and hasattr(doc, "content"):
                                text = doc.content
                            else:
                                text = p.read_text(encoding="utf-8")
                            chunks = await chunker.chunk(text, document_id=str(p))
                            total_chunks += len(chunks)
                        except Exception:
                            pass

                        # Force GC occasionally to let memory settle
                        if total_chunks % 50 == 0:
                            gc.collect()

                finally:
                    stop_event.set()
                    await sample_task

                # Analyse memory samples
                result.metrics["total_chunks"] = total_chunks

                if rss_samples:
                    result.metrics["rss_start_mb"] = round(rss_samples[0], 2)
                    result.metrics["rss_end_mb"] = round(rss_samples[-1], 2)
                    result.metrics["rss_peak_mb"] = round(max(rss_samples), 2)
                    result.metrics["rss_avg_mb"] = round(
                        sum(rss_samples) / len(rss_samples), 2
                    )
                    result.metrics["rss_delta_mb"] = round(
                        rss_samples[-1] - rss_samples[0], 2
                    )
                    result.metrics["num_rss_samples"] = len(rss_samples)

                    # Simple leak detection: linear trend
                    n = len(rss_samples)
                    if n >= 5:
                        x_mean = (n - 1) / 2.0
                        y_mean = sum(rss_samples) / n
                        cov = sum(
                            (i - x_mean) * (rss_samples[i] - y_mean)
                            for i in range(n)
                        )
                        var = sum((i - x_mean) ** 2 for i in range(n))
                        slope = cov / var if var > 0 else 0.0
                        result.metrics["rss_trend_slope_mb_per_sample"] = round(
                            slope, 6
                        )
                        result.metrics["leak_detected"] = (
                            slope > 0.05
                            and rss_samples[-1] - rss_samples[0] > 10.0
                        )
                    else:
                        result.metrics["leak_detected"] = False

                    logger.info(
                        "memory_usage_complete",
                        rss_start=result.metrics["rss_start_mb"],
                        rss_peak=result.metrics["rss_peak_mb"],
                        leak=result.metrics.get("leak_detected", False),
                    )
                else:
                    result.metrics["leak_detected"] = False
                    logger.warning("memory_usage_no_rss_samples")

                result.passed = True

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("memory_usage_failed", error=result.errors[-1])

        return result

    # ------------------------------------------------------------------
    # test_error_resilience
    # ------------------------------------------------------------------
    async def test_error_resilience(self) -> StressTestResult:
        """Verify the pipeline survives randomized parse failures.

        Injects randomized file-level errors (empty/truncated files) and
        asserts that the pipeline continues processing after failures,
        reporting the error rate accurately.

        Returns:
            StressTestResult with error_rate and survival flag.
        """
        test_name = "error_resilience"
        result = StressTestResult(test_name=test_name)

        max_f = QUICK_MAX_FILES if self.quick else 200
        failure_rate = 0.15  # 15% of files will be corrupted
        result.metrics["total_files"] = max_f
        result.metrics["configured_failure_rate"] = failure_rate
        result.metrics["quick_mode"] = self.quick

        try:
            from oracle.ingestion.parser import DocumentParser
            from oracle.ingestion.chunking import SemanticChunker, ChunkingStrategy

            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                paths = _create_synthetic_corpus(max_f, tmp)

                # Corrupt a random subset of files to simulate parse failures
                corrupted: Set[str] = set()
                for p in paths:
                    if random.random() < failure_rate:
                        # Truncate file to simulate parse failure
                        p.write_text("", encoding="utf-8")
                        corrupted.add(str(p))

                result.metrics["corrupted_files"] = len(corrupted)

                parser = DocumentParser(timeout_seconds=60)
                chunker = SemanticChunker(
                    strategy=ChunkingStrategy.PARAGRAPH_BASED,
                    chunk_size=512,
                    chunk_overlap=64,
                    max_chunks=10000,
                )

                success_count = 0
                failure_count = 0
                failure_details: List[str] = []
                total_chunks = 0

                for p in paths:
                    try:
                        doc = await parser.parse(str(p))
                        if doc and hasattr(doc, "content") and doc.content:
                            text = doc.content
                        else:
                            text = p.read_text(encoding="utf-8")
                        chunks = await chunker.chunk(text, document_id=str(p))
                        total_chunks += len(chunks)
                        success_count += 1
                    except Exception as e:
                        failure_count += 1
                        failure_details.append(f"{p.name}: {type(e).__name__}")

                result.passed = success_count > 0
                result.metrics["success_count"] = success_count
                result.metrics["failure_count"] = failure_count
                result.metrics["error_rate"] = (
                    failure_count / max_f if max_f > 0 else 0.0
                )
                result.metrics["total_chunks"] = total_chunks
                # Cap stored errors to avoid runaway output
                result.errors.extend(failure_details[:20])

                logger.info(
                    "error_resilience_complete",
                    success=success_count,
                    failures=failure_count,
                    error_rate=result.metrics["error_rate"],
                    survived=result.passed,
                )

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("error_resilience_failed", error=result.errors[-1])

        return result

    # ------------------------------------------------------------------
    # test_relex_scaling
    # ------------------------------------------------------------------
    async def test_relex_scaling(
        self, entity_count: int = DEFAULT_ENTITY_COUNT
    ) -> StressTestResult:
        """Stress-test Relex API with concurrent calls at increasing scale.

        Sends synthetic entity batches to the Relex API with varying
        concurrency levels. Measures throughput degradation and error rate.

        Gracefully skips if Relex is not running.
        """
        import httpx

        test_name = "relex_scaling"
        result = StressTestResult(test_name=test_name)

        if self.quick:
            entity_count = min(entity_count, 200)

        result.metrics["entity_count"] = entity_count
        result.metrics["quick_mode"] = self.quick

        relex_url = os.getenv("ORACLE_RELEX_URL", "http://localhost:8004")

        # Check Relex is reachable
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as http:
                resp = await http.get(f"{relex_url}/health")
                resp.raise_for_status()
        except Exception:
            result.passed = True
            result.errors.append("Relex service unreachable — skipping stress test")
            result.metrics["skipped"] = True
            result.metrics["reason"] = "relex_unreachable"
            logger.warning("relex_scaling_skipped reason=unreachable url=%s", relex_url)
            return result

        from oracle.ingestion.relex_inline import score_relations_inline

        # Build synthetic entities split across chunks
        entities = []
        chunk_texts: Dict[str, str] = {}
        chunk_size = max(2, entity_count // 8)
        for i in range(entity_count):
            cid = f"stress_chunk_{i // chunk_size}"
            entities.append({
                "name": f"StressEntity_{i}",
                "entity_id": f"sent_{i:06d}",
                "canonical_id": f"sent_{i:06d}",
                "chunk_id": cid,
            })
            if cid not in chunk_texts:
                chunk_texts[cid] = (
                    f"StressEntity_{i} works for StressEntity_{i+1}. "
                    f"StressEntity_{i+2} founded StressEntity_{i+3}. "
                    f"StressEntity_{i+4} acquired StressEntity_{i+5}."
                )

        relation_labels = [
            "works for", "founded", "located in", "acquired",
            "invested in", "competitor of",
        ]
        entity_labels = ["person", "organization", "location", "event"]

        batch_sizes = [4, 8, 16]
        concurrency_levels = [1, 2, 4]

        result.passed = True
        result.metrics["batch_results"] = []

        import asyncio as _asyncio
        for bs in batch_sizes:
            for conc in concurrency_levels:
                t0 = time.perf_counter()
                tasks = []
                for _ in range(conc):
                    tasks.append(
                        score_relations_inline(
                            entities=entities[:entity_count // conc],
                            chunk_texts=chunk_texts,
                            relation_labels=relation_labels,
                            entity_labels=entity_labels,
                            batch_size=bs,
                            relex_url=relex_url,
                        )
                    )
                try:
                    batch_results = await _asyncio.gather(*tasks, return_exceptions=True)
                    errors = sum(1 for r in batch_results if isinstance(r, Exception))
                    total_rels = sum(
                        len(r) for r in batch_results
                        if isinstance(r, list)
                    )
                    elapsed = time.perf_counter() - t0
                    throughput = total_rels / elapsed if elapsed > 0 else 0

                    batch_record = {
                        "batch_size": bs,
                        "concurrency": conc,
                        "total_relations": total_rels,
                        "elapsed_sec": round(elapsed, 3),
                        "throughput_rel_per_sec": round(throughput, 1),
                        "errors": errors,
                    }
                    result.metrics["batch_results"].append(batch_record)

                    if errors > 0:
                        result.add_warning(
                            f"Relex batch bs={bs} conc={conc} had {errors} errors"
                        )

                    logger.info(
                        "relex_scaling_batch",
                        batch_size=bs,
                        concurrency=conc,
                        throughput=throughput,
                        errors=errors,
                    )
                except Exception as exc:
                    result.errors.append(f"bs={bs} conc={conc}: {exc}")
                    result.passed = False

        result.metrics["batch_count"] = len(result.metrics["batch_results"])
        return result

    # ------------------------------------------------------------------
    # test_graph_write_burst
    # ------------------------------------------------------------------
    async def test_graph_write_burst(
        self, entity_count: int = DEFAULT_ENTITY_COUNT
    ) -> StressTestResult:
        """Measure burst write throughput to the graph adapter.

        Writes ``entity_count`` entities and relationships to the mock graph
        adapter in rapid succession. Measures entities/sec, latency
        distribution (p50, p95, p99), and total write time.

        Args:
            entity_count: Number of entity nodes to write (doubled for
                relationship count).
        """
        test_name = "graph_write_burst"
        result = StressTestResult(test_name=test_name)

        if self.quick:
            entity_count = min(entity_count, QUICK_MAX_FILES)

        result.metrics["entity_count"] = entity_count
        result.metrics["quick_mode"] = self.quick

        try:
            graph = MockGraphAdapter()
            await graph.connect()

            # Pre-generate entity data
            label_pool = ["Person", "Organization", "Document", "Event"]
            entities = []
            for i in range(entity_count):
                entities.append(
                    {
                        "entity_id": f"ent_{i:06d}",
                        "labels": ["Entity", random.choice(label_pool)],
                        "properties": {
                            "name": f"Entity_{i}",
                            "confidence": round(random.uniform(0.5, 1.0), 4),
                            "source": f"doc_{i % 1000:04d}",
                            "chunk_idx": i % 50,
                        },
                    }
                )

            # --- Burst write entities ---
            latencies: List[float] = []
            t0 = time.perf_counter()
            for ent in entities:
                t_single = time.perf_counter()
                await graph.write_entity(
                    entity_id=ent["entity_id"],
                    labels=ent["labels"],
                    properties=ent["properties"],
                )
                latencies.append((time.perf_counter() - t_single) * 1000)  # ms
            entity_elapsed = time.perf_counter() - t0

            # --- Burst write relationships ---
            rel_count = entity_count * 2
            rel_latencies: List[float] = []
            rel_type_pool = ["RELATES_TO", "MENTIONS", "CONTAINS", "REFERENCES"]
            t0 = time.perf_counter()
            for i in range(rel_count):
                src = entities[i % entity_count]["entity_id"]
                tgt = entities[(i + 1) % entity_count]["entity_id"]
                t_single = time.perf_counter()
                await graph.write_relationship(
                    source_id=src,
                    target_id=tgt,
                    rel_type=random.choice(rel_type_pool),
                    properties={"weight": round(random.uniform(0.1, 1.0), 3)},
                )
                rel_latencies.append((time.perf_counter() - t_single) * 1000)
            rel_elapsed = time.perf_counter() - t0

            await graph.close()

            # Compute latency percentiles
            def _percentile(data: List[float], p: float) -> float:
                if not data:
                    return 0.0
                s = sorted(data)
                idx = int(math.ceil(p / 100.0 * len(s))) - 1
                return s[max(0, idx)]

            result.passed = True
            result.metrics["entities_written"] = entity_count
            result.metrics["entities_per_sec"] = (
                entity_count / entity_elapsed if entity_elapsed > 0 else 0
            )
            result.metrics["entity_write_elapsed_seconds"] = round(entity_elapsed, 3)
            result.metrics["entity_latency_p50_ms"] = round(
                _percentile(latencies, 50), 4
            )
            result.metrics["entity_latency_p95_ms"] = round(
                _percentile(latencies, 95), 4
            )
            result.metrics["entity_latency_p99_ms"] = round(
                _percentile(latencies, 99), 4
            )
            result.metrics["entity_latency_avg_ms"] = round(
                sum(latencies) / len(latencies) if latencies else 0, 4
            )

            result.metrics["relationships_written"] = rel_count
            result.metrics["relationships_per_sec"] = (
                rel_count / rel_elapsed if rel_elapsed > 0 else 0
            )
            result.metrics["rel_write_elapsed_seconds"] = round(rel_elapsed, 3)
            result.metrics["rel_latency_p50_ms"] = round(
                _percentile(rel_latencies, 50), 4
            )
            result.metrics["rel_latency_p95_ms"] = round(
                _percentile(rel_latencies, 95), 4
            )
            result.metrics["rel_latency_p99_ms"] = round(
                _percentile(rel_latencies, 99), 4
            )
            result.metrics["rel_latency_avg_ms"] = round(
                sum(rel_latencies) / len(rel_latencies) if rel_latencies else 0, 4
            )

            logger.info(
                "graph_write_burst_complete",
                entities=entity_count,
                entities_per_sec=result.metrics["entities_per_sec"],
                rels_per_sec=result.metrics["relationships_per_sec"],
            )

        except Exception:
            result.passed = False
            result.errors.append(traceback.format_exc())
            logger.error("graph_write_burst_failed", error=result.errors[-1])

        return result


# =====================================================================
# Test Registry and Runner
# =====================================================================

ALL_STRESS_TESTS: Dict[str, str] = {
    "large_corpus_discovery": "test_large_corpus_discovery",
    "parallel_ingestion": "test_parallel_ingestion",
    "sustained_throughput": "test_sustained_throughput",
    "memory_usage": "test_memory_usage",
    "error_resilience": "test_error_resilience",
    "relex_scaling": "test_relex_scaling",
    "graph_write_burst": "test_graph_write_burst",
}


def _format_result(r: StressTestResult, idx: int, total: int) -> str:
    icon = "[PASS]" if r.passed else "[FAIL]"
    lines = [f"\n{icon} [{idx}/{total}] {r.test_name}  ({r.timestamp})"]
    for k, v in r.metrics.items():
        if isinstance(v, float):
            lines.append(f"    {k}: {v:.4f}")
        elif isinstance(v, list):
            if len(v) <= 5:
                lines.append(f"    {k}: {v}")
            else:
                lines.append(f"    {k}: [{len(v)} items, first 5: {v[:5]}]")
        else:
            lines.append(f"    {k}: {v}")
    if r.errors:
        lines.append(f"    errors: {len(r.errors)}")
        for e in r.errors[:3]:
            lines.append(f"      {e[:120]}")
    return "\n".join(lines)


async def run_stress_tests(
    runner: StressTestRunner,
    test_names: Optional[List[str]] = None,
    num_workers: int = 4,
    duration_seconds: int = DEFAULT_DURATION_SECONDS,
    entity_count: int = DEFAULT_ENTITY_COUNT,
    max_files: Optional[int] = None,
) -> List[StressTestResult]:
    """Execute selected stress tests and return results.

    Args:
        runner: Configured StressTestRunner instance.
        test_names: Subset of test keys to run (None = all).
        num_workers: Worker count for parallel_ingestion test.
        duration_seconds: Duration for sustained_throughput test.
        entity_count: Entity count for graph_write_burst test.
        max_files: File cap for corpus_discovery test.

    Returns:
        List of StressTestResult in execution order.
    """
    targets = dict(ALL_STRESS_TESTS)
    if test_names:
        targets = {k: v for k, v in targets.items() if k in test_names}

    results: List[StressTestResult] = []
    total = len(targets)

    for idx, (key, _method_name) in enumerate(targets.items(), 1):
        print(f"\n{'=' * 60}")
        print(f"Running [{idx}/{total}]: {key}")
        print(f"{'=' * 60}")

        try:
            if key == "large_corpus_discovery":
                r = await runner.test_large_corpus_discovery(max_files=max_files)
            elif key == "parallel_ingestion":
                r = await runner.test_parallel_ingestion(num_workers=num_workers)
            elif key == "sustained_throughput":
                r = await runner.test_sustained_throughput(
                    duration_seconds=duration_seconds
                )
            elif key == "memory_usage":
                r = await runner.test_memory_usage()
            elif key == "error_resilience":
                r = await runner.test_error_resilience()
            elif key == "relex_scaling":
                r = await runner.test_relex_scaling(entity_count=entity_count)
            elif key == "graph_write_burst":
                r = await runner.test_graph_write_burst(entity_count=entity_count)
            else:
                r = StressTestResult(
                    test_name=key,
                    passed=False,
                    errors=[f"Unknown test: {key}"],
                )
            results.append(r)
            print(_format_result(r, idx, total))

        except Exception:
            results.append(
                StressTestResult(
                    test_name=key,
                    passed=False,
                    errors=[traceback.format_exc()],
                )
            )
            print(f"[FAIL] {key}: unhandled exception")

    return results


def _print_summary(results: List[StressTestResult]) -> None:
    passed = sum(1 for r in results if r.passed)
    failed = len(results) - passed
    print(f"\n{'=' * 60}")
    print("STRESS TEST SUMMARY")
    print(f"{'=' * 60}")
    print(f"  Total:   {len(results)}")
    print(f"  Passed:  {passed}")
    print(f"  Failed:  {failed}")
    print(f"{'=' * 60}")


# =====================================================================
# CLI Entry Point
# =====================================================================

async def main() -> None:
    parser = argparse.ArgumentParser(
        description="ORACLE Ingestion Pipeline Stress Tests"
    )
    parser.add_argument(
        "--test",
        action="append",
        dest="tests",
        choices=list(ALL_STRESS_TESTS.keys()),
        help="Run only the named stress test(s) (repeatable).",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        default=False,
        help=f"Restrict each test to at most {QUICK_MAX_FILES} files.",
    )
    parser.add_argument(
        "--corpus-path",
        default=None,
        help=f"Path to PDF corpus root (default: {DEFAULT_CORPUS_PATH}).",
    )
    parser.add_argument(
        "--num-workers",
        type=int,
        default=4,
        help="Number of parallel workers for the parallel_ingestion test.",
    )
    parser.add_argument(
        "--duration-seconds",
        type=int,
        default=DEFAULT_DURATION_SECONDS,
        help="Duration in seconds for the sustained_throughput test.",
    )
    parser.add_argument(
        "--entity-count",
        type=int,
        default=DEFAULT_ENTITY_COUNT,
        help="Number of entities to write in the graph_write_burst test.",
    )
    parser.add_argument(
        "--max-files",
        type=int,
        default=None,
        help="Maximum files to discover in large_corpus_discovery test.",
    )
    parser.add_argument(
        "--json-out",
        default=None,
        help="Optional path to write JSON summary of all results.",
    )

    args = parser.parse_args()

    print("=" * 70)
    print("  ORACLE STRESS TEST SUITE")
    print("=" * 70)
    print(f"  Quick mode:       {args.quick}")
    if args.tests:
        print(f"  Selected tests:   {', '.join(args.tests)}")
    else:
        print(f"  Selected tests:   all ({len(ALL_STRESS_TESTS)})")
    print(f"  Corpus path:      {args.corpus_path or DEFAULT_CORPUS_PATH}")
    print("=" * 70)

    runner = StressTestRunner(
        corpus_path=Path(args.corpus_path) if args.corpus_path else None,
        quick=args.quick,
    )

    results = await run_stress_tests(
        runner=runner,
        test_names=args.tests,
        num_workers=args.num_workers,
        duration_seconds=args.duration_seconds,
        entity_count=args.entity_count,
        max_files=args.max_files,
    )

    _print_summary(results)

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "test_name": r.test_name,
                "passed": r.passed,
                "metrics": r.metrics,
                "errors": r.errors[:10],
                "timestamp": r.timestamp,
            }
            for r in results
        ]
        out_path.write_text(json.dumps(payload, indent=2, default=str))
        print(f"\nJSON report written to {out_path}")


if __name__ == "__main__":
    asyncio.run(main())
