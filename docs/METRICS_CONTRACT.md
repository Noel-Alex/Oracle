# ORACLE Metrics Contract

> Every ORACLE component must emit these metrics. Metrics are delivered through two channels:
> 1. **Structured JSON logs** — always available, even without Prometheus
> 2. **Prometheus metrics** — when `prometheus-client` is installed

## Quick Reference

```bash
# Metrics HTTP endpoint (Prometheus format)
curl http://localhost:8000/metrics

# Structured JSON logs — look in stdout or configured log file
# Every log line includes: investigation_id, worker_id, trace_id, component, stage, duration_ms
```

## Metric Inventory

All metric names follow `<component>_<metric_type>_<unit>` convention.

### Ingestion Throughput Metrics (6)

| Metric Name | Type | Unit | Description |
|---|---|---|---|
| `ingestion_parsing_rate_docs_per_second` | Gauge | docs/s | Document parsing throughput |
| `ingestion_chunking_rate_chunks_per_second` | Gauge | chunks/s | Text chunking throughput |
| `ingestion_embedding_rate_chunks_per_second` | Gauge | chunks/s | Embedding generation throughput |
| `ingestion_extraction_rate_chunks_per_second` | Gauge | chunks/s | Entity extraction throughput |
| `ingestion_error_rate_percent` | Gauge | % (0-100) | Percentage of operations that errored |
| `ingestion_queue_size` | Gauge | count | Current queue depth (pending items) |

### Infrastructure Latency Metrics (7)

| Metric Name | Type | Unit | Description |
|---|---|---|---|
| `nats_publish_latency_ms` | Histogram | ms | NATS JetStream publish latency |
| `nats_consume_latency_ms` | Histogram | ms | NATS message consume-to-ack latency |
| `qdrant_write_latency_ms` | Histogram | ms | Qdrant upsert/write latency |
| `qdrant_query_latency_ms` | Histogram | ms | Qdrant query/search latency |
| `neo4j_write_latency_ms` | Histogram | ms | Neo4j write transaction latency |
| `neo4j_query_latency_ms` | Histogram | ms | Neo4j query/read latency |
| `langgraph_checkpoint_latency_ms` | Histogram | ms | LangGraph checkpoint save latency |

### Resource Health Metrics (3)

| Metric Name | Type | Unit | Description |
|---|---|---|---|
| `worker_heartbeat_age_seconds` | Gauge | seconds | Seconds since last heartbeat |
| `gpu_vram_used_bytes` | Gauge | bytes | GPU VRAM used per GPU |
| `gpu_temperature_celsius` | Gauge | °C | GPU temperature per GPU |

## Structured JSON Log Format

Every log line emitted by the ORAKE ingestion pipeline includes these fields:

| Field | Type | Required | Description |
|---|---|---|---|
| `timestamp` | string | Yes | ISO-8601 timestamp |
| `level` | string | Yes | log severity (info, warn, error) |
| `event` | string | Yes | operation name |
| `investigation_id` | string | Yes | Investigation identifier (empty if not set) |
| `worker_id` | string | Yes | `hostname-pid` format |
| `trace_id` | string | Yes | 16-char hex UUID for request tracing |
| `component` | string | Yes | Logical component: `parser`, `chunker`, `embedding`, `extraction`, `vector_store`, `nats`, `neo4j`, `langgraph` |
| `stage` | string | Yes | Pipeline stage: `discovery`, `parsing`, `chunking`, `embedding`, `entity_extraction`, `vector_storage` |
| `duration_ms` | float | Yes* | Operation duration in milliseconds (set by `timed_operation`) |
| `message` | string | No | Human-readable summary |
| `error` | string | No | Error message (on error events) |

### Example Log Lines

```json
{
  "timestamp": "2026-05-13T19:30:00.000Z",
  "level": "info",
  "event": "parsing_stage_completed",
  "investigation_id": "inv-789abc",
  "worker_id": "fedora-12345",
  "trace_id": "a1b2c3d4e5f6",
  "component": "parser",
  "stage": "parsing",
  "duration_ms": 1250.34,
  "message": "Parsed 150 documents in 1.25s"
}
```

