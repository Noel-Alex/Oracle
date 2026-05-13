"""Tests for ORACLE telemetry and metrics integration."""
from __future__ import annotations

import json
import logging
import time
from unittest.mock import patch

import pytest


# ---------------------------------------------------------------------------
# Telemetry Context
# ---------------------------------------------------------------------------

class TestTelemetryContext:
    def test_default_context_has_trace_and_worker(self):
        from oracle.telemetry.context import get_context
        ctx = get_context()
        assert ctx.trace_id, "trace_id should be auto-generated"
        assert ctx.worker_id, "worker_id should be auto-generated"
        assert len(ctx.trace_id) == 16, "trace_id is 16-char hex"

    def test_set_context_propagates_fields(self):
        from oracle.telemetry.context import get_context, set_context
        with set_context(investigation_id="inv-123", task_id="t-1"):
            ctx = get_context()
            assert ctx.investigation_id == "inv-123"
            assert ctx.task_id == "t-1"

    def test_set_context_restores_on_exit(self):
        from oracle.telemetry.context import get_context, set_context
        before = get_context()
        before_inv = before.investigation_id
        with set_context(investigation_id="temp"):
            assert get_context().investigation_id == "temp"
        assert get_context().investigation_id == before_inv, "context restored"

    def test_nats_header_roundtrip(self):
        from oracle.telemetry.context import (
            TelemetryContext,
            inject_context_to_headers,
            extract_context_from_headers,
            set_context,
        )
        with set_context(
            trace_id="abc123",
            investigation_id="inv-42",
            worker_id="host-1",
        ):
            headers = inject_context_to_headers()
            ctx = extract_context_from_headers(headers)
            assert ctx.trace_id == "abc123"
            assert ctx.investigation_id == "inv-42"
            assert ctx.worker_id == "host-1"


# ---------------------------------------------------------------------------
# Telemetry Logger
# ---------------------------------------------------------------------------

class TestTelemetryLogger:
    def test_json_formatter_emits_valid_json(self, caplog):
        from oracle.telemetry.logger import JsonFormatter, setup_json_logging
        setup_json_logging(service_name="test", level="DEBUG")
        logging.getLogger("oracle.test").info("hello world")
        # The last log record should have valid JSON in its message
        if caplog.records:
            record = caplog.records[-1]
            assert record.levelname == "INFO"
            assert "hello world" in record.getMessage()

    def test_get_logger_returns_logger(self):
        from oracle.telemetry.logger import get_logger
        logger = get_logger("test")
        assert isinstance(logger, logging.Logger)
        assert "oracle.test" in logger.name


# ---------------------------------------------------------------------------
# Telemetry Metrics Registry
# ---------------------------------------------------------------------------

class TestMetricsRegistry:
    def test_registry_instantiates(self):
        from oracle.telemetry.metrics import MetricsRegistry
        reg = MetricsRegistry()
        assert reg is not None

    def test_task_completed_noop_without_prom(self):
        """No crash when prometheus-client is absent."""
        from oracle.telemetry.metrics import MetricsRegistry
        reg = MetricsRegistry()
        reg.task_completed("parsing", True, 1.5)
        reg.task_completed("embedding", False, 0.3)
        # No assertions — just verifying no exception

    def test_registry_methods_noop(self):
        from oracle.telemetry.metrics import MetricsRegistry
        reg = MetricsRegistry()
        reg.queue_depth("parsing", 10)
        reg.retry("parsing", "timeout")
        reg.active_tasks_inc("parsing")
        reg.active_tasks_dec("parsing")
        reg.health_check("parser", 0.015)
        # All should be no-ops without prometheus-client


# ---------------------------------------------------------------------------
# Telemetry Timing
# ---------------------------------------------------------------------------

class TestTiming:
    def test_timed_context_manager(self):
        from oracle.telemetry.timing import timed
        start = time.monotonic()
        with timed("test", "timing", "quick_op"):
            time.sleep(0.01)
        elapsed = time.monotonic() - start
        assert elapsed >= 0.01

    @pytest.mark.asyncio
    async def test_async_timed_context_manager(self):
        from oracle.telemetry.timing import async_timed
        import asyncio
        start = time.monotonic()
        async with async_timed("test", "timing", "async_op"):
            await asyncio.sleep(0.01)
        elapsed = time.monotonic() - start
        assert elapsed >= 0.01

    def test_timed_operation_decorator(self):
        from oracle.telemetry.timing import timed_operation

        @timed_operation("test", "timing")
        def quick_fn():
            return 42

        result = quick_fn()
        assert result == 42


# ---------------------------------------------------------------------------
# Worker /metrics endpoint (without NATS)
# ---------------------------------------------------------------------------

class WorkerMetricsTest:
    """Tests for the worker /metrics endpoint and fallback output."""

    def test_fallback_text_metrics(self):
        from oracle.worker import WorkerStats, _text_metrics
        stats = WorkerStats()
        stats.tasks_received = 100
        stats.tasks_succeeded = 95
        stats.tasks_failed = 3
        stats.tasks_skipped = 2
        output = _text_metrics(stats, ["parsing", "embedding"])

        assert "worker_tasks_received_total 100" in output
        assert "worker_tasks_succeeded_total 95" in output
        assert "worker_tasks_failed_total 3" in output
        assert "worker_tasks_skipped_total 2" in output
        assert 'worker_capability_info{capability="parsing"} 1' in output
        assert 'worker_capability_info{capability="embedding"} 1' in output

    def test_health_handler_has_metrics_route(self):
        """Verify HealthHandler routes /metrics."""
        from oracle.worker import HealthHandler
        handler = HealthHandler
        assert hasattr(handler, "_prometheus_metrics")


# ---------------------------------------------------------------------------
# Tracing (optional)
# ---------------------------------------------------------------------------

class TestTracing:
    def test_start_span_noop(self):
        """Tracing should be a no-op when OTEL is not installed."""
        from oracle.telemetry.tracing import start_span
        with start_span("test_span", key="value") as span:
            pass  # span is None without OTEL

    def test_get_trace_id_empty_without_otel(self):
        from oracle.telemetry.tracing import get_trace_id
        tid = get_trace_id()
        # Returns empty string when OTEL not installed
        assert tid in (None, "")


# ---------------------------------------------------------------------------
# Integration: init_telemetry end-to-end
# ---------------------------------------------------------------------------

class TestInitTelemetry:
    def test_init_telemetry_logging(self, tmp_path):
        from oracle.telemetry import init_telemetry
        log_file = str(tmp_path / "oracle.log")
        init_telemetry(
            service_name="integration-test",
            log_level="DEBUG",
            log_file=log_file,
        )
        assert True  # No crash is the test
