"""
ORACLE Telemetry — Structured logging, metrics, and tracing.

This package provides shared telemetry utilities used by all ORACLE components.
It centralizes:
  - Structured JSON logging with ORACLE context fields
  - Prometheus metrics helpers
  - OpenTelemetry trace helpers (when opentelemetry is installed)
  - Context propagation for trace_id, task_id, investigation_id,
    document_id, chunk_id, worker_id
  - Timing context managers/decorators for sync and async functions
  - Error logging helpers

Usage:
    from oracle.telemetry import get_logger, set_context, timed
    from oracle.telemetry.metrics import MetricsRegistry
    from oracle.telemetry.tracing import start_span

    # Set up logging and metrics
    from oracle.telemetry import init_telemetry
    init_telemetry(service_name="my-component")

    # Use logger with auto-injected context
    logger = get_logger("my-component")
    logger.info("doing_work", detail="hello")

    # Time an operation
    with timed("my-component", "processing"):
        do_work()

    # Set context that flows into log lines
    with set_context(investigation_id="inv-123", task_id="task-456"):
        logger.info("investigating")  # includes investigation_id + task_id
"""

from oracle.telemetry.context import (
    TelemetryContext,
    set_context,
    get_context,
    fork_context,
)
from oracle.telemetry.logger import (
    get_logger,
    log_error,
    setup_json_logging,
)
from oracle.telemetry.timing import (
    timed,
    async_timed,
    timed_operation,
)

__all__ = [
    "TelemetryContext",
    "set_context",
    "get_context",
    "fork_context",
    "get_logger",
    "log_error",
    "setup_json_logging",
    "timed",
    "async_timed",
    "timed_operation",
    "init_telemetry",
]


def init_telemetry(
    *,
    service_name: str = "oracle",
    log_level: str = "INFO",
    log_file: str | None = None,
    metrics_port: int | None = None,
    enable_tracing: bool = False,
) -> None:
    """One-stop initialization for ORACLE telemetry.

    Call this early in component startup. It sets up:
    - Structured JSON logging with a service_name label
    - Optional file logging
    - Prometheus metrics HTTP server (if metrics_port provided)
    - OpenTelemetry tracing (if enable_tracing and opentelemetry available)

    Args:
        service_name: Name that appears in every log line as the "service" field.
        log_level: Logging level (DEBUG, INFO, WARNING, ERROR).
        log_file: Optional file path for file-based logging.
        metrics_port: Port for Prometheus metrics scraping. None to skip.
        enable_tracing: Attempt to set up OpenTelemetry tracing.
    """
    setup_json_logging(service_name=service_name, level=log_level, log_file=log_file)

    if metrics_port is not None:
        from oracle.telemetry.metrics import start_metrics_server
        start_metrics_server(port=metrics_port)

    if enable_tracing:
        from oracle.telemetry.tracing import setup_tracing
        setup_tracing(service_name=service_name)