```json
{
  "timestamp": "2026-05-13T19:30:01.000Z",
  "level": "error",
  "event": "operation_error",
  "investigation_id": "inv-789abc",
  "worker_id": "fedora-12345",
  "trace_id": "a1b2c3d4e5f6",
  "component": "embedding",
  "stage": "embedding",
  "error": "TEI connection refused",
  "error_type": "connection_error",
  "error_rate_percent": 0.67
}
```

## Usage

### Emitting a timed operation (logs + metrics)

```python
from oracle.ingestion.metrics import get_metrics_collector

collector = get_metrics_collector()

with collector.timed_operation("parser", "parsing", "parse_pdf"):
    result = parse_pdf(path)  # logs start/done + duration_ms
```

### Recording throughput

```python
collector.record_throughput("parsing", docs_count, elapsed_seconds)
collector.record_throughput("chunking", chunks_count, elapsed_seconds)
collector.record_throughput("embedding", embedded_count, elapsed_seconds)
collector.record_throughput("extraction", extracted_count, elapsed_seconds)
```

### Recording latency

```python
collector.record_latency_ms("nats_publish_latency_ms", 12.5)
collector.record_latency_ms("qdrant_write_latency_ms", 45.2)
collector.record_latency_ms("neo4j_query_latency_ms", 8.1)
```

### Recording errors

```python
collector.record_error(stage="embedding", error_type="timeout")
```

### Recording queue depth

```python
collector.set_queue_size(42)
```

### Recording heartbeat

```python
collector.record_heartbeat()          # Reset age to 0
collector.update_heartbeat_age(15.5)  # Set age to 15.5 seconds
```

### Recording GPU metrics

```python
collector.record_gpu_metrics(
    gpu_id=0,
    vram_used_bytes=8_589_934_592,  # 8 GB
    temperature_celsius=72.0
)
```

### Setting up structured logging

```python
from oracle.ingestion.metrics import setup_structured_logging

setup_structured_logging(
    level="INFO",
    log_file="/oracle/logs/oracle.log"  # optional
)
```

### Setting logging context for a coroutine/process

```python
from oracle.ingestion.metrics import set_logging_context, get_metrics_collector

set_logging_context(
    investigation_id="inv-123",
    component="embedding",
    stage="embedding",
)

# Alternatively, set the global (thread-safe) context:
from oracle.ingestion.metrics import set_global_context
set_global_context(investigation_id="inv-123", component="parser")
```

## Integration Points

| Component | Metrics Emitted | File |
|---|---|---|
| IngestionCoordinator | parsing rate, chunking rate, embedding rate, extraction rate, error rate | `oracle/ingestion/coordinator.py` |
| NATS Bus | publish latency, consume latency | `oracle/ingestion/nats_bus.py` |
| EmbeddingWorker | embedding rate, Qdrant write/query latency | `oracle/ingestion/embedding.py` |
| EntityExtractionWorker | extraction rate | `oracle/ingestion/entity_extraction.py` |
| VectorStoreWorker | Qdrant write/query latency | `oracle/ingestion/vector_store.py` |

## Histogram Buckets

All latency histograms use these standard buckets (ms):
`[1, 5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000]`

This covers sub-millisecond to 5-second latencies, suitable for the expected ranges:
- NATS: 1-100ms (local)
- Qdrant: 5-500ms
- Neo4j: 5-1000ms
- LangGraph: 10-2000ms

## Acceptance Criteria Verification

- [x] **Metrics names are documented** — this document + code constants
- [x] **Metrics are exposed or logged consistently** — Prometheus gauges/histograms + structlog JSON output
- [x] **JSON log format includes required fields** — `investigation_id`, `worker_id`, `trace_id`, `component`, `stage`, `duration_ms` via `timed_operation` context manager and `set_logging_context`
- [x] **At least ingestion pipeline emits the core metrics** — `IngestionCoordinator` emits all 6 ingestion throughput metrics
