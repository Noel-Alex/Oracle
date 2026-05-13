"""
Tests for oracle.telemetry context propagation.

Covers:
  - TelemetryContext data model (defaults, to_dict, copy)
  - get_context with defaults
  - set_context context manager
  - fork_context
  - Context isolation (nested contexts)
  - NATS header inject/extract
"""

import pytest
from oracle.telemetry.context import (
    TelemetryContext,
    set_context,
    get_context,
    fork_context,
    inject_context_to_headers,
    extract_context_from_headers,
    _default_trace_id,
    _default_worker_id,
)


# ---------------------------------------------------------------------------
# TelemetryContext data model
# ---------------------------------------------------------------------------

class TestTelemetryContext:
    def test_default_values(self):
        """All fields default to empty string."""
        ctx = TelemetryContext()
        assert ctx.trace_id == ""
        assert ctx.task_id == ""
        assert ctx.investigation_id == ""
        assert ctx.document_id == ""
        assert ctx.chunk_id == ""
        assert ctx.worker_id == ""
        assert ctx.service == ""
        assert ctx.stage == ""

    def test_to_dict_omits_empty(self):
        """to_dict should only include non-empty fields."""
        ctx = TelemetryContext(investigation_id="inv-123", worker_id="w-1")
        d = ctx.to_dict()
        assert d == {"investigation_id": "inv-123", "worker_id": "w-1"}

    def test_to_dict_all_fields(self):
        """to_dict includes all fields when set."""
        ctx = TelemetryContext(
            trace_id="abc",
            task_id="t-1",
            investigation_id="inv-1",
            document_id="doc-1",
            chunk_id="ch-1",
            worker_id="w-1",
            service="parser",
            stage="parsing",
        )
        d = ctx.to_dict()
        assert len(d) == 8

    def test_copy_with_overrides(self):
        """copy returns a new context with overridden fields."""
        ctx = TelemetryContext(trace_id="old", investigation_id="inv-1")
        new = ctx.copy(trace_id="new", task_id="t-2")
        assert ctx.trace_id == "old"  # original unchanged
        assert new.trace_id == "new"
        assert new.investigation_id == "inv-1"  # carried over
        assert new.task_id == "t-2"

    def test_frozen(self):
        """TelemetryContext is immutable."""
        ctx = TelemetryContext(trace_id="abc")
        with pytest.raises((AttributeError, TypeError)):
            ctx.trace_id = "xyz"  # frozen dataclass


# ---------------------------------------------------------------------------
# Context variable propagation
# ---------------------------------------------------------------------------

class TestContextPropagation:
    def _fresh_context_var(self):
        """Helper to ensure clean state between tests."""
        import oracle.telemetry.context as ctx_mod
        ctx_mod._ctx_var.set(TelemetryContext())

    def test_get_context_creates_defaults(self):
        """get_context returns a context with auto-generated trace_id and worker_id."""
        self._fresh_context_var()
        ctx = get_context()
        assert ctx.trace_id != ""
        assert len(ctx.trace_id) == 16
        assert ctx.worker_id != ""

    def test_set_context_temporarily_replaces_fields(self):
        """set_context overrides fields only within the context manager."""
        self._fresh_context_var()
        before = get_context()
        orig_trace = before.trace_id

        with set_context(investigation_id="inv-123", task_id="task-456"):
            ctx = get_context()
            assert ctx.investigation_id == "inv-123"
            assert ctx.task_id == "task-456"
            # trace_id should be preserved from outer context
            assert ctx.trace_id == orig_trace

        after = get_context()
        assert after.investigation_id == ""
        assert after.task_id == ""
        # Original context restored
        assert after.trace_id == orig_trace

    def test_nested_contexts(self):
        """Nested set_context scopes stack and unwind correctly."""
        self._fresh_context_var()

        with set_context(investigation_id="inv-outer"):
            assert get_context().investigation_id == "inv-outer"

            with set_context(investigation_id="inv-inner", document_id="doc-1"):
                ctx = get_context()
                assert ctx.investigation_id == "inv-inner"
                assert ctx.document_id == "doc-1"

            # Back to outer
            assert get_context().investigation_id == "inv-outer"
            assert get_context().document_id == ""

    def test_set_context_preserves_unset_fields(self):
        """Fields not explicitly overridden are preserved."""
        self._fresh_context_var()

        with set_context(trace_id="my-trace"):
            with set_context(task_id="t-1"):
                ctx = get_context()
                assert ctx.trace_id == "my-trace"
                assert ctx.task_id == "t-1"

    def test_fork_context_with_arbitrary_kwargs(self):
        """fork_context accepts any TelemetryContext field name."""
        self._fresh_context_var()

        with fork_context(service="parser", stage="chunking"):
            ctx = get_context()
            assert ctx.service == "parser"
            assert ctx.stage == "chunking"


# ---------------------------------------------------------------------------
# NATS header helpers
# ---------------------------------------------------------------------------

class TestNATSHeaders:
    def test_inject_context_to_headers(self):
        """inject_context_to_headers returns non-empty fields only."""
        import oracle.telemetry.context as ctx_mod
        ctx_mod._ctx_var.set(
            TelemetryContext(
                trace_id="abc123",
                investigation_id="inv-1",
                worker_id="w-1",
            )
        )
        headers = inject_context_to_headers()
        assert headers["trace_id"] == "abc123"
        assert headers["investigation_id"] == "inv-1"
        assert headers["worker_id"] == "w-1"
        assert "task_id" not in headers  # empty, omitted

    def test_extract_context_from_headers(self):
        """extract_context_from_headers decodes headers into TelemetryContext."""
        headers = {
            "trace_id": "abc",
            "investigation_id": "inv-1",
            "task_id": "t-1",
            "document_id": "doc-1",
            "chunk_id": "ch-1",
            "worker_id": "w-1",
            "service": "parser",
            "stage": "parsing",
        }
        ctx = extract_context_from_headers(headers)
        assert ctx.trace_id == "abc"
        assert ctx.investigation_id == "inv-1"
        assert ctx.task_id == "t-1"
        assert ctx.document_id == "doc-1"
        assert ctx.chunk_id == "ch-1"
        assert ctx.worker_id == "w-1"
        assert ctx.service == "parser"
        assert ctx.stage == "parsing"

    def test_extract_ignores_unknown_headers(self):
        """Unknown header keys are ignored."""
        headers = {
            "trace_id": "abc",
            "content_type": "application/json",
            "x_custom": "value",
        }
        ctx = extract_context_from_headers(headers)
        assert ctx.trace_id == "abc"
        assert ctx.to_dict() == {"trace_id": "abc"}


# ---------------------------------------------------------------------------
# Default ID generators
# ---------------------------------------------------------------------------

class TestDefaultGenerators:
    def test_trace_id_length(self):
        assert len(_default_trace_id()) == 16

    def test_trace_id_uniqueness(self):
        ids = {_default_trace_id() for _ in range(100)}
        assert len(ids) == 100

    def test_worker_id_format(self):
        wid = _default_worker_id()
        assert "-" in wid
        hostname, pid = wid.rsplit("-", 1)
        assert hostname  # non-empty
        assert pid.isdigit()
