"""
ORACLE Telemetry Tracing -- OpenTelemetry trace helpers (optional).

When opentelemetry-sdk is installed, this module provides distributed
tracing that carries trace_id across component boundaries (NATS messages,
HTTP calls, async functions).

When opentelemetry is NOT installed, all functions are no-ops so the
rest of the codebase can import this unconditionally.

Usage:
    from oracle.telemetry.tracing import setup_tracing, start_span

    setup_tracing(service_name="worker", exporter="console")  # or "otlp"
    with start_span("parse_document") as span:
        span.set_attribute("file_path", path)
        result = parse(path)
"""
from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import TYPE_CHECKING, Iterator, Optional

logger = logging.getLogger(__name__)

_OTEL_AVAILABLE = False

if TYPE_CHECKING:
    from opentelemetry.trace import Span  # noqa: F401

try:
    from opentelemetry import trace
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import (
        BatchSpanProcessor,
        ConsoleSpanExporter,
    )
    _OTEL_AVAILABLE = True
except ImportError:
    pass


def setup_tracing(service_name: str = "oracle", exporter: str = "console") -> None:
    """Set up OpenTelemetry tracing for the process.

    Args:
        service_name: Service name reported to the tracer.
        exporter: "console" for stdout (dev), "otlp" for collector endpoint.
    """
    if not _OTEL_AVAILABLE:
        logger.warning("opentelemetry-sdk not installed, tracing disabled")
        return

    provider = TracerProvider()
    trace.set_tracer_provider(provider)

    if exporter == "console":
        provider.add_span_processor(
            BatchSpanProcessor(ConsoleSpanExporter())
        )
    elif exporter == "otlp":
        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
                OTLPSpanExporter,
            )
            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter())
            )
            logger.info("otlp_tracing_configured service=%s", service_name)
        except ImportError:
            logger.warning("opentelemetry-exporter-otlp not installed, falling back to console")
            provider.add_span_processor(
                BatchSpanProcessor(ConsoleSpanExporter())
            )
    else:
        logger.warning("unknown_tracing_exporter type=%s", exporter)
        return

    logger.info("tracing_initialized service=%s exporter=%s", service_name, exporter)


@contextmanager
def start_span(span_name: str, **attributes: object) -> Iterator[object]:
    """Create and manage a trace span.

    Usage:
        with start_span("parse_pdf", file_path=path) as span:
            span.set_attribute("page_count", pages)
            result = do_parse()

    Returns a no-op context manager when OpenTelemetry is not installed.
    """
    if not _OTEL_AVAILABLE:
        yield None
        return

    tracer = trace.get_tracer("oracle")
    with tracer.start_as_current_span(span_name) as span:
        for key, value in attributes.items():
            span.set_attribute(key, str(value) if value is not None else "")
        yield span


def get_trace_id() -> str:
    """Return the current OpenTelemetry span's trace_id in hex format."""
    if not _OTEL_AVAILABLE:
        return ""
    current = trace.get_current_span()
    if current.is_recording():
        return format(current.get_span_context().trace_id, "032x")[:16]
    return ""
