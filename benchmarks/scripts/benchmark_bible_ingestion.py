#!/usr/bin/env python3
"""Benchmark ORACLE's Bible ingestion NLP stages against live REST services."""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Sequence

import httpx

from oracle.ingestion.chunking import ChunkingStrategy, SemanticChunker

DEFAULT_BATCH_SIZE = 128
DEFAULT_GLINER_URL = "http://127.0.0.1:8001"
DEFAULT_TEI_URL = "http://127.0.0.1:7997"
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_THRESHOLD = 0.5
DEFAULT_TEI_MAX_RETRIES = 5
DEFAULT_TEI_RETRY_DELAY_SECONDS = 1.0
DEFAULT_OUTPUT_DIR = Path("reports") / "bible_ingestion"
GLINER_LABELS = [
    "person",
    "organization",
    "location",
    "event",
    "date",
    "time",
    "money",
    "percent",
    "product",
    "work_of_art",
    "law",
    "language",
    "facility",
    "norp",
    "gpe",
]


def batch_items(items: Sequence[Any], batch_size: int) -> Iterator[list[Any]]:
    """Yield stable, ordered batches."""
    if batch_size <= 0:
        raise ValueError("batch_size must be positive")

    for start in range(0, len(items), batch_size):
        yield list(items[start : start + batch_size])


def extract_gliner_entities_count(payload: dict[str, Any]) -> int:
    """Count extracted entities from the live GLiNER service response."""
    return sum(len(result.get("entities", [])) for result in payload.get("results", []))


def extract_embedding_vectors(payload: Any) -> list[list[float]]:
    """Normalize TEI responses across supported endpoint shapes."""
    if isinstance(payload, list):
        return payload

    if isinstance(payload, dict):
        if "data" in payload:
            return [item["embedding"] for item in payload["data"]]
        if "embeddings" in payload:
            return payload["embeddings"]

    raise ValueError(f"Unsupported TEI response shape: {type(payload)!r}")


@dataclass(frozen=True)
class StageSummary:
    name: str
    success: bool
    error: str | None
    duration_seconds: float
    items_processed: int
    batch_count: int
    chars_processed: int
    extra_count: int
    items_per_second: float
    chars_per_second: float
    avg_batch_latency_ms: float
    p95_batch_latency_ms: float


@dataclass(frozen=True)
class BenchmarkSummary:
    source_file: str
    source_chars: int
    chunk_count: int
    batch_size: int
    gliner_url: str
    tei_url: str
    tei_endpoint: str
    started_at: str
    completed_at: str
    parse_stage: StageSummary
    chunk_stage: StageSummary
    gliner_stage: StageSummary
    tei_stage: StageSummary
    total_duration_seconds: float


def _make_stage_summary(
    *,
    name: str,
    started_at: float,
    ended_at: float,
    items_processed: int,
    batch_count: int,
    chars_processed: int,
    extra_count: int,
    latencies_ms: Iterable[float],
) -> StageSummary:
    latency_values = list(latencies_ms)
    duration = ended_at - started_at
    p95 = 0.0
    if latency_values:
        if len(latency_values) == 1:
            p95 = latency_values[0]
        else:
            p95 = statistics.quantiles(latency_values, n=20, method="inclusive")[18]

    return StageSummary(
        name=name,
        success=True,
        error=None,
        duration_seconds=duration,
        items_processed=items_processed,
        batch_count=batch_count,
        chars_processed=chars_processed,
        extra_count=extra_count,
        items_per_second=(items_processed / duration) if duration > 0 else 0.0,
        chars_per_second=(chars_processed / duration) if duration > 0 else 0.0,
        avg_batch_latency_ms=(statistics.mean(latency_values) if latency_values else 0.0),
        p95_batch_latency_ms=p95,
    )


