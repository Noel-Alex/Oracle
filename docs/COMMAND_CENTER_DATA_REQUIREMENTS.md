# ORACLE Command Center — Data Requirements

> **Version:** 1.0  
> **Date:** 2026-05-14  
> **Status:** Spec  

---

## 1. Data Source Inventory

| Data Source | Connection | Protocol | Current Status | Notes |
|---|---|---|---|---|
| PostgreSQL (LangGraph checkpointer) | `postgresql://localhost:5432/oracle` | psycopg2 async + HTTP REST via Command Center API | Phase 0 in D019 | Contains checkpoints, investigations, hypotheses, named_graphs tables |
| NATS JetStream | `nats://localhost:4222` | NATS protocol (Python nats-py) + REST snapshots via API | Phase 0 in D019 | Streams: oracle.tasks, oracle.results, oracle.agents |
| LiteLLM Gateway | `http://localhost:4000` | HTTP REST | Phase 0 in D019 | Proxy server for multi-model routing |
| Neo4j | `bolt://localhost:7687` | Bolt protocol + HTTP REST API | Phase 0 in D019 | Knowledge graph storage, GDS algorithms |
| Qdrant | `http://localhost:6333` | HTTP REST API | Phase 0 in D019 | Vector storage |
| Structured JSON logs | stdout or `/oracle/logs/oracle.log` | File tailing or Loki API | Already emitting | JSON format defined in METRICS_CONTRACT.md |
| Prometheus metrics | `http://localhost:9090` (if deployed) | Prometheus HTTP API | Defined in METRICS_CONTRACT.md | Optional — structured logs are always available |
| nvidia-smi | Local system | Shell exec via Command Center API | Available on GPU host | One-time host (local machine); swarm workers would need remote nvidia-smi |
| IngestionCoordinator | In-process Python | HTTP REST + WebSocket via Command Center API | Partially implemented | Pipeline stage status, throughput, queue depth |

---

## 2. PostgreSQL Tables (Required by Command Center)

### 2.1 `investigations`

| Column | Type | Nullable | Index | Description |
|---|---|---|---|---|
| id | TEXT | No | PK | Unique investigation identifier |
| name | TEXT | No | — | Short name (e.g., "Epstein") |
| question | TEXT | No | — | Full research question |
| status | TEXT | No | Yes | `initializing`, `researching`, `synthesizing`, `complete`, `failed`, `cancelled` |
| completion_pct | FLOAT | Yes | — | 0.0–100.0 |
| created_at | TIMESTAMP | No | Yes | When investigation started |
| updated_at | TIMESTAMP | No | — | Last state change |
| duration_seconds | INTEGER | Yes | — | Runtime at completion |
| agent_count | INTEGER | Yes | — | Number of specialist agents involved |
| tokens_consumed | INTEGER | Yes | — | Total tokens used |
| cost_usd | FLOAT | Yes | — | Total cost |

**Indexes needed:** `ix_investigations_status`, `ix_investigations_created_at`, `ix_investigations_status_created_at`

### 2.2 `hypotheses`

| Column | Type | Nullable | Index | Description |
|---|---|---|---|---|
| id | TEXT | No | PK | Unique hypothesis identifier |
| investigation_id | TEXT | No | FK → investigations.id | Parent investigation |
| text | TEXT | No | — | Hypothesis statement |
| confidence | FLOAT | No | — | 0.0–1.0 |
| status | TEXT | No | Yes | `proposed`, `testing`, `supported`, `refuted` |
| created_at | TIMESTAMP | No | Yes | — |
| updated_at | TIMESTAMP | No | — | — |
| evidence_count | INTEGER | Yes | — | Number of evidence items linked |
| supporting_ids | TEXT[] | Yes | — | Array of supporting claim IDs |
| attacking_ids | TEXT[] | Yes | — | Array of attacking claim IDs |

**Indexes needed:** `ix_hypotheses_investigation`, `ix_hypotheses_status`, `ix_hypotheses_investigation_status`

### 2.3 `named_graphs`

| Column | Type | Nullable | Index | Description |
|---|---|---|---|---|
| id | TEXT | No | PK | Unique named graph identifier |
| investigation_id | TEXT | No | FK → investigations.id | Associated investigation |
| name | TEXT | No | — | Human-readable name |
| graph_type | TEXT | No | Yes | Type of subgraph |
| description | TEXT | Yes | — | Free-form description |
| node_count | INTEGER | Yes | — | Number of nodes in this graph |
| relationship_count | INTEGER | Yes | — | Number of edges |
| created_at | TIMESTAMP | No | — | — |

