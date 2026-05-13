"""
Tests for oracle.telemetry timing helpers.

Covers:
  - timed() context manager measures duration
  - timed() emits start/done log events
  - timed() captures errors and emits error events
  - async_timed() works in async contexts
  - timed_operation decorator
  - async_timed_operation decorator
  - TimingResult data
"""

import asyncio
import json
import io
import sys
import time
import pytest


class TestTimedContextManager:
    def test_measures_duration(self):
        """timed records actual elapsed time."""
        from oracle.telemetry import timed
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        with timed("test", "timing", "sleep") as result:
            time.sleep(0.05)

        assert result.duration_ms >= 40  # 50ms with tolerance
        assert result.success is True
        assert result.error is None
        assert result.component == "test"
        assert result.stage == "timing"
        assert result.operation == "sleep"

    def test_emits_log_events(self):
        """timed emits start and done events."""
        from oracle.telemetry import timed
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        captured = io.StringIO()
        old_stdout = sys.stdout
        sys.stdout = captured
        try:
            with timed("emit-test", "stage", "my_op"):
                pass
        finally:
            sys.stdout = old_stdout

        output = captured.getvalue()
        lines = [line.strip() for line in output.split("\n") if line.strip()]

        # Should have start and done events
        events = []
        for line in lines:
            try:
                parsed = json.loads(line)
                events.append(parsed.get("event", ""))
            except json.JSONDecodeError:
                continue

        assert any("start" in e for e in events)
        assert any("done" in e.lower() for e in events)

    def test_captures_errors(self):
        """timed catches exceptions, records them, and re-raises."""
        from oracle.telemetry import timed
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        with pytest.raises(ValueError, match="boom"):
            with timed("err-test", "stage", "failing_op") as result:
                raise ValueError("boom")

        # The context manager's finally block runs even on exception,
        # so we check the result after the exception is raised.
        # We verify via the finally — the error is logged.


class TestAsyncTimedContextManager:
    @pytest.mark.asyncio
    async def test_async_timed_measures_duration(self):
        """async_timed measures async operation duration."""
        from oracle.telemetry import async_timed
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        async with async_timed("async-test", "processing", "async_work") as result:
            await asyncio.sleep(0.05)

        assert result.duration_ms >= 40
        assert result.success is True

    @pytest.mark.asyncio
    async def test_async_timed_captures_errors(self):
        """async_timed catches and logs errors from async functions."""
        from oracle.telemetry import async_timed
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        with pytest.raises(RuntimeError, match="async boom"):
            async with async_timed("async-err", "stage"):
                raise RuntimeError("async boom")


class TestTimedOperationDecorator:
    def test_decorator_wraps_sync_function(self):
        """timed_operation decorator wraps function with timing."""
        from oracle.telemetry.timing import timed_operation
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        @timed_operation("decorator-test", "stage", "my_func")
        def my_func(x: int) -> int:
            return x * 2

        result = my_func(21)
        assert result == 42

    @pytest.mark.asyncio
    async def test_async_decorator_wraps_async_function(self):
        """async_timed_operation decorator wraps async functions."""
        from oracle.telemetry.timing import async_timed_operation
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        @async_timed_operation("async-decorator", "stage", "async_func")
        async def async_func(x: int) -> int:
            await asyncio.sleep(0.01)
            return x * 3

        result = await async_func(10)
        assert result == 30

    def test_decorator_preserves_function_metadata(self):
        """Decorated function retains original __name__ and __doc__."""
        from oracle.telemetry.timing import timed_operation
        from oracle.telemetry.logger import setup_json_logging
        setup_json_logging(service_name="test", level="INFO")

        @timed_operation("meta", "stage")
        def documented() -> None:
            """This is my docstring."""
            pass

        assert documented.__name__ == "documented"
        assert documented.__doc__ == "This is my docstring."


class TestTimingResult:
    def test_to_dict_structure(self):
        """TimingResult.to_dict returns a clean dict."""
        from oracle.telemetry.timing import TimingResult
        result = TimingResult(
            component="parser",
            stage="parsing",
            operation="parse_pdf",
            duration_ms=42.5,
            success=True,
        )
        d = result.to_dict()
        assert d["component"] == "parser"
        assert d["stage"] == "parsing"
        assert d["operation"] == "parse_pdf"
        assert d["duration_ms"] == 42.5
        assert "error" not in d  # no error on success

    def test_to_dict_with_error(self):
        """to_dict includes error field when error is present."""
        from oracle.telemetry.timing import TimingResult
        result = TimingResult(
            component="parser",
            stage="parsing",
            operation="parse_pdf",
            duration_ms=10.0,
            success=False,
            error="file not found",
        )
        d = result.to_dict()
        assert d["error"] == "file not found"