def _failed_stage_summary(
    *,
    name: str,
    started_at: float,
    ended_at: float,
    items_processed: int,
    batch_count: int,
    chars_processed: int,
    error: str,
) -> StageSummary:
    return StageSummary(
        name=name,
        success=False,
        error=error,
        duration_seconds=ended_at - started_at,
        items_processed=items_processed,
        batch_count=batch_count,
        chars_processed=chars_processed,
        extra_count=0,
        items_per_second=0.0,
        chars_per_second=0.0,
        avg_batch_latency_ms=0.0,
        p95_batch_latency_ms=0.0,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bible-path", type=Path, default=Path("bible_kjv.txt"))
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--gliner-url", default=DEFAULT_GLINER_URL)
    parser.add_argument("--tei-url", default=DEFAULT_TEI_URL)
    parser.add_argument("--timeout-seconds", type=float, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--max-chunks", type=int, default=50000)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


async def _load_chunks(bible_path: Path, max_chunks: int) -> tuple[str, list[Any], StageSummary, StageSummary]:
    parse_started = time.perf_counter()
    text = bible_path.read_text(encoding="utf-8")
    parse_ended = time.perf_counter()

    parse_stage = _make_stage_summary(
        name="parse",
        started_at=parse_started,
        ended_at=parse_ended,
        items_processed=1,
        batch_count=1,
        chars_processed=len(text),
        extra_count=0,
        latencies_ms=[],
    )

    chunker = SemanticChunker(
        strategy=ChunkingStrategy.SEMANTIC,
        chunk_size=512,
        chunk_overlap=64,
        max_chunks=max_chunks,
    )
    chunk_started = time.perf_counter()
    chunks = await chunker.chunk(text=text, document_id=bible_path.stem)
    chunk_ended = time.perf_counter()

    chunk_stage = _make_stage_summary(
        name="chunk",
        started_at=chunk_started,
        ended_at=chunk_ended,
        items_processed=len(chunks),
        batch_count=1,
        chars_processed=sum(len(chunk.text) for chunk in chunks),
        extra_count=0,
        latencies_ms=[],
    )
    return text, chunks, parse_stage, chunk_stage


async def _ensure_gliner_available(client: httpx.AsyncClient, gliner_url: str) -> None:
    response = await client.get(f"{gliner_url}/health")
    response.raise_for_status()


async def _resolve_tei_endpoint(client: httpx.AsyncClient, tei_url: str) -> str:
    candidates: list[tuple[str, dict[str, Any]]] = [
        ("/embed", {"inputs": ["warmup"]}),
        ("/embeddings", {"input": ["warmup"]}),
        ("/v1/embeddings", {"input": ["warmup"]}),
    ]

    errors: list[str] = []
    for path, payload in candidates:
        try:
            response = await client.post(f"{tei_url}{path}", json=payload)
            if response.status_code == 404:
                errors.append(f"{path}: 404")
                continue

            response.raise_for_status()
            extract_embedding_vectors(response.json())
            return path
        except Exception as exc:
            errors.append(f"{path}: {exc}")

    raise RuntimeError(f"Unable to resolve TEI endpoint at {tei_url}: {'; '.join(errors)}")


async def _call_gliner_batch(
    client: httpx.AsyncClient,
    gliner_url: str,
    texts: list[str],
    threshold: float,
) -> tuple[int, float]:
    started = time.perf_counter()
    response = await client.post(
        f"{gliner_url}/extract",
        json={
            "texts": texts,
            "labels": GLINER_LABELS,
            "threshold": threshold,
            "flat_ner": True,
        },
    )
    response.raise_for_status()
    payload = response.json()
    return extract_gliner_entities_count(payload), (time.perf_counter() - started) * 1000.0


async def _call_tei_batch(
    client: httpx.AsyncClient,
    tei_url: str,
    endpoint: str,
    texts: list[str],
) -> tuple[int, float]:
    if endpoint == "/embed":
        payload = {"inputs": texts}
    else:
        payload = {"input": texts}

    last_error: Exception | None = None
    started = time.perf_counter()

    for attempt in range(DEFAULT_TEI_MAX_RETRIES):
        response = await client.post(f"{tei_url}{endpoint}", json=payload)
        if response.status_code == 429 and attempt < DEFAULT_TEI_MAX_RETRIES - 1:
            await asyncio.sleep(DEFAULT_TEI_RETRY_DELAY_SECONDS * (attempt + 1))
            continue

        try:
            response.raise_for_status()
            vectors = extract_embedding_vectors(response.json())
            return len(vectors), (time.perf_counter() - started) * 1000.0
        except Exception as exc:
            last_error = exc
            break

    raise RuntimeError(f"TEI batch failed after retries: {last_error}")


async def _benchmark_gliner(
    client: httpx.AsyncClient,
    gliner_url: str,
    texts: Sequence[str],
    batch_size: int,
    threshold: float,
) -> StageSummary:
    started = time.perf_counter()
    latencies_ms: list[float] = []
    total_entities = 0
    batch_count = 0

    for batch in batch_items(texts, batch_size):
        entities_count, latency_ms = await _call_gliner_batch(client, gliner_url, batch, threshold)
        latencies_ms.append(latency_ms)
        total_entities += entities_count
        batch_count += 1

    ended = time.perf_counter()
    return _make_stage_summary(
        name="gliner_extract",
        started_at=started,
        ended_at=ended,
        items_processed=len(texts),
        batch_count=batch_count,
        chars_processed=sum(len(text) for text in texts),
        extra_count=total_entities,
        latencies_ms=latencies_ms,
    )


async def _benchmark_tei(
    client: httpx.AsyncClient,
    tei_url: str,
    endpoint: str,
    texts: Sequence[str],
    batch_size: int,
) -> StageSummary:
    started = time.perf_counter()
    latencies_ms: list[float] = []
    total_vectors = 0
    batch_count = 0

    for batch in batch_items(texts, batch_size):
        vector_count, latency_ms = await _call_tei_batch(client, tei_url, endpoint, batch)
        latencies_ms.append(latency_ms)
        total_vectors += vector_count
        batch_count += 1

    ended = time.perf_counter()
    return _make_stage_summary(
        name="tei_embed",
        started_at=started,
        ended_at=ended,
        items_processed=len(texts),
        batch_count=batch_count,
        chars_processed=sum(len(text) for text in texts),
        extra_count=total_vectors,
        latencies_ms=latencies_ms,
    )


async def run_benchmark(args: argparse.Namespace) -> BenchmarkSummary:
    started_at = datetime.now(timezone.utc)
    text, chunks, parse_stage, chunk_stage = await _load_chunks(args.bible_path, args.max_chunks)
    chunk_texts = [chunk.text for chunk in chunks]

    timeout = httpx.Timeout(args.timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        await _ensure_gliner_available(client, args.gliner_url)
        tei_endpoint = await _resolve_tei_endpoint(client, args.tei_url)

        gliner_started = time.perf_counter()
        try:
            gliner_stage = await _benchmark_gliner(
                client=client,
                gliner_url=args.gliner_url,
                texts=chunk_texts,
                batch_size=args.batch_size,
                threshold=args.threshold,
            )
        except Exception as exc:
            gliner_stage = _failed_stage_summary(
                name="gliner_extract",
                started_at=gliner_started,
                ended_at=time.perf_counter(),
                items_processed=len(chunk_texts),
                batch_count=(len(chunk_texts) + args.batch_size - 1) // args.batch_size,
                chars_processed=sum(len(text) for text in chunk_texts),
                error=str(exc),
            )

        tei_started = time.perf_counter()
        try:
            tei_stage = await _benchmark_tei(
                client=client,
                tei_url=args.tei_url,
                endpoint=tei_endpoint,
                texts=chunk_texts,
                batch_size=args.batch_size,
            )
        except Exception as exc:
            tei_stage = _failed_stage_summary(
                name="tei_embed",
                started_at=tei_started,
                ended_at=time.perf_counter(),
                items_processed=len(chunk_texts),
                batch_count=(len(chunk_texts) + args.batch_size - 1) // args.batch_size,
                chars_processed=sum(len(text) for text in chunk_texts),
                error=str(exc),
            )

    completed_at = datetime.now(timezone.utc)
    return BenchmarkSummary(
        source_file=str(args.bible_path),
        source_chars=len(text),
        chunk_count=len(chunks),
        batch_size=args.batch_size,
        gliner_url=args.gliner_url,
        tei_url=args.tei_url,
        tei_endpoint=tei_endpoint,
        started_at=started_at.isoformat(),
        completed_at=completed_at.isoformat(),
        parse_stage=parse_stage,
        chunk_stage=chunk_stage,
        gliner_stage=gliner_stage,
        tei_stage=tei_stage,
        total_duration_seconds=(completed_at - started_at).total_seconds(),
    )


def _write_report(output_dir: Path, summary: BenchmarkSummary) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    report_path = output_dir / f"bible_ingestion_rest_benchmark_{timestamp}.json"
    report_path.write_text(json.dumps(asdict(summary), indent=2), encoding="utf-8")
    return report_path


def _print_stage(stage: StageSummary, extra_label: str) -> None:
    print(f"{stage.name}:")
    if not stage.success:
        print(f"  error={stage.error}")
        print(f"  time={stage.duration_seconds:.3f}s attempted_items={stage.items_processed:,} batches={stage.batch_count:,}")
        return
    print(f"  items={stage.items_processed:,} batches={stage.batch_count:,} {extra_label}={stage.extra_count:,}")
    print(f"  time={stage.duration_seconds:.3f}s items/sec={stage.items_per_second:.2f}")
    print(f"  chars/sec={stage.chars_per_second:.2f} avg_batch_latency_ms={stage.avg_batch_latency_ms:.2f}")
    print(f"  p95_batch_latency_ms={stage.p95_batch_latency_ms:.2f}")


async def _main() -> None:
    args = _parse_args()
    if not args.bible_path.exists():
        raise SystemExit(f"Bible file not found: {args.bible_path}")

    summary = await run_benchmark(args)
    report_path = _write_report(args.output_dir, summary)

    print(f"Bible file: {summary.source_file}")
    print(f"Chars: {summary.source_chars:,}")
    print(f"Chunks: {summary.chunk_count:,}")
    print(f"Batch size: {summary.batch_size}")
    print(f"GLiNER URL: {summary.gliner_url}")
    print(f"TEI URL: {summary.tei_url}{summary.tei_endpoint}")
    _print_stage(summary.parse_stage, "extras")
    _print_stage(summary.chunk_stage, "extras")
    _print_stage(summary.gliner_stage, "entities")
    _print_stage(summary.tei_stage, "vectors")
    print(f"Total duration: {summary.total_duration_seconds:.3f}s")
    print(f"Report: {report_path}")


if __name__ == "__main__":
    asyncio.run(_main())
