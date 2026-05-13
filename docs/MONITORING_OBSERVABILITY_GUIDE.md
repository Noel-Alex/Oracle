# ORACLE Monitoring and Observability Guide

> This document defines the complete observability stack for the ORACLE distributed swarm system — metrics, structured logging, health endpoints, and dashboard setup.

## Architecture Overview

```
ORACLE Workers ──> /metrics (Prometheus format) ──> Prometheus ──> Grafana
                   /health, /stats                ──> Pool Manager
                   /logs   (stdout JSON)          ──> Log aggregation (optional)
Pool Manager     ──> /metrics                     ──> Prometheus
                   health probes                  ──> registry + dead detection
Infra Services   ──> NATS /varz, Neo4j            ──> Prometheus scrape targets
```

## 1. Structured Logging

All ORACLE components emit structured JSON logs with consistent fields.

### Log Fields

| Field | Source | Example |
|---|---|---|
| `timestamp` | auto | `2026-05-14T03:00:00.000Z` |
| `level` | auto | `info`, `warn`, `error` |
| `service` | component | `parser`, `embedding`, `worker` |
| `logger` | component name | `oracle.worker` |
| `trace_id` | per-operation | `a1b2c3d4e5f6` |
| `task_id` | NATS payload | `task-abc123` |
| `investigation_id` | user context | `inv-789xyz` |
| `worker_id` | `hostname-pid` | `fedora-12345` |
| `service` | component/service | `parser` |
| `stage` | pipeline stage | `parsing` |
| `duration_ms` | timed ops | `125.34` |

### Usage

```python
from oracle.telemetry import init_telemetry, set_context, get_logger

# One-time setup at component startup
init_telemetry(service_name="worker", log_level="INFO", metrics_port=8000)

logger = get_logger("parser")

with set_context(investigation_id="inv-123", task_id="task-456"):
    logger.info("parse_started", file_path="doc.pdf")
    # Output: {"timestamp": "...", "level": "info", "service": "worker",
    #          "logger": "oracle.parser", "trace_id": "...", "event": "parse_started",
    #          "investigation_id": "inv-123", "task_id": "task-456", ...}
```

### Tracing a Document Through the Pipeline

A document's trace is built by sharing `trace_id` across NATS message headers:

1. **IngestionCoordinator** — generates `trace_id` on document discovery
2. **NATS publish** — writes `trace_id` to message headers
3. **Worker consumes** — extracts `trace_id` from headers, sets context
4. **All subsequent calls** — log lines include same `trace_id`

To trace a single document:
```bash
# Search logs by trace_id
journalctl -u oracle-worker | grep '"trace_id":"a1b2c3"'
```

## 2. Prometheus Metrics

### 2.1 Swarm-Level Metrics (from `oracle/telemetry/metrics.py`)

| Metric | Type | Labels | Description |
|---|---|---|---|
| `oracle_task_total` | Counter | capability, status | Tasks processed (success/failure/skipped) |
| `oracle_task_duration_seconds` | Histogram | capability | End-to-end task processing time |
| `oracle_task_failures_total` | Counter | capability, error_type | Task failures by type |
| `oracle_queue_depth` | Gauge | capability | Messages waiting per capability queue |
| `oracle_active_tasks` | Gauge | capability | Tasks currently being processed |
| `oracle_retry_total` | Counter | capability, reason | Retry attempts |
| `oracle_llm_request_duration_seconds` | Histogram | model, operation | LLM request latency |
| `oracle_llm_tokens_total` | Counter | model, type | Tokens consumed (prompt/completion) |
| `oracle_llm_errors_total` | Counter | model, error_type | LLM errors |
| `oracle_health_check_duration_seconds` | Histogram | worker_role | Pool manager health probe latency |

### 2.2 Ingestion Pipeline Metrics (from `oracle/ingestion/metrics.py`)

| Metric | Type | Description |
|---|---|---|
| `ingestion_parsing_rate_docs_per_second` | Gauge | Parsing throughput |
| `ingestion_chunking_rate_chunks_per_second` | Gauge | Chunking throughput |
| `ingestion_embedding_rate_chunks_per_second` | Gauge | Embedding throughput |
| `ingestion_extraction_rate_chunks_per_second` | Gauge | Entity extraction throughput |
| `ingestion_error_rate_percent` | Gauge | Error rate (0-100) |
| `ingestion_queue_size` | Gauge | Current queue depth |
| `nats_publish_latency_ms` | Histogram | NATS publish latency |
| `nats_consume_latency_ms` | Histogram | NATS consume-to-ack latency |
| `qdrant_write_latency_ms` | Histogram | Qdrant upsert latency |
| `qdrant_query_latency_ms` | Histogram | Qdrant query latency |
| `neo4j_write_latency_ms` | Histogram | Neo4j write latency |
| `neo4j_query_latency_ms` | Histogram | Neo4j query latency |
| `langgraph_checkpoint_latency_ms` | Histogram | LangGraph checkpoint save latency |
| `worker_heartbeat_age_seconds` | Gauge | Seconds since last heartbeat |
| `gpu_vram_used_bytes` | Gauge | GPU VRAM usage (by gpu_id) |
| `gpu_temperature_celsius` | Gauge | GPU temperature (by gpu_id) |

### 2.3 Exposing Metrics

**Workers:** `http://localhost:<health_port>/metrics` — Prometheus format
- If `prometheus-client` installed: full Prometheus exposition
- If not: fallback text format with task counts and uptime

**Pool Manager:** health checks record `oracle_health_check_duration_seconds` directly to the global Prometheus registry when the worker process has the telemetry package available.

