"""
ORACLE Telemetry Logger — Structured JSON logging with context injection.

Builds on structlog to produce JSON log lines that always include the current
TelemetryContext fields (trace_id, task_id, investigation_id, etc.).

Usage:
    from oracle.telemetry import setup_json_logging, get_logger, log_error

    setup_json_logging(service_name="parser", level="INFO")

    logger = get_logger("parser")
    logger.info("parsing_document", doc_id="doc-123")

    try:
        risky_operation()
    except Exception as e:
        log_error(e, context={"operation": "risky_operation"})
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, Optional

import structlog
import structlog.contextvars as ctx_vars

# ---------------------------------------------------------------------------
# Logger cache
# ---------------------------------------------------------------------------

_loggers: Dict[str, Any] = {}


def get_logger(component: str = ""):
    """Get a structlog logger for the named component.

    The logger automatically merges the current TelemetryContext into every
    log line. Extra keyword arguments are included in the JSON output.

    Usage:
        logger = get_logger("parser")
        logger.info("file_parsed", path="doc.pdf", pages=42)

    Every log line will include telemetry context fields automatically.
    """
    if component in _loggers:
        return _loggers[component]

    result = structlog.get_logger(component)
    _loggers[component] = result
    return result


def log_error(exc: Exception, *, context: Optional[Dict[str, Any]] = None) -> None:
    """Log an exception at ERROR level with structured context.

    Args:
        exc: The exception to log.
        context: Additional key-value pairs to include in the log line.
    """
    logger = get_logger("")
    extra = context or {}
    extra["error_type"] = type(exc).__name__
    logger.error("unhandled_error", error=str(exc), **extra)


def _add_telemetry_context(logger, method_name, event_dict):
    """structlog processor that injects TelemetryContext fields."""
    from oracle.telemetry.context import (
        _get_or_create_context,
    )
    tc = _get_or_create_context()
    for key, value in tc.to_dict().items():
        event_dict.setdefault(key, value)
    return event_dict


def setup_json_logging(
    *,
    service_name: str = "oracle",
    level: str = "INFO",
    log_file: Optional[str] = None,
) -> None:
    """Configure structlog for JSON output with ORACLE context injection.

    Every log line will include:
      - service: the service_name
      - timestamp: ISO-8601
      - level: log level
      - All fields from the current TelemetryContext
      - Any kwargs passed to the log call

    Args:
        service_name: Logical name of the service component.
        level: Minimum log level (DEBUG, INFO, WARNING, ERROR).
        log_file: Optional file path for additional file-based logging.
    """
    # Reset structlog contextvars
    ctx_vars.clear_contextvars()
    ctx_vars.bind_contextvars(service=service_name)

    log_level = getattr(logging, level.upper(), logging.INFO)

    processors = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.StackInfoRenderer(),
        structlog.dev.set_exc_info,
        structlog.processors.TimeStamper(fmt="iso"),
        _add_telemetry_context,
        structlog.processors.JSONRenderer(),
    ]

    structlog.configure(
        processors=processors,
        wrapper_class=structlog.make_filtering_bound_logger(log_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,  # Don't cache across reconfigure
    )

    # Optional file handler using stdlib logging
    if log_file:
        log_dir = os.path.dirname(log_file)
        if log_dir:
            os.makedirs(log_dir, exist_ok=True)
        # Add a stdlib file handler that also gets the JSON output
        root = logging.getLogger()
        root.handlers.clear()

        class StructlogFileHandler(logging.Handler):
            def emit(self, record):
                try:
                    msg = self.format(record)
                    with open(log_file, "a") as f:
                        f.write(msg + "\n")
                except Exception:
                    self.handleError(record)

        file_handler = StructlogFileHandler()
        file_handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(file_handler)

    # Clear cached loggers so they pick up new config
    _loggers.clear()

    logger = get_logger("telemetry")
    logger.info(
        "json_logging_configured",
        service=service_name,
        level=level,
        log_file=log_file,
    )