### 2.4 `checkpoints` (LangGraph managed)

| Column | Type | Nullable | Description |
|---|---|---|---|
| thread_id | TEXT | No | Thread ID (= investigation ID) |
| checkpoint_id | TEXT | No | Unique checkpoint identifier |
| parent_checkpoint_id | TEXT | Yes | Links to previous checkpoint |
| checkpoint | BLOB | No | Serialised LangGraph state |
| metadata | BLOB | Yes | Checkpoint metadata (timestamp, step number) |

**No custom indexes needed** — LangGraph manages its own.

### 2.5 `ledger` (documents processed by ingestion)

| Column | Type | Nullable | Index | Description |
|---|---|---|---|---|
| id | TEXT | No | PK | Unique record identifier |
| file_path | TEXT | No | Yes | Absolute path of source file |
| file_hash | TEXT | No | Yes | SHA-256 hash for dedup |
| file_size | INTEGER | No | — | File size in bytes |
| status | TEXT | No | Yes | `pending`, `parsing`, `chunking`, `embedding`, `extracting`, `vector_write`, `graph_write`, `complete`, `failed` |
| chunks_count | INTEGER | Yes | — | Number of chunks generated |
| entities_extracted | INTEGER | Yes | — | Number of entities extracted |
| vectors_written | INTEGER | Yes | — | Number of vectors written |
| parse_time_ms | FLOAT | Yes | — | Parsing duration |
| error | TEXT | Yes | — | Error message if failed |
| trace_id | TEXT | Yes | Yes | 16-char hex trace ID |
| created_at | TIMESTAMP | No | Yes | — |
| updated_at | TIMESTAMP | No | — | — |
| completed_at | TIMESTAMP | Yes | — | — |

**Indexes needed:** `ix_ledger_status`, `ix_ledger_file_hash`, `ix_ledger_trace_id`, `ix_ledger_created_at`, `ix_ledger_file_path`

---

## 3. NATS JetStream Data (Required by Command Center)

### 3.1 Stream: `oracle.tasks`

- **Subjects:** `oracle.tasks.extraction`, `oracle.tasks.reasoning`, `oracle.tasks.verification`, `oracle.tasks.embedding`
- **Retention:** `workqueue`
- **Max Age:** 30 days
- **Storage:** File

**Data consumed by:** Ingestion page (queue depth), Workers page (task assignment)

### 3.2 Stream: `oracle.results`

- **Subjects:** `oracle.results.<investigation_id>`
- **Retention:** `limits`
- **Max Messages:** 100,000
- **Storage:** File

**Data consumed by:** Investigations page (evidence feed), Analytics page (throughput history)

### 3.3 Stream: `oracle.agents`

- **Subjects:** `oracle.agents.<agent_id>`, `oracle.agents.register.<agent_id>`, `oracle.agents.heartbeat.<agent_id>`
- **Retention:** `workqueue`
- **Max Age:** 7 days
- **Storage:** File

**Data consumed by:** Workers page (heartbeats, registration), Investigations page (agent activity)

### 3.4 Message Payloads the Command Center Subscribes To

| Subject | Message Type | Fields Consumed |
|---|---|---|
| `oracle.agents.heartbeat.*` | AgentHeartbeatMessage | `agent_id`, `active_tasks`, `cpu_usage_percent`, `memory_usage_mb`, `gpu_usage_percent` |
| `oracle.agents.register.*` | AgentRegisterMessage | `agent_id`, `agent_type`, `capabilities`, `gpu_available`, `gpu_memory_mb` |
| `oracle.results.*` | ResultMessage / TaskCompleteMessage | `task_id`, `investigation_id`, `status`, `result`, `duration_ms`, `tokens_used`, `cost` |
| `oracle.tasks.*` | TaskCreateMessage | `task_id`, `task_type`, `investigation_id`, `priority` |

---

## 4. LiteLLM Gateway Data (Required by Command Center)

The LiteLLM Gateway exposes data that the Command Center can access through its REST API or by reading its internal state.

### 4.1 Data Needed

| Data Item | Source | Refresh |
|---|---|---|
| Model list (name, provider, model_id) | LiteLLM config YAML or admin API | Once at startup + on config reload |
| Provider health (up/down, latency) | LiteLLM health check endpoint | Poll every 10s |
| Per-model request count | LiteLLM internal counters | Poll every 10s or push via callback |
| Per-model error count | LiteLLM internal counters | Poll every 10s |
| Cost tracking (tokens, $) | LiteLLM cost tracking | Poll every 60s |
| Fallback events | LiteLLM fallback log | Poll every 10s or event stream |
| Routing decisions | LiteLLM router internal log | Poll every 5s |