## 3. Health Endpoints

Every worker exposes these HTTP endpoints:

| Endpoint | Status | Response |
|---|---|---|
| `GET /health` | Always 200 | `{"status": "ok"}` |
| `GET /ready` | 200 or 503 | `{"status": "ready"/"connecting"}` |
| `GET /stats` | Always 200 | Task counts, uptime, capabilities |
| `GET /metrics` | Always 200 | Prometheus-format metrics |

### Health Check Response Example

```json
{
  "worker_id": "fedora-12345",
  "role": "parser",
  "status": "running",
  "pid": 12345,
  "process_alive": true,
  "http_healthy": true,
  "http_stats": {
    "started_at": 1715680800.0,
    "uptime_seconds": 3600.5,
    "tasks_received": 150,
    "tasks_succeeded": 148,
    "tasks_failed": 2,
    "tasks_skipped": 0,
    "last_task_at": 1715684400.5,
    "last_task_type": "parsing",
    "last_task_status": "ok"
  },
  "uptime": 3600.5,
  "last_heartbeat_age": 5.2,
  "probe_duration_ms": 12.3
}
```

### Pool Manager Health

The pool manager probes each worker via HTTP + process check:
```bash
python -m oracle.worker_pool.cli health
```

Pool manager also runs a background heartbeat loop detecting dead workers:
```bash
python -m oracle.worker_pool.cli dead      # show dead workers
python -m oracle.worker_pool.cli recover   # re-publish abandoned tasks
```

## 4. Dashboard Setup

### 4.1 Prometheus

Start with monitoring profile:
```bash
docker compose --profile monitoring up -d prometheus
```

Access: `http://localhost:9090`

Query examples:
```
# Task throughput by capability
rate(oracle_task_total{status="success"}[5m])

# P95 task duration
histogram_quantile(0.95, rate(oracle_task_duration_seconds_bucket[5m]))

# Error rate
rate(oracle_task_failures_total[5m])

# Parsing throughput
ingestion_parsing_rate_docs_per_second

# GPU temperature
gpu_temperature_celsius

# Worker heartbeat health
worker_heartbeat_age_seconds > 30  # alert on stale workers
```

### 4.2 Grafana

Start Grafana:
```bash
docker compose --profile monitoring up -d grafana
```

Access: `http://localhost:3000` (default: admin/admin)

Grafana auto-provisions Prometheus as a data source from `config/grafana/datasources/prometheus.yml`.

The pre-configured dashboard ("ORACLE Swarm Overview") includes panels for:
- Worker task throughput (timeseries)
- Task duration percentiles (p50/p95/p99)
- Active tasks by capability (timeseries)
- Queue depth gauge
- Error rate stat
- Health check latency
- Ingestion pipeline throughput
- Infrastructure latency (NATS, Qdrant)
- GPU VRAM and temperature

## 5. Alerting Rules (Recommended)

Create `config/prometheus-alerts.yml`:

```yaml
groups:
  - name: oracle-swarm
    rules:
      # Worker dead for > 45 seconds
      - alert: WorkerDead
        expr: worker_heartbeat_age_seconds > 45
        for: 0m
        labels:
          severity: critical
        annotations:
          summary: "Worker has not sent heartbeat for {{ $value }} seconds"

      # High error rate
      - alert: HighErrorRate
        expr: rate(oracle_task_failures_total[5m]) / rate(oracle_task_total[5m]) > 0.1
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Task error rate > 10% over 5 minutes"

      # Queue backing up
      - alert: QueueBacklog
        expr: oracle_queue_depth > 500
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "Queue depth > {{ $value }} in {{ $labels.capability }}"

      # GPU temperature
      - alert: GPUOverheating
        expr: gpu_temperature_celsius > 80
        for: 5m
        labels:
          severity: warning
        annotations:
          summary: "GPU {{ $labels.gpu_id }} temperature > {{ $value }}°C"
```

## 6. Local Development (No Docker)

For testing without Prometheus/Grafana containers:

```python
from oracle.ingestion.metrics import setup_structured_logging, get_metrics_collector

# Set up JSON logging to stdout
setup_structured_logging(level="INFO", log_file="/tmp/oracle.log")

# Start metrics HTTP server
collector = get_metrics_collector(port=9999)

# Access metrics: curl http://localhost:9999/metrics
```

The worker also exposes `/metrics` on its health port without requiring `prometheus-client` — it falls back to basic text-format counters.

## 7. Files Changed

| File | Description |
|---|---|
| `oracle/telemetry/__init__.py` | Telemetry init, `init_telemetry()` one-stop |
| `oracle/telemetry/logger.py` | JSON formatter, `get_logger()`, `log_error()` |
| `oracle/telemetry/timing.py` | `timed()`, `async_timed()`, decorators |
| `oracle/telemetry/metrics.py` | `MetricsRegistry`, Prometheus metric definitions |
| `oracle/telemetry/tracing.py` | OpenTelemetry wrappers (optional) |
| `oracle/worker.py` | Metrics wired into task loop, `/metrics` endpoint |
| `oracle/worker_pool/pool_manager.py` | Health probe latency metric |
| `docker-compose.yml` | Prometheus + Grafana as `--profile monitoring` services |
| `config/prometheus.yml` | Prom config with all scrape targets |
| `config/grafana/datasources/prometheus.yml` | Grafana auto-prov Prometheus datasource |
| `config/grafana/dashboards/dashboard-provisioning.yml` | Grafana dashboard provisioning |
| `config/grafana/dashboards/oracle-swarm-overview.json` | Pre-built swarm overview dashboard |
