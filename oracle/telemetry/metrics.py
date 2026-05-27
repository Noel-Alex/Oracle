"""
ORACLE Telemetry Metrics — Prometheus metrics helpers.

Provides lazy-initialized Prometheus Counter, Gauge, and Histogram objects.
The metrics HTTP server starts only when explicitly requested.

All metrics follow the naming convention: oracle_<component>_<metric>

Usage:
    from oracle.telemetry.metrics import MetricsRegistry

    registry = MetricsRegistry()
    counter = registry.counter("documents_processed")
    gauge = registry.gauge("queue_depth")
    histogram = registry.histogram("processing_duration_ms")

    counter.inc()
    gauge.set(42)
    histogram.observe(150.5)
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Optional, Sequence

# ---------------------------------------------------------------------------
# Prometheus availability
# ---------------------------------------------------------------------------

try:
    from prometheus_client import (
        Counter as _Counter,
        Gauge as _Gauge,
        Histogram as _Histogram,
        CollectorRegistry as _CollectorRegistry,
        REGISTRY as _REGISTRY,
        start_http_server as _start_http_server,
    )

    PROMETHEUS_AVAILABLE = True
except ImportError:
    PROMETHEUS_AVAILABLE = False
    _Counter = None  # type: ignore
    _Gauge = None  # type: ignore
    _Histogram = None  # type: ignore
    _CollectorRegistry = None  # type: ignore
    _REGISTRY = None  # type: ignore
    _start_http_server = None  # type: ignore


# ---------------------------------------------------------------------------
# Lazy metric creation
# ---------------------------------------------------------------------------

# Registry per-service to allow testing/isolation
_default_registry = _REGISTRY  # Will be None if prometheus not available
_server_lock = threading.Lock()
_server_started = False


class MetricsRegistry:
    """Factory for Prometheus metrics with automatic deduplication.

    Creating two counters with the same name raises on prometheus side, so
    this registry caches already-created metrics and returns the same object.
    """

    def __init__(self, name: str = "oracle", registry=None):
        self.name = name
        self.registry = registry or _default_registry
        self._counters: Dict[str, Any] = {}
        self._gauges: Dict[str, Any] = {}
        self._histograms: Dict[str, Any] = {}
        self._lock = threading.Lock()

    def counter(
        self,
        metric_name: str,
        description: str = "",
        labelnames: Sequence[str] = (),
    ) -> Optional[Any]:
        """Get or create a Prometheus Counter.

        Returns None if prometheus-client is not installed.
        """
        if not PROMETHEUS_AVAILABLE:
            return None
        key = f"{self.name}_{metric_name}"
        if key not in self._counters:
            with self._lock:
                if key not in self._counters:
                    self._counters[key] = _Counter(
                        key,
                        description or key,
                        labelnames=labelnames,
                        registry=self.registry,
                    )
        return self._counters[key]

    def gauge(
        self,
        metric_name: str,
        description: str = "",
        labelnames: Sequence[str] = (),
    ) -> Optional[Any]:
        """Get or create a Prometheus Gauge."""
        if not PROMETHEUS_AVAILABLE:
            return None
        key = f"{self.name}_{metric_name}"
        if key not in self._gauges:
            with self._lock:
                if key not in self._gauges:
                    self._gauges[key] = _Gauge(
                        key,
                        description or key,
                        labelnames=labelnames,
                        registry=self.registry,
                    )
        return self._gauges[key]

    def histogram(
        self,
        metric_name: str,
        description: str = "",
        buckets: Sequence[float] | None = None,
        labelnames: Sequence[str] = (),
    ) -> Optional[Any]:
        """Get or create a Prometheus Histogram."""
        if not PROMETHEUS_AVAILABLE:
            return None
        key = f"{self.name}_{metric_name}"
        if key not in self._histograms:
            with self._lock:
                if key not in self._histograms:
                    kwargs: Dict[str, Any] = {
                        "name": key,
                        "documentation": description or key,
                        "labelnames": labelnames,
                        "registry": self.registry,
                    }
                    if buckets is not None:
                        kwargs["buckets"] = buckets
                    self._histograms[key] = _Histogram(**kwargs)
        return self._histograms[key]


# ---------------------------------------------------------------------------
# Default registry
# ---------------------------------------------------------------------------

_default_registry_instance: Optional[MetricsRegistry] = None


def get_default_registry() -> MetricsRegistry:
    """Get the default metrics registry for the oracle service."""
    global _default_registry_instance
    if _default_registry_instance is None:
        _default_registry_instance = MetricsRegistry("oracle")
    return _default_registry_instance


# ---------------------------------------------------------------------------
# Metrics HTTP server
# ---------------------------------------------------------------------------

def start_metrics_server(port: int = 8000) -> bool:
    """Start the Prometheus metrics HTTP server.

    Idempotent — calling twice is safe.

    Args:
        port: Port to listen on.

    Returns:
        True if server was started, False if prometheus not available
        or server already running.
    """
    global _server_started
    if not PROMETHEUS_AVAILABLE:
        return False
    with _server_lock:
        if _server_started:
            return False
        try:
            _start_http_server(port)
            _server_started = True
            return True
        except Exception:
            return False


# ---------------------------------------------------------------------------
# Convenience wrapper — high-level API for ORACLE-specific metrics
# ---------------------------------------------------------------------------

_ORACLE_METRICS: Dict[str, Any] = {}
_ORACLE_METRICS_LOCK = threading.Lock()


def _oracle_reg():
    return get_default_registry()


def _get_or_create(name: str, factory):
    """Cache oracle-wide metric singletons."""
    if name not in _ORACLE_METRICS:
        with _ORACLE_METRICS_LOCK:
            if name not in _ORACLE_METRICS:
                _ORACLE_METRICS[name] = factory()
    return _ORACLE_METRICS[name]


def get_registry(port: Optional[int] = None) -> "MetricsRegistry":
    """Alias for get_default_registry — used by worker telemetry integration."""
    if port is not None:
        start_metrics_server(port)
    return get_default_registry()


class MetricsCollector:
    """High-level, no-API wrapper around the MetricsRegistry.

    Provides oracle-specific tracking methods:
    - task_completed(capability, success, duration_seconds)
    - task_failed(capability, error_type)
    - queue_depth(capability, depth)
    - active_tasks_inc/dec(capability)
    - retry(capability, reason)
    - llm_request(model, operation, duration_seconds)
    - llm_tokens(model, prompt_tokens, completion_tokens)
    - llm_error(model, error_type)
    - health_check(worker_role, duration_seconds)

    No-ops gracefully when prometheus-client is absent.
    """

    # -- Task metrics --

    @staticmethod
    def task_completed(capability: str, success: bool, duration_seconds: float) -> None:
        """Record a finished task (counter + histogram)."""
        r = _oracle_reg()
        counter = r.counter("task_total", labelnames=["capability", "status"])
        hist = r.histogram("task_duration_seconds",
                           buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0],
                           labelnames=["capability"])
        status = "success" if success else "failure"
        if counter:
            counter.labels(capability=capability, status=status).inc()
        if hist:
            hist.labels(capability=capability).observe(duration_seconds)

    @staticmethod
    def task_failed(capability: str, error_type: str) -> None:
        """Record a task failure."""
        r = _oracle_reg()
        counter = r.counter("task_failures_total", labelnames=["capability", "error_type"])
        if counter:
            counter.labels(capability=capability, error_type=error_type).inc()

    @staticmethod
    def queue_depth(capability: str, depth: int) -> None:
        """Set current queue depth for a capability."""
        r = _oracle_reg()
        gauge = r.gauge("queue_depth", labelnames=["capability"])
        if gauge:
            gauge.labels(capability=capability).set(depth)

    @staticmethod
    def active_tasks_inc(capability: str) -> None:
        r = _oracle_reg()
        gauge = r.gauge("active_tasks", labelnames=["capability"])
        if gauge:
            gauge.labels(capability=capability).inc()

    @staticmethod
    def active_tasks_dec(capability: str) -> None:
        r = _oracle_reg()
        gauge = r.gauge("active_tasks", labelnames=["capability"])
        if gauge:
            gauge.labels(capability=capability).dec()

    # -- Retry metrics --

    @staticmethod
    def retry(capability: str, reason: str) -> None:
        r = _oracle_reg()
        counter = r.counter("retry_total", labelnames=["capability", "reason"])
        if counter:
            counter.labels(capability=capability, reason=reason).inc()

    # -- LLM metrics --

    @staticmethod
    def llm_request(model: str, operation: str, duration_seconds: float) -> None:
        r = _oracle_reg()
        hist = r.histogram("llm_request_duration_seconds",
                           buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0, 60.0],
                           labelnames=["model", "operation"])
        if hist:
            hist.labels(model=model, operation=operation).observe(duration_seconds)

    @staticmethod
    def llm_tokens(model: str, prompt_tokens: int, completion_tokens: int) -> None:
        r = _oracle_reg()
        counter = r.counter("llm_tokens_total", labelnames=["model", "type"])
        if counter:
            counter.labels(model=model, type="prompt").inc(prompt_tokens)
            counter.labels(model=model, type="completion").inc(completion_tokens)

    @staticmethod
    def llm_error(model: str, error_type: str) -> None:
        r = _oracle_reg()
        counter = r.counter("llm_errors_total", labelnames=["model", "error_type"])
        if counter:
            counter.labels(model=model, error_type=error_type).inc()

    # -- Health --

    @staticmethod
    def health_check(worker_role: str, duration_seconds: float) -> None:
        r = _oracle_reg()
        hist = r.histogram("health_check_duration_seconds",
                           buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0],
                           labelnames=["worker_role"])
        if hist:
            hist.labels(worker_role=worker_role).observe(duration_seconds)


# ---------------------------------------------------------------------------
# Global collector singleton — compatible with worker.py `get_registry()` usage
# ---------------------------------------------------------------------------

_global_collector: Optional[MetricsCollector] = None
_global_collector_lock = threading.Lock()


def get_metrics_collector() -> MetricsCollector:
    """Get or create the global MetricsCollector."""
    global _global_collector
    if _global_collector is None:
        with _global_collector_lock:
            if _global_collector is None:
                _global_collector = MetricsCollector()
    return _global_collector