### 4.2 API Contract (Expected from LiteLLM)

```
GET /health
GET /model/info
GET /v1/models
```

If LiteLLM does not expose all required data via its native API, the Command Center API will parse LiteLLM's own logs as a fallback.

---

## 5. Neo4j Data (Required by Command Center)

### 5.1 Queries the Command Center Needs

| Purpose | Query Pattern | Parameters |
|---|---|---|
| List entity types | `MATCH (e) RETURN DISTINCT labels(e) AS types` | — |
| Entity search | `MATCH (e:{$type}) WHERE e.name =~ $pattern RETURN e LIMIT $limit` | type, pattern (regex), limit |
| Entity detail | `MATCH (e) WHERE id(e) = $nodeId RETURN e` | nodeId |
| Entity relationships | `MATCH (e)-[r]-(other) WHERE id(e) = $nodeId RETURN r, other LIMIT 200` | nodeId |
| Named graph nodes | `MATCH (e) WHERE e.graph_name = $graphName RETURN e LIMIT $limit` | graphName, limit |
| Named graph list | `MATCH (e) RETURN DISTINCT e.graph_name AS name, count(*) AS nodes ORDER BY name` | — |
| PageRank | `CALL gds.pageRank.stream({nodeProjection: ..., relationshipProjection: ...}) YIELD nodeId, score` | config |
| Community detection | `CALL gds.louvain.stream({nodeProjection: ..., relationshipProjection: ...}) YIELD nodeId, communityId` | config |
| Centrality (betweenness) | `CALL gds.betweenness.stream({nodeProjection: ..., relationshipProjection: ...}) YIELD nodeId, score` | config |
| Statistics | `MATCH (n) RETURN count(n) AS nodes, count {(n)-[]-()} AS edges` | — |
| Statistics by type | `MATCH (n) RETURN labels(n) AS types, count(n) AS nodes` | — |
| Ingestion rate | `MATCH (e) WHERE e.created_at > $timestamp RETURN count(e)` | timestamp (1 hour ago) |

### 5.2 Rendering Limits

| Data Item | Max Returned | Client Side |
|---|---|---|
| Graph nodes (viewport) | 5,000 | WebGL / canvas rendering. Server-side clustering for larger graphs. |
| Entity relationships (per node) | 200 | Paginated in inspector |
| Named graphs | Unlimited | Sidebar list, virtualised |
| Query results | 1,000 | Paginated table |

---

## 6. Qdrant Data (Required by Command Center)

| Data Item | API Endpoint | Usage |
|---|---|---|
| Collection list | `GET /collections` | Show vector collection count |
| Collection info | `GET /collections/{name}` | Show vector count, indexing status, points count |
| Collection size | Via collection info | Show storage used |
| Search results | `POST /collections/{name}/points/search` | Entity inspector links related documents by semantic similarity |

---

## 7. System Resource Data (Required by Command Center)

### 7.1 Local Resources

| Data Item | Source | Method |
|---|---|---|
| CPU usage % | psutil or /proc/stat | Poll every 5s |
| Memory usage (total, used, available) | psutil | Poll every 5s |
| Disk usage (per mount) | psutil or df | Poll every 30s |
| Network I/O (rx/tx bytes per second) | psutil | Poll every 5s |
| GPU VRAM usage (per GPU) | nvidia-smi or pynvml | Poll every 5s |
| GPU temperature (per GPU) | nvidia-smi or pynvml | Poll every 5s |
| GPU utilisation % (per GPU) | nvidia-smi or pynvml | Poll every 5s |

### 7.2 Remote Worker Resources

Remote workers report their own resources via NATS heartbeat messages (defined in agent communication protocol). The Command Center aggregates these from the NATS subscription.

---

## 8. Metrics Time Series (Required by Analytics Page)

All metrics defined in `docs/METRICS_CONTRACT.md` are available for the Analytics page. The specific metrics consumed are:

### 8.1 Ingestion Throughput

| Metric | Resolution | Retention |
|---|---|---|
| `ingestion_parsing_rate_docs_per_second` | 1-minute averages | 90 days |
| `ingestion_chunking_rate_chunks_per_second` | 1-minute averages | 90 days |
| `ingestion_embedding_rate_chunks_per_second` | 1-minute averages | 90 days |
| `ingestion_extraction_rate_chunks_per_second` | 1-minute averages | 90 days |
| `ingestion_error_rate_percent` | 1-minute averages | 90 days |
| `ingestion_queue_size` | 30-second snapshots | 30 days |

