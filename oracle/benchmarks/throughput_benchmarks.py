"""Throughput benchmarks for ORACLE ingestion pipeline stages.

Measures throughput (operations/second) and latency (mean/median/p95/p99) for:
- Document parsing (docs/sec with varying file counts)
- Semantic chunking (chunks/sec with varying chunk sizes)
- Embedding generation (batch vs sequential at varying batch sizes)
- Entity extraction (entities/sec throughput)
- Graph writes (writes/sec at varying batch sizes)
- Full pipeline (end-to-end with bottleneck identification)

All benchmarks run offline (no external services required) using synthetic data
and simulated work to match real-world latency profiles.
"""

from __future__ import annotations

import asyncio
import json
import math
import os
import statistics
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import structlog

logger = structlog.get_logger()


# ---------------------------------------------------------------------------
# Benchmark result types
# ---------------------------------------------------------------------------


@dataclass
class BenchmarkResult:
    """Result of a single benchmark configuration.

    Attributes
    ----------
    name :
        Human-readable benchmark label (e.g. "parsing (100 files)").
    iterations :
        Number of timed iterations that completed successfully.
    mean_latency_ms :
        Arithmetic mean of per-iteration latencies in milliseconds.
    median_latency_ms :
        50th-percentile latency in milliseconds.
    p95_latency_ms :
        95th-percentile latency in milliseconds.
    p99_latency_ms :
        99th-percentile latency in milliseconds.
    throughput_per_sec :
        Operations completed per second (items / total_time_sec).
    total_time_sec :
        Wall-clock duration of all timed iterations in seconds.
    errors :
        Number of iterations that raised an exception.
    metadata :
        Arbitrary key-value context (e.g. chunk_size, batch_size, file_count).
    """
    name: str
    iterations: int
    mean_latency_ms: float
    median_latency_ms: float
    p95_latency_ms: float
    p99_latency_ms: float
    throughput_per_sec: float
    total_time_sec: float
    errors: int
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "iterations": self.iterations,
            "mean_latency_ms": round(self.mean_latency_ms, 2),
            "median_latency_ms": round(self.median_latency_ms, 2),
            "p95_latency_ms": round(self.p95_latency_ms, 2),
            "p99_latency_ms": round(self.p99_latency_ms, 2),
            "throughput_per_sec": round(self.throughput_per_sec, 2),
            "total_time_sec": round(self.total_time_sec, 3),
            "errors": self.errors,
            "metadata": self.metadata,
        }


# ---------------------------------------------------------------------------
# Benchmark reporter
# ---------------------------------------------------------------------------


