"""
ORACLE Telemetry Context Propagation

Provides a context variable system for carrying telemetry attributes across
function calls, async tasks, and component boundaries.

Supported context fields:
  - trace_id: Unique identifier for the current trace/request
  - task_id: Task from the kanban board or task queue
  - investigation_id: Investigation the work belongs to
  - document_id: Document currently being processed
  - chunk_id: Chunk within a document
  - worker_id: Worker hostname/process identifier
  - service: Logical service/component name
  - stage: Pipeline stage name

Context propagates automatically through:
  - synchronous function calls (via contextvars)
  - async functions (automatically carried by asyncio)
  - NATS message headers (via inject/extract helpers)
"""

from __future__ import annotations

import os
import uuid
import socket
import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict, replace
from typing import Dict, Optional

# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TelemetryContext:
    """Immutable telemetry context carried through the request lifecycle."""

    trace_id: str = ""
    task_id: str = ""
    investigation_id: str = ""
    document_id: str = ""
    chunk_id: str = ""
    worker_id: str = ""
    service: str = ""
    stage: str = ""

    def to_dict(self) -> Dict[str, str]:
        """Convert to flat dict, omitting empty values."""
        return {k: v for k, v in asdict(self).items() if v}

    def copy(self, **overrides) -> "TelemetryContext":
        """Return a copy with specified fields overridden."""
        return replace(self, **overrides)


# ---------------------------------------------------------------------------
# Context variable storage
# ---------------------------------------------------------------------------

_ctx_var: contextvars.ContextVar[TelemetryContext] = contextvars.ContextVar(
    "oracle_telemetry_context"
)


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

def _default_worker_id() -> str:
    """Build a unique worker identifier from hostname and PID."""
    return f"{socket.gethostname()}-{os.getpid()}"


def _default_trace_id() -> str:
    """Generate a new trace ID (16-char hex)."""
    return uuid.uuid4().hex[:16]


def _get_or_create_context() -> TelemetryContext:
    """Return the current context, creating a default if none exists."""
    try:
        ctx = _ctx_var.get()
        # Fill in defaults for empty fields
        needs_defaults = False
        defaults = {}
        if not ctx.trace_id:
            defaults["trace_id"] = _default_trace_id()
            needs_defaults = True
        if not ctx.worker_id:
            defaults["worker_id"] = _default_worker_id()
            needs_defaults = True
        if needs_defaults:
            ctx = ctx.copy(**defaults)
            _ctx_var.set(ctx)
        return ctx
    except LookupError:
        # No context set — create a fresh default context
        ctx = TelemetryContext(
            trace_id=_default_trace_id(),
            worker_id=_default_worker_id(),
        )
        _ctx_var.set(ctx)
        return ctx


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_context() -> TelemetryContext:
    """Return the current telemetry context.

    If no context has been set, returns a default context with
    auto-generated trace_id and worker_id.
    """
    return _get_or_create_context()


@contextmanager
def set_context(
    *,
    trace_id: Optional[str] = None,
    task_id: Optional[str] = None,
    investigation_id: Optional[str] = None,
    document_id: Optional[str] = None,
    chunk_id: Optional[str] = None,
    worker_id: Optional[str] = None,
    service: Optional[str] = None,
    stage: Optional[str] = None,
):
    """Temporarily set telemetry context fields within this scope.

    Usage:
        with set_context(investigation_id="inv-123", task_id="task-456"):
            do_work()  # logs here include those fields
    """
    ctx = _get_or_create_context()
    overrides = {}
    if trace_id is not None:
        overrides["trace_id"] = trace_id
    if task_id is not None:
        overrides["task_id"] = task_id
    if investigation_id is not None:
        overrides["investigation_id"] = investigation_id
    if document_id is not None:
        overrides["document_id"] = document_id
    if chunk_id is not None:
        overrides["chunk_id"] = chunk_id
    if worker_id is not None:
        overrides["worker_id"] = worker_id
    if service is not None:
        overrides["service"] = service
    if stage is not None:
        overrides["stage"] = stage

    if overrides:
        new_ctx = ctx.copy(**overrides)
        token = _ctx_var.set(new_ctx)
        try:
            yield new_ctx
        finally:
            _ctx_var.reset(token)
    else:
        yield ctx


@contextmanager
def fork_context(**overrides):
    """Create a forked context with overrides, restored on exit.

    Unlike set_context, this accepts any keyword argument and sets it
    directly on TelemetryContext (useful for internal code).
    """
    ctx = _get_or_create_context()
    new_ctx = ctx.copy(**overrides)
    token = _ctx_var.set(new_ctx)
    try:
        yield new_ctx
    finally:
        _ctx_var.reset(token)


# ---------------------------------------------------------------------------
# NATS message header helpers
# ---------------------------------------------------------------------------

_CTX_HEADERS = {
    "trace_id",
    "task_id",
    "investigation_id",
    "document_id",
    "chunk_id",
    "worker_id",
    "service",
    "stage",
}


def inject_context_to_headers() -> Dict[str, str]:
    """Encode the current context into NATS-friendly headers."""
    ctx = get_context()
    return ctx.to_dict()


def extract_context_from_headers(headers: Dict[str, str]) -> TelemetryContext:
    """Decode context from NATS-style headers into a TelemetryContext."""
    filtered = {k: v for k, v in headers.items() if k in _CTX_HEADERS}
    return TelemetryContext(**filtered)