### 8.2 Latency

| Metric | Resolution | Retention |
|---|---|---|
| `nats_publish_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `nats_consume_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `qdrant_write_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `qdrant_query_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `neo4j_write_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `neo4j_query_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |
| `langgraph_checkpoint_latency_ms` | Per-event, aggregated to p50/p95/p99 per hour | 90 days |

### 8.3 Resource Health

| Metric | Resolution | Retention |
|---|---|---|
| `worker_heartbeat_age_seconds` | 5-second snapshots | 7 days |
| `gpu_vram_used_bytes` | 5-second snapshots | 30 days |
| `gpu_temperature_celsius` | 5-second snapshots | 30 days |

### 8.4 Data Collection Strategy

The Command Center API server implements a metrics collector that:
1. Polls the Command Center's own metrics (system resources) every 5-30s
2. Subscribes to NATS for real-time metrics from workers and ingestion pipeline
3. Polls LiteLLM Gateway for cost and routing metrics every 10-60s
4. Polls Neo4j and Qdrant APIs for storage metrics every 60s
5. Stores aggregated time series in PostgreSQL (simple timeseries tables, no need for dedicated TSDB)

```sql
CREATE TABLE metrics_timeseries (
    metric_name TEXT NOT NULL,
    timestamp TIMESTAMP NOT NULL,
    value DOUBLE PRECISION NOT NULL,
    labels JSONB,  -- Optional labels for multi-dimensional metrics
    PRIMARY KEY (metric_name, timestamp)
);
-- Partitioned by month for performance
```

---

## 9. WebSocket Data Contracts

### 9.1 System Health Update (Event: `health_update`)

```json
{
  "type": "health_update",
  "timestamp": "2026-05-14T03:45:00.000Z",
  "data": {
    "overall_score": 92,
    "components": {
      "neo4j": {"status": "healthy", "latency_ms": 12},
      "qdrant": {"status": "healthy", "latency_ms": 8},
      "nats": {"status": "healthy", "connections": 15},
      "litellm": {"status": "healthy", "active_models": 8},
      "postgres": {"status": "healthy", "active_connections": 4},
      "ingestion": {"status": "active", "queue_size": 42},
      "workers": {"status": "healthy", "active": 3, "total": 4}
    }
  }
}
```

### 9.2 Resource Update (Event: `resource_update`)

```json
{
  "type": "resource_update",
  "timestamp": "2026-05-14T03:45:05.000Z",
  "data": {
    "cpu_percent": 45.2,
    "memory_used_gb": 16.3,
    "memory_total_gb": 32.0,
    "memory_percent": 50.9,
    "disk_used_gb": 234.1,
    "disk_total_gb": 1000.0,
    "disk_percent": 23.4,
    "network_rx_mbps": 12.5,
    "network_tx_mbps": 3.2,
    "gpus": [
      {"id": 0, "name": "RTX 4080", "vram_used_gb": 12.1, "vram_total_gb": 16.0, "temperature_c": 68, "utilization_percent": 85}
    ]
  }
}
```

### 9.3 Worker Heartbeat (Event: `worker_heartbeat`)

```json
{
  "type": "worker_heartbeat",
  "timestamp": "2026-05-14T03:45:05.000Z",
  "data": {
    "worker_id": "fedora-2450100",
    "agent_type": "ingestion-worker",
    "status": "busy",
    "active_tasks": 2,
    "total_tasks_completed": 1450,
    "cpu_percent": 32.1,
    "memory_mb": 2048,
    "gpu_percent": 78.0,
    "last_heartbeat": "2026-05-14T03:45:05.000Z"
  }
}
```

### 9.4 Investigation State Update (Event: `state_update`)

```json
{
  "type": "state_update",
  "timestamp": "2026-05-14T03:45:01.000Z",
  "data": {
    "investigation_id": "inv-789abc",
    "status": "researching",
    "completion_pct": 67.5,
    "active_tasks": 4,
    "hypotheses_count": 12,
    "evidence_count": 47,
    "contradictions_count": 3
  }
}
```

### 9.5 Alert Event (Event: `alert`)

```json
{
  "type": "alert",
  "timestamp": "2026-05-14T03:44:30.000Z",
  "data": {
    "id": "alert-001",
    "severity": "warning",
    "component": "ingestion",
    "message": "Embedding queue depth exceeding 1000",
    "metric": "ingestion_queue_size",
    "value": 1250,
    "threshold": 1000
  }
}
```