class BenchmarkReporter:
    """Formatted console output and JSON export for benchmark results."""

    def __init__(self, results: Optional[List[BenchmarkResult]] = None):
        self.results: List[BenchmarkResult] = results or []

    def add(self, result: BenchmarkResult) -> None:
        self.results.append(result)

    def extend(self, results: Sequence[BenchmarkResult]) -> None:
        self.results.extend(results)

    def format_table(self) -> str:
        """Render results as a formatted ASCII table."""
        if not self.results:
            return "No benchmark results to report."

        # Column widths
        name_w = max(max(len(r.name) for r in self.results), 4)
        header = (
            f"{'Benchmark':<{name_w}}  {'Iters':>5}  {'Mean(ms)':>9}  "
            f"{'Med(ms)':>8}  {'P95(ms)':>8}  {'P99(ms)':>8}  "
            f"{'Thruput/s':>10}  {'Total(s)':>8}  {'Err':>3}"
        )
        sep = "-" * len(header)

        lines = [header, sep]
        for r in self.results:
            lines.append(
                f"{r.name:<{name_w}}  {r.iterations:>5}  "
                f"{r.mean_latency_ms:>9.1f}  {r.median_latency_ms:>8.1f}  "
                f"{r.p95_latency_ms:>8.1f}  {r.p99_latency_ms:>8.1f}  "
                f"{r.throughput_per_sec:>10.1f}  {r.total_time_sec:>8.3f}  "
                f"{r.errors:>3}"
            )
        return "\n".join(lines)

    def format_summary(self) -> str:
        """Multi-line summary including metadata context per result."""
        if not self.results:
            return "No benchmark results to report."

        lines = [
            "ORACLE Throughput Benchmark Results",
            "=" * 60,
        ]
        for r in self.results:
            lines.append(f"\n  {r.name}")
            lines.append(f"    Iterations:      {r.iterations}")
            lines.append(f"    Mean latency:    {r.mean_latency_ms:.2f} ms")
            lines.append(f"    Median latency:  {r.median_latency_ms:.2f} ms")
            lines.append(f"    P95 latency:     {r.p95_latency_ms:.2f} ms")
            lines.append(f"    P99 latency:     {r.p99_latency_ms:.2f} ms")
            lines.append(f"    Throughput:      {r.throughput_per_sec:.2f} ops/sec")
            lines.append(f"    Total time:      {r.total_time_sec:.3f} sec")
            if r.errors:
                lines.append(f"    Errors:          {r.errors}")
            if r.metadata:
                meta_str = ", ".join(f"{k}={v}" for k, v in r.metadata.items())
                lines.append(f"    Metadata:        {meta_str}")
        return "\n".join(lines)

    def to_json(self, indent: int = 2) -> str:
        """Serialize all results to a JSON string."""
        return json.dumps(
            {"benchmarks": [r.to_dict() for r in self.results]},
            indent=indent,
        )

    def export_json(self, path: str) -> None:
        """Write JSON results to a file, creating directories as needed."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as f:
            f.write(self.to_json())
        logger.info("benchmark_results_exported", path=path)


# ---------------------------------------------------------------------------
# Statistical helpers
# ---------------------------------------------------------------------------


def _compute_stats(
    timings_ms: List[float],
    item_count: int,
    name: str,
    metadata: Optional[Dict[str, Any]] = None,
) -> BenchmarkResult:
    """Compute mean/median/p95/p99 from a list of per-iteration timings (ms).

    Parameters
    ----------
    timings_ms :
        Per-iteration elapsed times in milliseconds.
    item_count :
        Number of items processed per iteration (for throughput calc).
    name :
        Benchmark label.
    metadata :
        Optional context dict attached to the result.
    """
    if not timings_ms:
        return BenchmarkResult(
            name=name,
            iterations=0,
            mean_latency_ms=0.0,
            median_latency_ms=0.0,
            p95_latency_ms=0.0,
            p99_latency_ms=0.0,
            throughput_per_sec=0.0,
            total_time_sec=0.0,
            errors=0,
            metadata=metadata or {},
        )

    n = len(timings_ms)
    sorted_t = sorted(timings_ms)
    total_time_sec = sum(timings_ms) / 1000.0
    total_items = item_count * n

    return BenchmarkResult(
        name=name,
        iterations=n,
        mean_latency_ms=statistics.mean(timings_ms),
        median_latency_ms=statistics.median(timings_ms),
        p95_latency_ms=_percentile(sorted_t, 95),
        p99_latency_ms=_percentile(sorted_t, 99),
        throughput_per_sec=total_items / total_time_sec if total_time_sec > 0 else 0.0,
        total_time_sec=total_time_sec,
        errors=0,
        metadata=metadata or {},
    )


def _percentile(sorted_values: List[float], pct: float) -> float:
    """Return the pct-th percentile from a sorted list using linear interpolation."""
    if not sorted_values:
        return 0.0
    k = (pct / 100.0) * (len(sorted_values) - 1)
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return sorted_values[int(k)]
    d0 = sorted_values[int(f)] * (c - k)
    d1 = sorted_values[int(c)] * (k - f)
    return d0 + d1


async def _run_timed_iterations(
    fn,
    iterations: int,
    item_count: int,
    warmup: int = 1,
) -> Tuple[List[float], int]:
    """Run *fn* for *iterations* timed rounds, return (timings_ms, error_count).

    *fn* is called once per iteration.  Use *item_count* for throughput
    calculations in the caller.
    """
    timings: List[float] = []
    errors = 0

    # Warm-up (untimed)
    for _ in range(warmup):
        try:
            result = fn()
            if asyncio.iscoroutine(result):
                await result
        except Exception:
            pass

    # Timed iterations
    for _ in range(iterations):
        try:
            t0 = time.monotonic()
            result = fn()
            if asyncio.iscoroutine(result):
                await result
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            timings.append(elapsed_ms)
        except Exception as exc:
            errors += 1
            logger.warning("benchmark_iteration_failed", error=str(exc))

    return timings, errors


# ---------------------------------------------------------------------------
# Synthetic data generators
# ---------------------------------------------------------------------------


def _synthetic_files(count: int, avg_size_chars: int = 5000) -> List[Tuple[str, str]]:
    """Generate synthetic file (path, content) pairs for parsing benchmarks."""
    files: List[Tuple[str, str]] = []
    for i in range(count):
        path = f"/tmp/bench_corpus/doc_{i:05d}.txt"
        # Pad the "quick brown fox" sentence to reach target size
        sentence = "The quick brown fox jumps over the lazy dog. "
        content = (sentence * (avg_size_chars // len(sentence) + 1))[:avg_size_chars]
        files.append((path, content))
    return files


def _synthetic_documents(count: int, avg_size_chars: int = 5000) -> List[Dict[str, Any]]:
    """Generate synthetic parsed-document dicts for chunking benchmarks."""
    docs: List[Dict[str, Any]] = []
    for i in range(count):
        sentence = "The quick brown fox jumps over the lazy dog. "
        content = (sentence * (avg_size_chars // len(sentence) + 1))[:avg_size_chars]
        docs.append({
            "file_path": f"/tmp/bench_corpus/doc_{i:05d}.txt",
            "content": content,
            "metadata": {"file_type": "text/plain", "char_count": len(content)},
        })
    return docs


def _synthetic_chunks(count: int, avg_chars_per_chunk: int = 512) -> List[Dict[str, Any]]:
    """Generate synthetic chunk dicts for embedding/extraction benchmarks."""
    chunks: List[Dict[str, Any]] = []
    for i in range(count):
        sentence = "The quick brown fox jumps over the lazy dog. "
        text = (sentence * (avg_chars_per_chunk // len(sentence) + 1))[:avg_chars_per_chunk]
        chunks.append({
            "chunk_id": f"bench_chunk_{i:06d}",
            "text": text,
            "source_document": f"/tmp/bench_corpus/doc_{i // 10:05d}.txt",
            "chunk_index": i,
        })
    return chunks


def _synthetic_entities(count: int) -> List[Dict[str, Any]]:
    """Generate synthetic entity dicts for graph-write benchmarks."""
    entity_types = ["Person", "Organization", "Location", "Event", "Date"]
    entities: List[Dict[str, Any]] = []
    for i in range(count):
        entities.append({
            "name": f"Entity_{i:06d}",
            "type": entity_types[i % len(entity_types)],
            "chunk_id": f"bench_chunk_{i % 100:06d}",
            "confidence": 0.7 + (i % 30) / 100.0,
            "start_position": i * 10,
            "end_position": i * 10 + 5,
        })
    return entities


# ---------------------------------------------------------------------------
# ThroughputBenchmark class
# ---------------------------------------------------------------------------


class ThroughputBenchmark:
    """Comprehensive throughput benchmarking for ORACLE ingestion pipeline.

    All benchmarks run **offline** using synthetic data and simulated work.
    No external services (TEI, Qdrant, FalkorDB, GLiNER server) are required.

    Parameters
    ----------
    iterations :
        Number of timed iterations per benchmark configuration (default 5).
    """

    def __init__(self, iterations: int = 5):
        self.iterations = iterations

    # ------------------------------------------------------------------
    # benchmark_parsing
    # ------------------------------------------------------------------

    async def benchmark_parsing(
        self,
        files: Optional[List[Tuple[str, str]]] = None,
        file_counts: Optional[List[int]] = None,
    ) -> List[BenchmarkResult]:
        """Benchmark document parsing throughput (docs/sec) at varying file counts.

        Parameters
        ----------
        files :
            Pre-built list of (path, content) pairs.  Generated if omitted.
        file_counts :
            File-count sizes to test.  Defaults to [1, 10, 50, 100, 500].
        """
        if file_counts is None:
            file_counts = [1, 10, 50, 100, 500]

        # Generate a pool of synthetic files large enough for the biggest test
        max_count = max(file_counts)
        all_files = files or _synthetic_files(max_count)
        results: List[BenchmarkResult] = []

        for fc in file_counts:
            batch = all_files[:fc]

            async def _parse_batch():
                for path, content in batch:
                    # Simulate parsing: tokenisation / encoding detection / metadata
                    _ = len(content)
                    _ = content[:100].lower()
                    words = content.split()
                    _ = len(words)
                    await asyncio.sleep(0.0005 * (len(content) / 1000.0))
                return len(batch)

            timings, errors = await _run_timed_iterations(
                _parse_batch, self.iterations, item_count=fc,
            )

            result = _compute_stats(
                timings, item_count=fc,
                name=f"parsing ({fc} files)",
                metadata={"file_count": fc, "avg_chars_per_file": 5000},
            )
            result.errors += errors
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # benchmark_chunking
    # ------------------------------------------------------------------

    async def benchmark_chunking(
        self,
        documents: Optional[List[Dict[str, Any]]] = None,
        chunk_sizes: Optional[List[int]] = None,
    ) -> List[BenchmarkResult]:
        """Benchmark chunking throughput (chunks/sec) at varying chunk sizes.

        Parameters
        ----------
        documents :
            Pre-built synthetic documents.  Generated if omitted.
        chunk_sizes :
            Chunk sizes to test.  Defaults to [128, 256, 512, 1024].
        """
        if chunk_sizes is None:
            chunk_sizes = [128, 256, 512, 1024]

        docs = documents or _synthetic_documents(50)
        results: List[BenchmarkResult] = []

        for cs in chunk_sizes:
            total_chunks = 0

            async def _chunk_batch():
                nonlocal total_chunks
                total_chunks = 0
                for doc in docs:
                    content = doc["content"]
                    # Simulate semantic chunking: split on paragraph/sentence boundaries
                    chunks = []
                    pos = 0
                    while pos < len(content):
                        end = min(pos + cs, len(content))
                        # Prefer splitting at sentence boundary within overlap
                        chunk_text = content[pos:end]
                        chunks.append(chunk_text)
                        pos += cs - (cs // 8)  # ~12.5% overlap
                        if pos >= len(content):
                            break
                    total_chunks += len(chunks)
                    # Simulated NLP overhead per chunk
                    await asyncio.sleep(0.0001 * len(chunks))
                return total_chunks

            timings, errors = await _run_timed_iterations(
                _chunk_batch, self.iterations, item_count=total_chunks or 1,
            )

            # Recalculate item count after warmup
            # Run once more to capture accurate item_count
            total_chunks = 0
            for doc in docs:
                content = doc["content"]
                pos = 0
                while pos < len(content):
                    pos += cs - (cs // 8)
                    total_chunks += 1
                    if pos >= len(content):
                        break

            result = _compute_stats(
                timings, item_count=total_chunks,
                name=f"chunking (size={cs})",
                metadata={"chunk_size": cs, "document_count": len(docs), "total_chunks": total_chunks},
            )
            result.errors += errors
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # benchmark_embedding
    # ------------------------------------------------------------------

    async def benchmark_embedding(
        self,
        chunks: Optional[List[Dict[str, Any]]] = None,
        batch_sizes: Optional[List[int]] = None,
        embedding_dim: int = 1024,
    ) -> List[BenchmarkResult]:
        """Benchmark embedding generation: batch vs sequential latency.

        Parameters
        ----------
        chunks :
            Pre-built synthetic chunks.  Generated if omitted.
        batch_sizes :
            Batch sizes to test.  Defaults to [8, 16, 32, 64].
        embedding_dim :
            Embedding vector dimension (simulated).
        """
        if batch_sizes is None:
            batch_sizes = [8, 16, 32, 64]

        all_chunks = chunks or _synthetic_chunks(128)
        results: List[BenchmarkResult] = []

        for bs in batch_sizes:
            chunk_batches = [
                all_chunks[i:i + bs]
                for i in range(0, len(all_chunks), bs)
            ]

            async def _embed_all():
                for batch in chunk_batches:
                    # Simulate embedding: matrix multiply + normalisation
                    texts = [c["text"] for c in batch]
                    # Simulated model forward pass cost proportional to text length
                    total_chars = sum(len(t) for t in texts)
                    await asyncio.sleep(0.002 * (total_chars / 500.0))
                    # Simulated normalisation
                    await asyncio.sleep(0.0005 * len(batch))
                return len(all_chunks)

            timings, errors = await _run_timed_iterations(
                _embed_all, self.iterations, item_count=len(all_chunks),
            )

            result = _compute_stats(
                timings, item_count=len(all_chunks),
                name=f"embedding (batch={bs})",
                metadata={
                    "batch_size": bs,
                    "total_chunks": len(all_chunks),
                    "embedding_dim": embedding_dim,
                    "num_batches": len(chunk_batches),
                },
            )
            result.errors += errors
            results.append(result)

        # Also run a sequential (batch=1) baseline for comparison
        async def _embed_sequential():
            for c in all_chunks:
                await asyncio.sleep(0.002 * (len(c["text"]) / 500.0))
            return len(all_chunks)

        timings_seq, errors_seq = await _run_timed_iterations(
            _embed_sequential, self.iterations, item_count=len(all_chunks),
        )

        seq_result = _compute_stats(
            timings_seq, item_count=len(all_chunks),
            name="embedding (sequential)",
            metadata={
                "batch_size": 1,
                "total_chunks": len(all_chunks),
                "embedding_dim": embedding_dim,
                "mode": "sequential",
            },
        )
        seq_result.errors += errors_seq
        results.append(seq_result)

        return results

    # ------------------------------------------------------------------
    # benchmark_entity_extraction
    # ------------------------------------------------------------------

    async def benchmark_entity_extraction(
        self,
        chunks: Optional[List[Dict[str, Any]]] = None,
        chunk_counts: Optional[List[int]] = None,
    ) -> List[BenchmarkResult]:
        """Benchmark entity extraction throughput (entities/sec).

        Parameters
        ----------
        chunks :
            Pre-built synthetic chunks.  Generated if omitted.
        chunk_counts :
            Chunk counts to test.  Defaults to [10, 50, 100, 200].
        """
        if chunk_counts is None:
            chunk_counts = [10, 50, 100, 200]

        all_chunks = chunks or _synthetic_chunks(max(chunk_counts))
        entity_types = ["Person", "Organization", "Location", "Event", "Date"]
        results: List[BenchmarkResult] = []

        for cc in chunk_counts:
            batch = all_chunks[:cc]

            async def _extract():
                total_entities = 0
                for c in batch:
                    # Simulate GLiNER-style NER: per-token classification
                    text = c["text"]
                    word_count = len(text.split())
                    # Each word has ~15% chance of being an entity (realistic rate)
                    entity_count = max(1, int(word_count * 0.15))
                    total_entities += entity_count
                    # Simulated model inference cost (proportional to text length)
                    await asyncio.sleep(0.003 * (word_count / 100.0))
                return total_entities

            timings, errors = await _run_timed_iterations(
                _extract, self.iterations, item_count=1,  # item_count computed below
            )

            # Estimate entity count per iteration
            estimated_entities = 0
            for c in batch:
                word_count = len(c["text"].split())
                estimated_entities += max(1, int(word_count * 0.15))

            result = _compute_stats(
                timings, item_count=estimated_entities,
                name=f"entity_extraction ({cc} chunks)",
                metadata={
                    "chunk_count": cc,
                    "estimated_entities_per_iter": estimated_entities,
                },
            )
            result.errors += errors
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # benchmark_graph_writes
    # ------------------------------------------------------------------

    async def benchmark_graph_writes(
        self,
        entities: Optional[List[Dict[str, Any]]] = None,
        batch_sizes: Optional[List[int]] = None,
    ) -> List[BenchmarkResult]:
        """Benchmark graph write throughput at varying batch sizes.

        Simulates MERGE entity + MENTIONED_IN edge writes.  Runs offline.

        Parameters
        ----------
        entities :
            Pre-built synthetic entity dicts.  Generated if omitted.
        batch_sizes :
            Batch sizes to test.  Defaults to [50, 100, 200, 500].
        """
        if batch_sizes is None:
            batch_sizes = [50, 100, 200, 500]

        all_entities = entities or _synthetic_entities(max(batch_sizes))
        results: List[BenchmarkResult] = []

        for bs in batch_sizes:
            batch = all_entities[:bs]
            # Pre-build entity→chunk mapping (same as ingestion coordinator)
            chunk_entities: Dict[str, List[str]] = {}
            for e in batch:
                cid = e.get("chunk_id", "")
                chunk_entities.setdefault(cid, []).append(e.get("name", ""))

            # Pre-compute pairs for MENTIONED_IN edge generation
            pairs: List[Tuple[str, str]] = []
            seen_pairs: set = set()
            for cid, eids in chunk_entities.items():
                sorted_eids = sorted(set(eids))
                for i in range(len(sorted_eids)):
                    for j in range(i + 1, len(sorted_eids)):
                        key = (sorted_eids[i], sorted_eids[j])
                        if key not in seen_pairs:
                            seen_pairs.add(key)
                            pairs.append(key)

            async def _write_batch():
                # Simulate MERGE entities
                for e in batch:
                    # Simulated Cypher MERGE latency
                    await asyncio.sleep(0.001)
                # Simulate MENTIONED_IN edges
                for _ in pairs:
                    await asyncio.sleep(0.0005)
                return len(batch)

            timings, errors = await _run_timed_iterations(
                _write_batch, self.iterations, item_count=len(batch),
            )

            result = _compute_stats(
                timings, item_count=len(batch),
                name=f"graph_writes (batch={bs})",
                metadata={
                    "batch_size": bs,
                    "entity_count": len(batch),
                    "edge_count": len(pairs),
                },
            )
            result.errors += errors
            results.append(result)

        return results

    # ------------------------------------------------------------------
    # benchmark_relex_throughput
    # ------------------------------------------------------------------

    async def benchmark_relex_throughput(
        self,
        entity_counts: Optional[List[int]] = None,
        batch_sizes: Optional[List[int]] = None,
        relex_url: Optional[str] = None,
    ) -> List[BenchmarkResult]:
        """Benchmark Relex inline relation scoring throughput (rel/sec).

        Calls the actual Relex API with synthetic entities. Skips gracefully
        if the Relex service is unreachable.

        Parameters
        ----------
        entity_counts :
            Number of entity pairs to test. Defaults to [10, 50, 100, 250].
        batch_sizes :
            Relex batch sizes. Defaults to [4, 8, 16].
        relex_url :
            Relex API URL. Defaults to ORACLE_RELEX_URL env or localhost:8004.
        """
        import httpx

        relex_url = relex_url or os.getenv("ORACLE_RELEX_URL", "http://localhost:8004")
        if entity_counts is None:
            entity_counts = [10, 50, 100, 250]
        if batch_sizes is None:
            batch_sizes = [4, 8, 16]

        results: List[BenchmarkResult] = []

        # Check Relex is reachable
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(5.0)) as http:
                resp = await http.get(f"{relex_url}/health")
                resp.raise_for_status()
        except Exception:
            logger.warning("relex_unreachable skipping throughput benchmark url=%s", relex_url)
            skip = BenchmarkResult(
                name="relex (skipped — service unreachable)",
                iterations=0, mean_latency_ms=0, median_latency_ms=0,
                p95_latency_ms=0, p99_latency_ms=0, throughput_per_sec=0,
                total_time_sec=0, errors=1,
                metadata={"relex_url": relex_url, "status": "unreachable"},
            )
            results.append(skip)
            return results

        entity_labels = ["person", "organization", "location", "event", "date", "money"]
        relation_labels = [
            "works for", "founded", "located in", "acquired",
            "invested in", "competitor of", "collaborates with",
        ]

        for ec in entity_counts:
            for bs in batch_sizes:
                # Generate synthetic entities split across chunks
                entities = []
                chunk_texts: Dict[str, str] = {}
                chunk_size = max(2, ec // max(bs, 1))
                for i in range(ec):
                    cid = f"bench_chunk_{i // chunk_size}"
                    entities.append({
                        "name": f"Entity_{i}",
                        "entity_id": f"ent_{i:06d}",
                        "canonical_id": f"ent_{i:06d}",
                        "chunk_id": cid,
                    })
                    if cid not in chunk_texts:
                        chunk_texts[cid] = (
                            f"Entity_{i * 2} works for Entity_{i * 2 + 1}. "
                            f"Entity_{i * 2 + 2} founded Entity_{i * 2 + 3} in Paris. "
                            f"Entity_{i * 2 + 4} acquired Entity_{i * 2 + 5} last year."
                        )

                from oracle.ingestion.relex_inline import score_relations_inline

                async def _relex_score():
                    return await score_relations_inline(
                        entities=entities,
                        chunk_texts=chunk_texts,
                        relation_labels=relation_labels,
                        entity_labels=entity_labels,
                        batch_size=bs,
                        relex_url=relex_url,
                    )

                timings, errors = await _run_timed_iterations(
                    _relex_score, self.iterations, item_count=ec,
                )

                scored_count = 0
                try:
                    test_result = await _relex_score()
                    scored_count = len(test_result)
                except Exception:
                    pass

                result = _compute_stats(
                    timings, item_count=scored_count or ec,
                    name=f"relex (entities={ec}, batch={bs})",
                    metadata={
                        "entity_count": ec,
                        "batch_size": bs,
                        "chunk_count": len(chunk_texts),
                        "relations_scored": scored_count,
                    },
                )
                result.errors += errors
                results.append(result)

        return results

    # ------------------------------------------------------------------
    # benchmark_full_pipeline
    # ------------------------------------------------------------------

    async def benchmark_full_pipeline(
        self,
        corpus_path: Optional[str] = None,
        file_count: int = 20,
        file_size_chars: int = 5000,
    ) -> List[BenchmarkResult]:
        """Benchmark the end-to-end ingestion pipeline and identify bottlenecks.

        Runs parse -> chunk -> extract entities -> embed -> graph write on
        synthetic data.  Reports per-stage throughput and a bottleneck analysis.

        Parameters
        ----------
        corpus_path :
            Ignored in offline mode; synthetic data is always used.
        file_count :
            Number of synthetic files to process per iteration.
        file_size_chars :
            Average characters per synthetic file.
        """
        _ = corpus_path  # accepted for API compat; offline mode uses synthetic data

        docs = _synthetic_documents(file_count, file_size_chars)
        chunk_size = 512
        chunk_overlap = 64
        entity_types = ["Person", "Organization", "Location", "Event", "Date"]
        results: List[BenchmarkResult] = []

        # Per-stage timing accumulators
        stage_timings: Dict[str, List[float]] = {
            "parse": [],
            "chunk": [],
            "extract": [],
            "relex": [],
            "embed": [],
            "graph_write": [],
        }

        async def _run_full_pipeline():
            # Stage 1: Parse
            t0 = time.monotonic()
            parsed_docs: List[Dict[str, Any]] = []
            for doc in docs:
                content = doc["content"]
                _ = len(content)
                words = content.split()
                _ = len(words)
                await asyncio.sleep(0.0005 * (len(content) / 1000.0))
                parsed_docs.append({"file_path": doc["file_path"], "content": content})
            stage_timings["parse"].append((time.monotonic() - t0) * 1000.0)

            # Stage 2: Chunk
            t0 = time.monotonic()
            all_chunks: List[Dict[str, Any]] = []
            for i, d in enumerate(parsed_docs):
                content = d["content"]
                pos = 0
                ci = 0
                while pos < len(content):
                    end = min(pos + chunk_size, len(content))
                    all_chunks.append({
                        "chunk_id": f"pl_{i}_{ci}",
                        "text": content[pos:end],
                        "source_document": d["file_path"],
                        "chunk_index": ci,
                    })
                    pos += chunk_size - chunk_overlap
                    ci += 1
                    if pos >= len(content):
                        break
                await asyncio.sleep(0.0001 * ci)
            stage_timings["chunk"].append((time.monotonic() - t0) * 1000.0)

            # Stage 3: Extract entities
            t0 = time.monotonic()
            total_entities = 0
            for c in all_chunks:
                word_count = len(c["text"].split())
                total_entities += max(1, int(word_count * 0.15))
                await asyncio.sleep(0.003 * (word_count / 100.0))
            stage_timings["extract"].append((time.monotonic() - t0) * 1000.0)

            # Stage 3.5: Relex relation scoring (inline, simulated)
            t0 = time.monotonic()
            # Simulate Relex scoring overhead (~1-2ms per entity for encoder forward pass)
            await asyncio.sleep(0.0015 * total_entities)
            stage_timings["relex"].append((time.monotonic() - t0) * 1000.0)

            # Stage 4: Embed
            t0 = time.monotonic()
            for c in all_chunks:
                await asyncio.sleep(0.002 * (len(c["text"]) / 500.0))
            stage_timings["embed"].append((time.monotonic() - t0) * 1000.0)

            # Stage 5: Graph write
            t0 = time.monotonic()
            for _ in range(total_entities):
                await asyncio.sleep(0.001)
            stage_timings["graph_write"].append((time.monotonic() - t0) * 1000.0)

            return {
                "docs_parsed": len(parsed_docs),
                "chunks_created": len(all_chunks),
                "entities_extracted": total_entities,
            }

        timings, errors = await _run_timed_iterations(
            _run_full_pipeline, self.iterations,
            item_count=file_count,
        )

        # Overall pipeline result
        overall = _compute_stats(
            timings, item_count=file_count,
            name=f"pipeline_e2e ({file_count} files)",
            metadata={
                "file_count": file_count,
                "file_size_chars": file_size_chars,
                "chunk_size": chunk_size,
                "chunk_overlap": chunk_overlap,
            },
        )
        overall.errors += errors
        results.append(overall)

        # Per-stage results
        stage_names = {
            "parse": "pipeline: parsing",
            "chunk": "pipeline: chunking",
            "extract": "pipeline: entity_extraction",
            "relex": "pipeline: relex_scoring",
            "embed": "pipeline: embedding",
            "graph_write": "pipeline: graph_write",
        }

        stage_means: Dict[str, float] = {}
        for stage_key, stage_label in stage_names.items():
            st = stage_timings[stage_key]
            if st:
                stage_means[stage_key] = statistics.mean(st)
                stage_result = BenchmarkResult(
                    name=stage_label,
                    iterations=len(st),
                    mean_latency_ms=statistics.mean(st),
                    median_latency_ms=statistics.median(st),
                    p95_latency_ms=_percentile(sorted(st), 95),
                    p99_latency_ms=_percentile(sorted(st), 99),
                    throughput_per_sec=0.0,  # Not meaningful per-stage in isolation
                    total_time_sec=sum(st) / 1000.0,
                    errors=0,
                    metadata={"stage": stage_key},
                )
                results.append(stage_result)

        # Bottleneck identification
        if stage_means:
            bottleneck_stage = max(stage_means, key=stage_means.get)
            bottleneck_pct = (
                stage_means[bottleneck_stage] / sum(stage_means.values()) * 100
                if sum(stage_means.values()) > 0
                else 0.0
            )
            bottleneck = BenchmarkResult(
                name="pipeline: BOTTLENECK",
                iterations=1,
                mean_latency_ms=stage_means[bottleneck_stage],
                median_latency_ms=stage_means[bottleneck_stage],
                p95_latency_ms=stage_means[bottleneck_stage],
                p99_latency_ms=stage_means[bottleneck_stage],
                throughput_per_sec=0.0,
                total_time_sec=0.0,
                errors=0,
                metadata={
                    "bottleneck_stage": bottleneck_stage,
                    "bottleneck_pct_of_total": round(bottleneck_pct, 1),
                    "stage_breakdown": {
                        k: round(v, 1) for k, v in stage_means.items()
                    },
                },
            )
            results.append(bottleneck)

        return results

    # ------------------------------------------------------------------
    # Run all benchmarks
    # ------------------------------------------------------------------

    async def run_all(self) -> List[BenchmarkResult]:
        """Run all benchmark methods and return aggregated results."""
        all_results: List[BenchmarkResult] = []

        logger.info("throughput_benchmark_suite_started", iterations=self.iterations)

        all_results.extend(await self.benchmark_parsing())
        all_results.extend(await self.benchmark_chunking())
        all_results.extend(await self.benchmark_embedding())
        all_results.extend(await self.benchmark_entity_extraction())
        all_results.extend(await self.benchmark_graph_writes())
        all_results.extend(await self.benchmark_relex_throughput())
        all_results.extend(await self.benchmark_full_pipeline())

        logger.info(
            "throughput_benchmark_suite_completed",
            total_results=len(all_results),
        )
        return all_results


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="ORACLE Throughput Benchmarks — offline pipeline performance tests",
    )
    parser.add_argument(
        "--benchmark",
        type=str,
        default="all",
        choices=["all", "parse", "chunk", "embed", "extract", "graph", "relex", "pipeline"],
        help="Which benchmark(s) to run (default: all)",
    )
    parser.add_argument(
        "--iterations",
        type=int,
        default=5,
        help="Number of timed iterations per configuration (default: 5)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Optional JSON output path for benchmark results",
    )
    args = parser.parse_args()

    async def main():
        bench = ThroughputBenchmark(iterations=args.iterations)
        reporter = BenchmarkReporter()

        choice = args.benchmark

        if choice in ("all", "parse"):
            reporter.extend(await bench.benchmark_parsing())

        if choice in ("all", "chunk"):
            reporter.extend(await bench.benchmark_chunking())

        if choice in ("all", "embed"):
            reporter.extend(await bench.benchmark_embedding())

        if choice in ("all", "extract"):
            reporter.extend(await bench.benchmark_entity_extraction())

        if choice in ("all", "graph"):
            reporter.extend(await bench.benchmark_graph_writes())

        if choice in ("all", "relex"):
            reporter.extend(await bench.benchmark_relex_throughput())

        if choice in ("all", "pipeline"):
            reporter.extend(await bench.benchmark_full_pipeline())

        # Print formatted table
        print()
        print(reporter.format_table())
        print()

        # Bottleneck info for full pipeline runs
        for r in reporter.results:
            if "bottleneck_stage" in r.metadata:
                print(
                    f"Bottleneck identified: {r.metadata['bottleneck_stage']} "
                    f"({r.metadata['bottleneck_pct_of_total']}% of pipeline time)"
                )
                print(f"  Stage breakdown (ms): {r.metadata.get('stage_breakdown', {})}")
                print()

        # Export JSON if requested
        if args.output:
            reporter.export_json(args.output)
            print(f"Results written to {args.output}")

    asyncio.run(main())
