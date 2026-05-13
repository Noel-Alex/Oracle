"""
Tests for oracle.telemetry logger module.

Covers:
  - JSON log output shape includes all required context fields
  - get_logger returns loggers by component name
  - log_error captures exception details
  - setup_json_logging configures the processors
"""

import json
import io
import sys
import pytest


class TestLoggerShape:
    """Verify that log output is valid JSON with expected fields."""

    def test_log_output_is_valid_json(self):
        """Every structlog line should be parseable JSON."""
        from oracle.telemetry.context import set_context, _ctx_var, TelemetryContext
        from oracle.telemetry.logger import get_logger, setup_json_logging

        setup_json_logging(service_name="test-service", level="INFO")

        with set_context(
            trace_id="test-trace-123",
            investigation_id="inv-test",
            worker_id="test-worker",
            service="test-service",
        ):
            logger = get_logger("test")
            # Redirect stdout to capture
            captured = io.StringIO()
            old_stdout = sys.stdout
            sys.stdout = captured
            try:
                logger.info("test_event", extra_field="hello")
            finally:
                sys.stdout = old_stdout

            output = captured.getvalue().strip()
            assert output, "Expected log output"
            parsed = json.loads(output)
            assert parsed["event"] == "test_event"
            assert parsed["extra_field"] == "hello"
            assert parsed["level"] == "info"
            assert "timestamp" in parsed

    def test_log_includes_telemetry_context(self):
        """Log lines must include trace_id, investigation_id, worker_id."""
        from oracle.telemetry.logger import get_logger, setup_json_logging

        setup_json_logging(service_name="test-service", level="INFO")

        from oracle.telemetry.context import set_context

        captured = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        try:
            with set_context(
                trace_id="ctx-trace",
                investigation_id="ctx-inv",
                task_id="ctx-task",
                document_id="ctx-doc",
                chunk_id="ctx-chunk",
                worker_id="ctx-worker",
            ):
                logger = get_logger("shape-test")
                logger.info("context_check")
        finally:
            sys.stdout = old_stdout

        output = captured.getvalue().strip()
        parsed = json.loads(output)
        assert parsed["trace_id"] == "ctx-trace"
        assert parsed["investigation_id"] == "ctx-inv"
        assert parsed["task_id"] == "ctx-task"
        assert parsed["document_id"] == "ctx-doc"
        assert parsed["chunk_id"] == "ctx-chunk"
        assert parsed["worker_id"] == "ctx-worker"

    def test_log_includes_service_name(self):
        """Service name from setup shows up in every log line."""
        from oracle.telemetry.logger import get_logger, setup_json_logging

        setup_json_logging(service_name="my-test-svc", level="INFO")

        captured = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        try:
            logger = get_logger("svc-test")
            logger.info("service_check")
        finally:
            sys.stdout = old_stdout

        output = captured.getvalue().strip()
        parsed = json.loads(output)
        assert parsed["service"] == "my-test-svc"


class TestGetLogger:
    def test_returns_logger(self):
        """get_logger returns a callable logger."""
        from oracle.telemetry.logger import get_logger
        logger = get_logger("unit-test")
        assert logger is not None
        assert callable(logger.info)

    def test_caches_by_component(self):
        """Same component returns same logger instance."""
        from oracle.telemetry.logger import get_logger
        a = get_logger("cache-test")
        b = get_logger("cache-test")
        assert a is b

    def test_different_components_different_loggers(self):
        """Different components get different logger instances."""
        from oracle.telemetry.logger import get_logger
        a = get_logger("comp-a")
        b = get_logger("comp-b")
        assert a is not b


class TestLogError:
    def test_log_error_captures_exception(self):
        """log_error includes error_type and error message."""
        from oracle.telemetry.logger import log_error, setup_json_logging
        setup_json_logging(service_name="test", level="DEBUG")

        captured = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        try:
            try:
                raise ValueError("something went wrong")
            except Exception as e:
                log_error(e, context={"detail": "test error"})
        finally:
            sys.stdout = old_stdout

        output = captured.getvalue().strip()
        # structlog emits to stdout as JSON
        lines = [line for line in output.split("\n") if line.strip()]
        # Find the error line (level == error)
        error_lines = []
        for line in lines:
            try:
                parsed = json.loads(line)
                if parsed.get("level") == "error":
                    error_lines.append(parsed)
            except json.JSONDecodeError:
                continue

        assert len(error_lines) >= 1
        parsed = error_lines[0]
        assert parsed["error_type"] == "ValueError"
        assert "something went wrong" in parsed.get("error", "")
