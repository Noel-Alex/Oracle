"""
ORACLE Telemetry -- Example usage of all telemetry APIs.

Run with:
    cd oracle
    .venv/bin/python -m oracle.telemetry.example
"""

import asyncio
import time

# ---------------------------------------------------------------------------
# 1. Initialisation
# ---------------------------------------------------------------------------

from oracle.telemetry import init_telemetry, get_logger, set_context, log_error, timed, async_timed

init_telemetry(
    service_name="example-worker",
    log_level="INFO",
    metrics_port=9100,          # Prometheus /metrics on :9100
    enable_tracing=False,       # Requires opentelemetry packages
)

# ---------------------------------------------------------------------------
# 2. Basic logging with automatic telemetry context
# ---------------------------------------------------------------------------

logger = get_logger("example")
logger.info("worker_started", version="0.1.0", capabilities=["parsing", "embedding"])

# ---------------------------------------------------------------------------
# 3. Context propagation
# ---------------------------------------------------------------------------

logger.info("before setting context -- trace_id is auto-generated")

with set_context(
    investigation_id="inv-001",
    task_id="task-parse-report",
    document_id="doc-annual-report-2024.pdf",
):
    logger.info("inside investigation context")

    # Context is nested / inherited
    with set_context(chunk_id="chunk-0", service="parser", stage="parsing"):
        logger.info("processing first chunk")

    # Back to investigation-level context (chunk_id/stage removed)
    logger.info("back at investigation level -- no chunk_id here")

# ---------------------------------------------------------------------------
# 4. Timing -- sync context manager
# ---------------------------------------------------------------------------

with timed("parser", "parsing", "heavy_operation") as result:
    time.sleep(0.05)  # simulate work
    logger.info("work_done", pages_processed=42)

logger.info("timing_result", duration_ms=result.duration_ms, success=result.success)

# ---------------------------------------------------------------------------
# 5. Timing -- async context manager
# ---------------------------------------------------------------------------

async def async_pipeline():
    async with async_timed("embedding", "vector_store", "embed_batch") as r:
        await asyncio.sleep(0.03)
    return r

r = asyncio.run(async_pipeline())
logger.info("async_timing", duration_ms=r.duration_ms)

# ---------------------------------------------------------------------------
# 6. Timing -- decorator on a function
# ---------------------------------------------------------------------------

from oracle.telemetry.timing import timed_operation, async_timed_operation

@timed_operation("extractor", "entity_extraction", "extract_entities")
def extract_entities(text: str) -> list:
    time.sleep(0.01)
    return ["ORG:ACME", "PERSON:CEO"]

extract_entities("Acme Corp CEO John Smith spoke today")

# ---------------------------------------------------------------------------
# 7. Error logging
# ---------------------------------------------------------------------------

try:
    raise ValueError("document format not supported: .xyz")
except Exception as e:
    log_error(e, context={"component": "parser", "format": ".xyz"})


# ---------------------------------------------------------------------------
# 8. Metrics registry
# ---------------------------------------------------------------------------

from oracle.telemetry.metrics import MetricsRegistry, get_default_registry

registry = MetricsRegistry("example")
counter = registry.counter("documents_processed_total", "Total documents processed")
gauge = registry.gauge("queue_depth", "Current queue depth")
histogram = registry.histogram("parse_duration_ms", "Parsing latency", buckets=[1, 5, 10, 50, 100, 500])

if counter:
    counter.inc()
    counter.inc(5)  # batch of 5

if gauge:
    gauge.set(12)

if histogram:
    histogram.observe(23.4)

# ---------------------------------------------------------------------------
# 9. NATS header context propagation (conceptual)
# ---------------------------------------------------------------------------

from oracle.telemetry.context import inject_context_to_headers, extract_context_from_headers

# When publishing a NATS message:
headers = inject_context_to_headers()
# --> {"trace_id": "...", "investigation_id": "...", "worker_id": "..."}

# When consuming a NATS message:
ctx = extract_context_from_headers(headers)
logger.info("context_from_headers", **ctx.to_dict())

# ---------------------------------------------------------------------------
# 10. Tracing (requires opentelemetry packages)
# ---------------------------------------------------------------------------

from oracle.telemetry.tracing import setup_tracing, start_span

tracing_enabled = setup_tracing(service_name="example-worker", service_version="0.1.0")
if tracing_enabled:
    with start_span("full_pipeline", attributes={"investigation_id": "inv-001"}) as span:
        with start_span("parse_step") as parse_span:
            time.sleep(0.01)
        with start_span("embed_step") as embed_span:
            asyncio.get_event_loop().run_until_complete(asyncio.sleep(0.01))
    logger.info("tracing_completed", tracing_enabled=True)
else:
    logger.info("tracing_skipped", reason="opentelemetry not installed")

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

print("\n" + "=" * 60)
print("Telemetry example complete.")
print("  - Structured JSON logging:  check output above")
print("  - Context propagation:       trace_id, investigation_id in log lines")
print("  - Timing:                    duration_ms in _done events")
print("  - Metrics:                   curl http://localhost:9100/metrics")
print("=" * 60)
