"""
ORACLE Metrics Contract — Structured Logging + Prometheus Metrics

This module implements the minimum metrics every ORACLE component must emit.
All metrics follow the naming convention: <component>_<metric_type>_<unit>

Two delivery channels:
  1. Structured JSON logs (always available) — every log line includes:
     investigation_id, worker_id, trace_id, component, stage, duration_ms
  2. Prometheus metrics (when prometheus-client is installed) — counters,
     gauges, and histograms for throughput, latency, and resource usage.

Core Metrics (ingestion pipeline):
  - ingestion_parsing_rate_docs_per_second
  - ingestion_chunking_rate_chunks_per_second
  - ingestion_embedding_rate_chunks_per_second
  - ingestion_extraction_rate_chunks_per_second
  - ingestion_error_rate_percent
  - ingestion_queue_size

Infrastructure latency metrics:
  - nats_publish_latency_ms
  - nats_consume_latency_ms
  - qdrant_write_latency_ms
  - qdrant_query_latency_ms
  - neo4j_write_latency_ms
  - neo4j_query_latency_ms
  - langgraph_checkpoint_latency_ms

Resource metrics:
  - worker_heartbeat_age_seconds
  - gpu_vram_used_bytes
  - gpu_temperature_celsius

JSON Log Schema:
  {
    "timestamp": "ISO-8601",
    "level": "info|warn|error",
    "event": "operation_name",
    "investigation_id": "uuid or empty",
    "worker_id": "hostname-pid",
    "trace_id": "uuid",
    "component": "parser|chunker|embedding|extraction|vector_store|nats|neo4j|langgraph",
    "stage": "discovery|parsing|chunking|embedding|entity_extraction|vector_storage",
    "duration_ms": 123.4,
    "message": "human readable summary",
    "error": "error message if any"
  }
"""

import os
import re
import time
import uuid
import json
import socket
import logging
import threading
from typing import Dict, Any, Optional, Callable
from functools import wraps
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import dataclass, field, asdict

import structlog

# ---------------------------------------------------------------------------
# Structured JSON Logging Configuration
# ---------------------------------------------------------------------------

try:
    from prometheus_client import (
        Counter,
        Gauge,
        Histogram,
        start_http_server,
        CollectorRegistry,
        REGISTRY,
    )
    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False


def _build_trace_id() -> str:
    return uuid.uuid4().hex[:16]


def _build_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}"


def _build_context_processor(logger, method_name, event_dict):
    """Add ORACLE-required log fields to every structlog event."""
    trace_ctx = get_logging_context()
    event_dict.setdefault("trace_id", trace_ctx.trace_id)
    event_dict.setdefault("investigation_id", trace_ctx.investigation_id)
    event_dict.setdefault("worker_id", trace_ctx.worker_id)
    event_dict.setdefault("component", trace_ctx.component)
    event_dict.setdefault("stage", trace_ctx.stage)
    # Ensure timestamp in ISO-8601
    if "timestamp" not in event_dict:
        event_dict["timestamp"] = datetime.now(timezone.utc).isoformat()
    return event_dict


def setup_structured_logging(level: str = "INFO", log_file: Optional[str] = None):
    """
    Configure structlog to emit JSON to stdout and optionally to a file.

    Every log line will include:
      - investigation_id (str or empty string)
      - worker_id (hostname-pid)
      - trace_id (UUID hex, auto-generated per context)
      - component (logical component name)
      - stage (pipeline stage)
      - duration_ms (when used with timed_operation)
    """
    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.dev.set_exc_info,
        structlog.processors.TimeStamper(fmt="iso"),
        _build_context_processor,
        structlog.processors.JSONRenderer(),
    ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )

    if log_file:
        os.makedirs(os.path.dirname(log_file) if os.path.dirname(log_file) else ".", exist_ok=True)
        file_handler = logging.FileHandler(log_file)
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        root = logging.getLogger()
        root.addHandler(file_handler)

    log.info("structured_logging_configured", worker_id=_build_worker_id(), log_file=log_file)


def set_logging_context(
    trace_id: Optional[str] = None,
    investigation_id: str = "",
    worker_id: Optional[str] = None,
    component: str = "",
    stage: str = "",
):
    """Set ORACLE structured logging context for the current context."""
    import structlog.contextvars as ctx
    ctx.clear_contextvars()
    ctx.bind_contextvars(
        trace_id=trace_id or _build_trace_id(),
        investigation_id=investigation_id,
        worker_id=worker_id or _build_worker_id(),
        component=component,
        stage=stage,
    )


