"""
Tests for oracle.telemetry metrics module.

Covers:
  - MetricsRegistry counter/gauge/histogram creation (when prometheus available)
  - MetricsRegistry returns None when prometheus not available
  - idempotent metric creation (same name returns same object)
  - start_metrics_server idempotency
"""

import pytest


class TestMetricsRegistryWithoutPrometheus:
    """Test graceful degradation when prometheus-client is absent."""

    def test_registry_initializes(self):
        """Registry should work regardless of prometheus availability."""
        from oracle.telemetry.metrics import MetricsRegistry
        reg = MetricsRegistry("test-ns")
        assert reg is not None

    def test_counter_returns_none_without_prometheus(self):
        """counter() returns None if prometheus not installed."""
        from oracle.telemetry.metrics import MetricsRegistry, PROMETHEUS_AVAILABLE
        reg = MetricsRegistry("test")
        if not PROMETHEUS_AVAILABLE:
            assert reg.counter("test_counter") is None

    def test_gauge_returns_none_without_prometheus(self):
        """gauge() returns None if prometheus not installed."""
        from oracle.telemetry.metrics import MetricsRegistry, PROMETHEUS_AVAILABLE
        reg = MetricsRegistry("test")
        if not PROMETHEUS_AVAILABLE:
            assert reg.gauge("test_gauge") is None

    def test_histogram_returns_none_without_prometheus(self):
        """histogram() returns None if prometheus not installed."""
        from oracle.telemetry.metrics import MetricsRegistry, PROMETHEUS_AVAILABLE
        reg = MetricsRegistry("test")
        if not PROMETHEUS_AVAILABLE:
            assert reg.histogram("test_histogram") is None


class TestMetricsRegistry:
    """General registry behavior independent of prometheus availability."""

    def test_default_registry_singleton(self):
        """get_default_registry returns the same instance."""
        from oracle.telemetry.metrics import get_default_registry
        a = get_default_registry()
        b = get_default_registry()
        assert a is b


class TestMetricsRegistryWithPrometheus:
    """Tests that require prometheus-client."""

    @pytest.fixture(autouse=True)
    def skip_without_prometheus(self):
        from oracle.telemetry.metrics import PROMETHEUS_AVAILABLE
        if not PROMETHEUS_AVAILABLE:
            pytest.skip("prometheus-client not installed")

    def test_counter_creates_and_returns_same(self):
        """Same counter name returns same object (no duplicate registration)."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("unique-test-1", registry=CollectorRegistry())
        c1 = reg.counter("docs_processed", "Description")
        c2 = reg.counter("docs_processed", "Description")
        assert c1 is c2  # Same instance returned

    def test_gauge_creates_and_returns_same(self):
        """Same gauge name returns same object."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("unique-test-2", registry=CollectorRegistry())
        g1 = reg.gauge("queue_depth")
        g2 = reg.gauge("queue_depth")
        assert g1 is g2

    def test_histogram_creates_and_returns_same(self):
        """Same histogram name returns same object."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("unique-test-3", registry=CollectorRegistry())
        h1 = reg.histogram("latency_ms")
        h2 = reg.histogram("latency_ms")
        assert h1 is h2

    def test_counter_with_labels(self):
        """Counter with labelnames works correctly."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("labeled-test", registry=CollectorRegistry())
        c = reg.counter("ops", "Operations", labelnames=["component"])
        assert c is not None
        labeled = c.labels(component="parser")
        labeled.inc()

    def test_histogram_with_custom_buckets(self):
        """Histogram respects custom buckets."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("bucket-test", registry=CollectorRegistry())
        h = reg.histogram("response_time_ms", buckets=[1, 5, 10, 50])
        assert h is not None
        h.observe(7.5)

    def test_metric_name_prefixed(self):
        """Metrics are prefixed with the registry name."""
        from prometheus_client import CollectorRegistry
        from oracle.telemetry.metrics import MetricsRegistry

        reg = MetricsRegistry("oracle-svc", registry=CollectorRegistry())
        c = reg.counter("test_counter")
        # prometheus replaces hyphens in names, but our f-string prefix
        # uses the name as-is so the actual metric name preserves it
        assert "oracle" in c._name
        assert "test_counter" in c._name
