"""
ORACLE Telemetry Timing — Sync and async timing helpers.

Provides context managers and decorators for measuring operation duration.
Timing data is emitted via structured JSON logging and optionally recorded
as a Prometheus histogram metric.

Usage:
    from oracle.telemetry import timed, async_timed

    # Sync timing
    with timed("parser", "parsing") as result:
        doc = parse_pdf(path)
    print(result.duration_ms)  # 42.5

    # Async timing
    async def process():
        async with async_timed("embedding", "vector_store") as r:
            vecs = await embed(chunks)
        print(r.duration_ms)
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from functools import wraps
from typing import Any, Callable, Optional, TypeVar, Awaitable

from oracle.telemetry.context import set_context, get_context
from oracle.telemetry.logger import get_logger, log_error


@dataclass
class TimingResult:
    """Result of a timed operation."""
    component: str
    stage: str
    operation: str
    duration_ms: float
    success: bool = True
    error: Optional[str] = None

    def to_dict(self) -> dict:
        d = {
            "component": self.component,
            "stage": self.stage,
            "operation": self.operation,
            "duration_ms": round(self.duration_ms, 2),
        }
        if self.error:
            d["error"] = self.error
        return d


# ---------------------------------------------------------------------------
# Sync timing — context manager
# ---------------------------------------------------------------------------

@contextmanager
def timed(component: str, stage: str, operation: str = ""):
    """Context manager that times a synchronous operation.

    Automatically sets the telemetry context for the duration and logs
    start/complete/error events with duration_ms.

    Yields a TimingResult that gets populated with the measured duration.

    Usage:
        with timed("parser", "parsing", "parse_pdf") as result:
            doc = parse_pdf(path)
        logger.info("document_parsed", duration_ms=result.duration_ms)
    """
    start = time.monotonic()
    ctx_fields = {"service": component, "stage": stage}
    op = operation or f"{component}.{stage}"

    logger = get_logger(component)
    logger.info(f"{op}_start", operation=op, component=component, stage=stage)

    result = TimingResult(
        component=component,
        stage=stage,
        operation=op,
        duration_ms=0.0,
    )

    try:
        with set_context(**ctx_fields):
            yield result
        result.success = True
    except Exception as e:
        result.success = False
        result.error = str(e)
        log_error(e, context={"operation": op, "component": component})
        raise
    finally:
        result.duration_ms = (time.monotonic() - start) * 1000
        log_event = f"{op}_done" if result.success else f"{op}_error"
        logger.info(
            log_event,
            operation=op,
            component=component,
            stage=stage,
            duration_ms=round(result.duration_ms, 2),
            success=result.success,
            error=result.error,
        )


# ---------------------------------------------------------------------------
# Async timing — context manager
# ---------------------------------------------------------------------------

@asynccontextmanager
async def async_timed(component: str, stage: str, operation: str = ""):
    """Async context manager that times an asynchronous operation.

    Same behavior as timed() but works inside async functions.

    Usage:
        async with async_timed("embedding", "vector_store", "upsert") as result:
            await qdrant_client.upsert(points)
    """
    start = time.monotonic()
    ctx_fields = {"service": component, "stage": stage}
    op = operation or f"{component}.{stage}"

    logger = get_logger(component)
    logger.info(f"{op}_start", operation=op, component=component, stage=stage)

    result = TimingResult(
        component=component,
        stage=stage,
        operation=op,
        duration_ms=0.0,
    )

    try:
        with set_context(**ctx_fields):
            yield result
        result.success = True
    except Exception as e:
        result.success = False
        result.error = str(e)
        log_error(e, context={"operation": op, "component": component})
        raise
    finally:
        result.duration_ms = (time.monotonic() - start) * 1000
        log_event = f"{op}_done" if result.success else f"{op}_error"
        logger.info(
            log_event,
            operation=op,
            component=component,
            stage=stage,
            duration_ms=round(result.duration_ms, 2),
            success=result.success,
            error=result.error,
        )


# ---------------------------------------------------------------------------
# Decorator forms
# ---------------------------------------------------------------------------

T = TypeVar("T")


def timed_operation(component: str, stage: str, operation: str = ""):
    """Decorator that wraps a sync function with timing.

    Usage:
        @timed_operation("parser", "parsing", "parse_pdf")
        def parse_pdf(path: str) -> Document:
            ...
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args, **kwargs):
            op = operation or func.__name__
            with timed(component, stage, op) as result:
                return func(*args, **kwargs)
        return wrapper
    return decorator


def async_timed_operation(component: str, stage: str, operation: str = ""):
    """Decorator that wraps an async function with timing.

    Usage:
        @async_timed_operation("embedding", "vector_store", "upsert")
        async def upsert_points(points):
            ...
    """
    def decorator(func: Callable[..., Awaitable[T]]) -> Callable[..., Awaitable[T]]:
        @wraps(func)
        async def wrapper(*args, **kwargs):
            op = operation or func.__name__
            async with async_timed(component, stage, op) as result:
                return await func(*args, **kwargs)
        return wrapper
    return decorator