def get_logging_context() -> "LoggingContext":
    """Get current logging context, creating defaults if not set."""
    return get_global_context()


# ---------------------------------------------------------------------------
# Global (thread-safe) logging context for sync code
# ---------------------------------------------------------------------------

@dataclass
class LoggingContext:
    trace_id: str = ""
    investigation_id: str = ""
    worker_id: str = ""
    component: str = ""
    stage: str = ""


_global_ctx = LoggingContext(worker_id=_build_worker_id(), trace_id=_build_trace_id())
_ctx_lock = threading.Lock()


def get_global_context() -> LoggingContext:
    with _ctx_lock:
        return LoggingContext(**asdict(_global_ctx))


def set_global_context(**kwargs):
    global _global_ctx
    with _ctx_lock:
        for k, v in kwargs.items():
            if hasattr(_global_ctx, k):
                setattr(_global_ctx, k, v)


# ---------------------------------------------------------------------------
# Global logger (use after setup_structured_logging is called)
# ---------------------------------------------------------------------------
log = structlog.get_logger()


# ---------------------------------------------------------------------------
# Prometheus Metrics — Contract Names
# ---------------------------------------------------------------------------

if PROMETHEUS_AVAILABLE:
    # -- Ingestion throughput metrics --
    ingestion_parsing_rate_docs_per_second = Gauge(
        'ingestion_parsing_rate_docs_per_second',
        'Document parsing throughput (docs per second)',
    )

    ingestion_chunking_rate_chunks_per_second = Gauge(
        'ingestion_chunking_rate_chunks_per_second',
        'Chunking throughput (chunks per second)',
    )

    ingestion_embedding_rate_chunks_per_second = Gauge(
        'ingestion_embedding_rate_chunks_per_second',
        'Embedding throughput (chunks per second)',
    )

    ingestion_extraction_rate_chunks_per_second = Gauge(
        'ingestion_extraction_rate_chunks_per_second',
        'Entity extraction throughput (chunks per second)',
    )

    # -- Ingestion error metric --
    ingestion_error_rate_percent = Gauge(
        'ingestion_error_rate_percent',
        'Percentage of operations that errored (0-100)',
    )

    # -- Ingestion queue metric --
    ingestion_queue_size = Gauge(
        'ingestion_queue_size',
        'Current queue depth (pending items)',
    )

    # -- NATS latency metrics --
    nats_publish_latency_ms = Histogram(
        'nats_publish_latency_ms',
        'NATS JetStream publish latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    nats_consume_latency_ms = Histogram(
        'nats_consume_latency_ms',
        'NATS message consume-to-ack latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    # -- Qdrant latency metrics --
    qdrant_write_latency_ms = Histogram(
        'qdrant_write_latency_ms',
        'Qdrant upsert/write latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    qdrant_query_latency_ms = Histogram(
        'qdrant_query_latency_ms',
        'Qdrant query/search latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    # -- Neo4j latency metrics --
    neo4j_write_latency_ms = Histogram(
        'neo4j_write_latency_ms',
        'Neo4j write transaction latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    neo4j_query_latency_ms = Histogram(
        'neo4j_query_latency_ms',
        'Neo4j query/read latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    # -- LangGraph latency metric --
    langgraph_checkpoint_latency_ms = Histogram(
        'langgraph_checkpoint_latency_ms',
        'LangGraph checkpoint save latency',
        buckets=[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000],
    )

    # -- Worker health metric --
    worker_heartbeat_age_seconds = Gauge(
        'worker_heartbeat_age_seconds',
        'Seconds since last heartbeat from this worker',
    )

    # -- GPU resource metrics --
    gpu_vram_used_bytes = Gauge(
        'gpu_vram_used_bytes',
        'GPU VRAM used in bytes',
        ['gpu_id'],
    )

    gpu_temperature_celsius = Gauge(
        'gpu_temperature_celsius',
        'GPU temperature in Celsius',
        ['gpu_id'],
    )

    # -- Existing retention metrics (kept for backward compat) --
    entity_extraction_chunks_total = Counter(
        'entity_extraction_chunks_total',
        'Total chunks processed',
        ['batch_size', 'model_name'],
    )
    entity_extraction_chunk_duration_seconds = Histogram(
        'entity_extraction_chunk_duration_seconds',
        'Per-chunk processing duration',
        buckets=[0.0001, 0.0005, 0.001, 0.005, 0.01, 0.05, 0.1, 0.5],
    )
    entity_extraction_errors_total = Counter(
        'entity_extraction_errors_total',
        'Total errors',
        ['error_type', 'model_name'],
    )
    chunking_chunks_total = Counter('chunking_chunks_total', 'Total chunks created')
    chunking_chunks_per_second = Gauge('chunking_chunks_per_second', 'Chunking throughput')
    embedding_chunks_total = Counter('embedding_chunks_total', 'Total chunks embedded')
    embedding_chunks_per_second = Gauge('embedding_chunks_per_second', 'Embedding throughput')
    vector_store_operations_total = Counter('vector_store_operations_total', 'Total vector store ops', ['operation_type'])
else:
    # Fallback stubs when prometheus-client is not installed.
    # All metric names must exist at module level for import by other modules.
    _noop = lambda *a, **k: None  # noqa: E731
    ingestion_parsing_rate_docs_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    ingestion_chunking_rate_chunks_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    ingestion_embedding_rate_chunks_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    ingestion_extraction_rate_chunks_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    ingestion_error_rate_percent = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    ingestion_queue_size = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    nats_publish_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    nats_consume_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    qdrant_write_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    qdrant_query_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    neo4j_write_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    neo4j_query_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    langgraph_checkpoint_latency_ms = type('HistogramStub', (), {'observe': _noop})()
    worker_heartbeat_age_seconds = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    gpu_vram_used_bytes = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    gpu_temperature_celsius = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    entity_extraction_chunks_total = type('CounterStub', (), {'inc': _noop})()
    entity_extraction_chunk_duration_seconds = type('HistogramStub', (), {'observe': _noop})()
    entity_extraction_errors_total = type('CounterStub', (), {'inc': _noop})()
    chunking_chunks_total = type('CounterStub', (), {'inc': _noop})()
    chunking_chunks_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    embedding_chunks_total = type('CounterStub', (), {'inc': _noop})()
    embedding_chunks_per_second = type('GaugeStub', (), {'set': _noop, 'inc': _noop, 'dec': _noop})()
    vector_store_operations_total = type('CounterStub', (), {'inc': _noop})()


# ---------------------------------------------------------------------------
# Contract Metrics Collector — all-in-one class for emitting metrics + logs
# ---------------------------------------------------------------------------

@dataclass
class MetricRecord:
    """A single metric data point."""
    name: str
    value: float
    labels: Dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)


class ContractMetricsCollector:
    """
    Centralized collector that emits both Prometheus metrics AND structured
    JSON logs for every operation.

    This satisfies the contract requirement: metrics are exposed or logged
    consistently — even if Prometheus isn't installed, the JSON logs still
    contain all required data.
    """

    def __init__(self, port: int = 8000):
        self.port = port
        self._server_started = False
        self._lock = threading.Lock()
        self._records: list[MetricRecord] = []
        self._counters: Dict[str, int] = {}
        self._errors_total = 0
        self._ops_total = 0
        self._stage_ops: Dict[str, Dict[str, int]] = {}
        self._throughput_windows: Dict[str, list] = {}

    # -- Server lifecycle --

    def start_server(self) -> None:
        if PROMETHEUS_AVAILABLE:
            with self._lock:
                if not self._server_started:
                    try:
                        start_http_server(self.port)
                        self._server_started = True
                    except Exception as e:
                        log.error("metrics_server_failed", error=str(e))

    # -- Throughput tracking --

    def record_throughput(self, stage: str, count: int, duration_seconds: float):
        """
        Record throughput for a pipeline stage.
        Updates both Prometheus gauge and structured log.

        Args:
            stage: One of 'parsing', 'chunking', 'embedding', 'extraction'
            count: Number of items processed
            duration_seconds: Time taken
        """
        if duration_seconds <= 0:
            return

        rate = count / duration_seconds
        self._ops_total += 1
        self._record_stage_op(stage, count)

        metric_map = {
            'parsing': ingestion_parsing_rate_docs_per_second,
            'chunking': ingestion_chunking_rate_chunks_per_second,
            'embedding': ingestion_embedding_rate_chunks_per_second,
            'extraction': ingestion_extraction_rate_chunks_per_second,
        }

        if stage in metric_map and PROMETHEUS_AVAILABLE:
            metric_map[stage].set(rate)

        window = self._throughput_windows.setdefault(stage, [])
        window.append({'count': count, 'duration': duration_seconds, 'rate': rate, 'ts': time.time()})
        # Keep last 100 windows
        if len(window) > 100:
            window[:] = window[-100:]

        log.info(
            f"{stage}_throughput",
            stage=stage,
            count=count,
            duration_ms=round(duration_seconds * 1000, 2),
            rate=round(rate, 2),
            ops_total=self._ops_total,
            errors_total=self._errors_total,
        )

    def _record_stage_op(self, stage: str, count: int):
        bucket = self._stage_ops.setdefault(stage, {'ops': 0, 'errors': 0, 'items': 0})
        bucket['ops'] += 1
        bucket['items'] += count

    # -- Error tracking --

    def record_error(self, stage: str = "", error_type: str = "unknown"):
        """Record an error. Updates error gauge + structured log."""
        self._errors_total += 1
        self._ops_total += 1
        if stage:
            bucket = self._stage_ops.setdefault(stage, {'ops': 0, 'errors': 0, 'items': 0})
            bucket['errors'] += 1
            bucket['ops'] += 1

        # Calculate error rate
        error_rate = 0
        if self._ops_total > 0:
            error_rate = (self._errors_total / self._ops_total) * 100

        if PROMETHEUS_AVAILABLE:
            ingestion_error_rate_percent.set(error_rate)

        log.error(
            "operation_error",
            stage=stage,
            error_type=error_type,
            error_rate_percent=round(error_rate, 2),
            errors_total=self._errors_total,
            ops_total=self._ops_total,
        )

    # -- Queue depth --

    def set_queue_size(self, size: int):
        """Update ingestion queue size gauge."""
        if PROMETHEUS_AVAILABLE:
            ingestion_queue_size.set(size)
        log.info("queue_size", queue_size=size)

    # -- Latency tracking --

    def record_latency_ms(self, metric_name: str, latency_ms: float, labels: Optional[Dict] = None):
        """
        Record a latency observation on a named histogram metric.

        Supported metric_name values:
          nats_publish_latency_ms, nats_consume_latency_ms,
          qdrant_write_latency_ms, qdrant_query_latency_ms,
          neo4j_write_latency_ms, neo4j_query_latency_ms,
          langgraph_checkpoint_latency_ms
        """
        metrics = {
            'nats_publish_latency_ms': nats_publish_latency_ms,
            'nats_consume_latency_ms': nats_consume_latency_ms,
            'qdrant_write_latency_ms': qdrant_write_latency_ms,
            'qdrant_query_latency_ms': qdrant_query_latency_ms,
            'neo4j_write_latency_ms': neo4j_write_latency_ms,
            'neo4j_query_latency_ms': neo4j_query_latency_ms,
            'langgraph_checkpoint_latency_ms': langgraph_checkpoint_latency_ms,
        }
        m = metrics.get(metric_name)
        if m is not None and PROMETHEUS_AVAILABLE:
            m.observe(latency_ms)

        log.info(
            "latency_recorded",
            metric=metric_name,
            latency_ms=round(latency_ms, 2),
            **(labels or {}),
        )

    # -- Worker heartbeat --

    def record_heartbeat(self):
        """Record a worker heartbeat (reset heartbeat age to 0)."""
        if PROMETHEUS_AVAILABLE:
            worker_heartbeat_age_seconds.set(0)
        log.info("worker_heartbeat")

    def update_heartbeat_age(self, age_seconds: float):
        """Update heartbeat age (call periodically from heartbeat loop)."""
        if PROMETHEUS_AVAILABLE:
            worker_heartbeat_age_seconds.set(age_seconds)

    # -- GPU metrics --

    def record_gpu_metrics(self, gpu_id: int, vram_used_bytes: int, temperature_celsius: float):
        """Record GPU VRAM and temperature."""
        if PROMETHEUS_AVAILABLE:
            gpu_vram_used_bytes.labels(gpu_id=gpu_id).set(vram_used_bytes)
            gpu_temperature_celsius.labels(gpu_id=gpu_id).set(temperature_celsius)

    # -- Timed operation context manager (logs + metrics) --

    @contextmanager
    def timed_operation(self, component: str, stage: str, operation: str):
        """
        Context manager that tracks operation duration, emits a structured
        JSON log line with all required fields, and optionally records a
        Prometheus latency histogram.

        Usage:
            with collector.timed_operation("parser", "parsing", "parse_pdf"):
                result = parse_pdf(path)
        """
        start = time.monotonic()
        set_logging_context(component=component, stage=stage)
        log.info(f"{operation}_start", operation=operation, component=component, stage=stage)

        try:
            yield
            duration_ms = (time.monotonic() - start) * 1000
            set_logging_context(component=component, stage=stage)
            log.info(
                f"{operation}_done",
                operation=operation,
                component=component,
                stage=stage,
                duration_ms=round(duration_ms, 2),
            )
        except Exception as e:
            duration_ms = (time.monotonic() - start) * 1000
            log.error(
                f"{operation}_error",
                operation=operation,
                component=component,
                stage=stage,
                duration_ms=round(duration_ms, 2),
                error=str(e),
            )
            self.record_error(stage=stage, error_type=operation)
            raise

    # -- Throughput rates --

    def get_throughput_rates(self) -> Dict[str, float]:
        """Return current per-stage throughput rates (items/sec) from the
        most recent measurement window for each stage.

        Returns a flat dict keyed like ``parsing_per_sec``, ``chunking_per_sec``,
        ``embedding_per_sec``, ``extraction_per_sec`` — always includes all
        known stages, defaulting to 0.0 when no windows exist.
        """
        rates: Dict[str, float] = {}
        all_stages = {"parsing", "chunking", "embedding", "extraction"}
        for stage in all_stages:
            window = self._throughput_windows.get(stage, [])
            rate = round(window[-1]["rate"], 2) if window else 0.0
            rates[f"{stage}_per_sec"] = rate
        return rates

    # -- Summary --

    def get_summary(self) -> Dict[str, Any]:
        """Return current metrics summary for reporting."""
        return {
            "ops_total": self._ops_total,
            "errors_total": self._errors_total,
            "error_rate_percent": round(
                (self._errors_total / self._ops_total * 100) if self._ops_total > 0 else 0, 2
            ),
            "stage_breakdown": dict(self._stage_ops),
        }


# ---------------------------------------------------------------------------
# Global collector instance
# ---------------------------------------------------------------------------

_collector: Optional[ContractMetricsCollector] = None


def get_metrics_collector(port: int = 8000) -> ContractMetricsCollector:
    """Get or create the global metrics collector."""
    global _collector
    if _collector is None:
        _collector = ContractMetricsCollector(port=port)
        _collector.start_server()
    return _collector


# ---------------------------------------------------------------------------
# Decorators (backward compatible)
# ---------------------------------------------------------------------------

def track_performance(operation_name: str):
    """Decorator for tracking function performance with structured logging."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            collector = get_metrics_collector()
            with collector.timed_operation("unknown", "", operation_name):
                return func(*args, **kwargs)
        return wrapper
    return decorator


# ---------------------------------------------------------------------------
# GPU Monitoring (pynvml)
# ---------------------------------------------------------------------------

try:
    import pynvml

    def update_gpu_metrics(collector: Optional[ContractMetricsCollector] = None) -> None:
        if collector is None:
            collector = get_metrics_collector()
        try:
            pynvml.nvmlInit()
            for i in range(pynvml.nvmlDeviceGetCount()):
                handle = pynvml.nvmlDeviceGetHandleByIndex(i)
                mem = pynvml.nvmlDeviceGetMemoryInfo(handle)
                temp = pynvml.nvmlDeviceGetTemperature(handle, pynvml.NVML_TEMPERATURE_GPU)
                collector.record_gpu_metrics(i, mem.used, temp)
        except Exception as e:
            log.error("gpu_metrics_failed", error=str(e))

    GPU_MONITORING_AVAILABLE = True
except ImportError:
    GPU_MONITORING_AVAILABLE = False

    def update_gpu_metrics(collector: Optional[ContractMetricsCollector] = None) -> None:
        pass


# ---------------------------------------------------------------------------
# System Resource Monitoring (psutil)
# ---------------------------------------------------------------------------

try:
    import psutil

    def update_system_metrics(collector: Optional[ContractMetricsCollector] = None) -> None:
        if collector is None:
            collector = get_metrics_collector()
        try:
            cpu_usage = psutil.cpu_percent()
            memory = psutil.virtual_memory()
            thread_count = psutil.Process().num_threads()
            log.info(
                "system_metrics",
                cpu_percent=cpu_usage,
                memory_used_bytes=memory.used,
                thread_count=thread_count,
            )
        except Exception as e:
            log.error("system_metrics_failed", error=str(e))

    SYSTEM_MONITORING_AVAILABLE = True
except ImportError:
    SYSTEM_MONITORING_AVAILABLE = False

    def update_system_metrics(collector: Optional[ContractMetricsCollector] = None) -> None:
        pass


# ---------------------------------------------------------------------------
# Async monitoring loop
# ---------------------------------------------------------------------------

async def metrics_update_loop(interval: float = 5.0) -> None:
    """Periodically update metrics."""
    import asyncio
    collector = get_metrics_collector()
    while True:
        try:
            if GPU_MONITORING_AVAILABLE:
                update_gpu_metrics(collector)
            if SYSTEM_MONITORING_AVAILABLE:
                update_system_metrics(collector)
            await asyncio.sleep(interval)
        except Exception as e:
            log.error("metrics_loop_error", error=str(e))
