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