---

## 10. API Response Schemas

### 10.1 Investigation List Item

```json
{
  "id": "inv-789abc",
  "name": "Epstein Network Analysis",
  "question": "What is the full network of connections surrounding Jeffrey Epstein?",
  "status": "researching",
  "completion_pct": 67.5,
  "hypotheses_count": 12,
  "evidence_count": 47,
  "agent_count": 4,
  "duration_seconds": 14400,
  "tokens_consumed": 2340000,
  "cost_usd": 12.45,
  "created_at": "2026-05-10T08:00:00.000Z",
  "updated_at": "2026-05-14T03:45:00.000Z"
}
```

### 10.2 Investigation Detail

```json
{
  "id": "inv-789abc",
  "name": "...",
  "question": "...",
  "status": "researching",
  "completion_pct": 67.5,
  "hypotheses": [
    {
      "id": "hyp-001",
      "text": "Epstein maintained financial networks beyond known associates",
      "status": "testing",
      "confidence": 0.72,
      "evidence_count": 8,
      "supporting_ids": ["claim-12", "claim-15", "claim-22"],
      "attacking_ids": ["claim-31"]
    }
  ],
  "checkpoints": [
    {
      "checkpoint_id": "cp-001",
      "parent_id": null,
      "timestamp": "2026-05-10T08:05:00.000Z",
      "step_number": 1,
      "summary": "Question decomposed into 12 initial hypotheses"
    }
  ],
  "agents": [
    {"agent_id": "reasoning-1", "type": "reasoning", "status": "active", "current_task": "hypothesis-testing"},
    {"agent_id": "extraction-2", "type": "extraction", "status": "active", "current_task": "entity-extraction"}
  ]
}
```

### 10.3 Worker Registry Item

```json
{
  "worker_id": "fedora-2450100",
  "hostname": "fedora",
  "agent_type": "ingestion-worker",
  "status": "busy",
  "capabilities": ["extraction", "embedding", "parsing"],
  "gpu_available": true,
  "gpu_memory_mb": 16384,
  "max_concurrent_tasks": 4,
  "active_tasks": 2,
  "total_tasks_completed": 1450,
  "cpu_percent": 32.1,
  "memory_mb": 2048,
  "gpu_percent": 78.0,
  "last_heartbeat": "2026-05-14T03:45:05.000Z",
  "registered_at": "2026-05-13T12:00:00.000Z"
}
```

### 10.4 Pipeline Stage Status

```json
{
  "stage": "embedding",
  "status": "active",
  "throughput": 1850.5,
  "throughput_unit": "chunks/s",
  "queue_depth": 342,
  "error_rate": 0.3,
  "error_rate_unit": "percent",
  "last_error": null,
  "active_workers": 2
}
```

### 10.5 Model Status

```json
{
  "model_id": "claude-primary-1",
  "model_name": "oracle-reasoning-primary",
  "provider": "anthropic",
  "base_model": "claude-3-5-sonnet-20241022",
  "status": "healthy",
  "rpm_limit": 500,
  "rpm_used": 234,
  "avg_latency_ms": 1250,
  "error_rate": 0.1,
  "daily_cost_usd": 8.42,
  "fallback_to": "oracle-reasoning-secondary",
  "cooldown_until": null
}
```

---

## 11. Data Retention and Archival

| Data Type | Active Retention | Archive | Deletion Policy |
|---|---|---|---|
| Investigation state | Indefinite (research value) | PostgreSQL → cold storage | Never auto-deleted |
| Checkpoints | 30 days active | Archive to compressed files | Auto-delete after 30 days, archive on investigation complete |
| NATS task messages | Per stream config (7-30 days) | Results stream only | Auto-deleted per JetStream retention |
| Structured logs | 30 days | Archive compressed | Auto-deleted after 30 days |
| Metrics time series | 90 days | Archive to Parquet | Auto-deleted after 90 days |
| Alert history | 90 days | — | Auto-deleted after 90 days |

---

## 12. Security Considerations

- **Authentication:** The Command Center API should require authentication (API key or JWT) if exposed beyond localhost.
- **Authorization:** All operations that modify state (pause, resume, cancel) require operator-level permissions.
- **Sensitive data:** Agent communication may contain sensitive research findings. Log redaction for classified investigations should be configurable.
- **Audit logging:** All control actions (pause, resume, cancel, restart) are logged with user ID, timestamp, and reason.

---

**Document Author:** ORACLE Command Center Design Agent  
**Review Cycle:** During Phase 1 implementation
