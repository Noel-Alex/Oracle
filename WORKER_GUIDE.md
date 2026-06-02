# ORACLE Distributed Worker Guide

> Running ORACLE workers across one or many GPU nodes.

The ORACLE swarm is split into **controllers** (orchestrate, send tasks) and **workers** (pull tasks from NATS, do the work). Each worker declares what it can do (parsing, embedding, entity extraction), and the dispatcher routes tasks accordingly.

---

## Quick start: single GPU node

If you are running on a single GPU host, the simplest setup is to start the GPU services alongside the core infrastructure:

```bash
# On the controller node (GPU-capable)
docker compose --profile gpu up -d tei-emb gliner coref relex

# Then start the CPU worker (or a GPU worker if you prefer)
docker compose up -d worker
```

If your GPU has 12GB+ VRAM and you want all GPU services on the same GPU:

```bash
# All GPU services (~7.8GB total)
docker compose --profile gpu up -d tei-emb gliner coref relex worker
```

GPU memory budget (12GB card): TEI ~2GB, GLiNER-bi ~370MB, F-COREF ~500MB, Relex ~3GB. For 8GB VRAM, drop `coref` first (least critical). vLLM is deprecated and should not be started unless explicitly needed for fallback testing.

---

## Multi-node worker setup

### What runs where

| Component | Controller node | GPU worker nodes | CPU worker nodes |
|-----------|-----------------|------------------|------------------|
| postgres | yes | no | no |
| nats | yes | no | no |
| falkordb | yes | no | no |
| qdrant | yes | no | no |
| litellm | yes | no | no |
| tei-emb | optional | yes | no |
| gliner | optional | yes | no |
| oracle-worker | no | yes | yes |
| coref (pronoun resolution) | no | yes | no |
| relex (inline RE) | no | yes | no |

### Step 1: controller node setup

Install infrastructure on the controller (see [INSTALL.md](INSTALL.md)):

```bash
cp .env.example .env       # fill in keys
./scripts/bootstrap.sh
```

### Step 2: get the worker image on the GPU node

From the GPU node:

```bash
# Build the worker image
docker build -f Dockerfile.worker --target gpu -t oracle-worker:latest .
```

### Step 3: configure the GPU node

Create a `.env` on the GPU node:

```bash
# Controller IP — update to your actual controller
NATS_BASE_URL=nats://<controller-ip>:4222

# What this worker can do. It is fine to have multiple capabilities.
ORACLE_CAPABILITIES=parsing,embedding,extraction

# How long before NATS considers a task timed out
ORACLE_TASK_TIMEOUT=300
```

### Step 4: run the worker

```bash
docker run -d \
  --name oracle-worker-gpu-1 \
  --env-file .env \
  -e ORACLE_WORKER_ID=gpu-1 \
  -e ORACLE_NATS_URL=nats://<controller-ip>:4222 \
  -e ORACLE_CAPABILITIES=parsing,embedding,extraction \
  oracle-worker:latest
```

### Step 5: verify it is connected

On the controller, check the NATS JetStream consumer list:

```bash
# If you have nats-cli installed
nats consumer ls ORACLE_WORKERS
```

Or check the worker health:

```bash
curl -s http://<gpu-node-ip>:18080/health
```

---

## Capability-based task routing

Workers declare capabilities in `ORACLE_CAPABILITIES`. The dispatcher routes tasks based on what each worker can handle. If a task needs `gpu_extraction` but only workers with `embedding` are alive, the task will sit in the queue until a suitable worker appears.

| Capability | Description | GPU required |
|------------|-------------|--------------|
| `parsing` | Parse documents into raw text | no |
| `embedding` | Generate vector embeddings | yes (big speedup) |
| `extraction` | Run GLiNER2 for named entities | yes (required) |
| `graph_writes` | Write to FalkorDB knowledge graph | no |
| `reporting` | Generate reports | no |
| `gpu_extraction` | Combined extraction + embedding | yes |
| `graph_enrichment` | (deprecated) post-hoc Relex enrichment — gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`. Relations now extracted inline during extraction phase | yes (requires relex) |

---

## Scaling workers

### Add more of the same worker

```bash
# Copy-paste this and increment the worker name
for i in {1..4}; do
  docker run -d \
    --name "oracle-worker-gpu-$i" \
    --env-file .env \
    -e ORACLE_WORKER_ID="gpu-$i" \
    -e ORACLE_NATS_URL="nats://<controller-ip>:4222" \
    -e ORACLE_CAPABILITIES="parsing,embedding,extraction" \
    oracle-worker:latest
done
```

### Scale down to zero and back

```bash
# Silence all messages so no new tasks start
docker stop $(docker ps -q --filter "name=oracle-worker-")

# No data is lost — all work is in the JetStream queue.
# When you start the workers again, they will pick up where they left off.
```

---

## Relation Extraction (Inline Relex)

Relation extraction now runs **inline** during the standard extraction phase. After GLiNER extracts entities from a chunk, `ExtractResultHandler` immediately calls GLiNER-Relex to extract typed relationships — no separate post-hoc enrichment worker needed. Pattern-based relationships and Relex relationships are merged in `dispatcher._merge_relationships()` before writing to FalkorDB.

### How it works

1. Worker picks up an extraction task (standard `extraction` capability)
2. GLiNER extracts entities from each chunk
3. `ExtractResultHandler` calls Relex API (`:8004`) inline — sends entity pairs with context, receives typed relationships (WORKS_FOR, FOUNDED, LOCATED_IN, etc.) in a single forward pass
4. `dispatcher._merge_relationships()` merges pattern-inferred relationships with Relex relationships
5. All typed edges written to FalkorDB in the same graph-write pass

**No capability flag needed** — relation extraction is automatic when `relex` is running and `ORACLE_RELEX_URL` is set. The `graph_enrichment` capability is deprecated and only honored when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`.

### Configuration

```bash
ORACLE_RELEX_URL=http://localhost:8004                # Relex API endpoint
ORACLE_RELEX_ENTITY_THRESHOLD=0.3                     # Minimum entity confidence
ORACLE_RELEX_RELATION_THRESHOLD=0.5                   # Minimum relation confidence
```

### Testing

```bash
# Full Relex integration test suite (health, accuracy 68%, throughput 317 rel/sec)
python tests/test_relex_enrichment.py
```

### Deprecated: post-hoc enrichment worker

A dedicated enrichment-only worker using the `graph_enrichment` capability is deprecated. The following pattern is gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`:

```bash
# DEPRECATED — do not use in new deployments
docker run -d \
  --name oracle-worker-enrich \
  --env-file .env \
  -e ORACLE_WORKER_ID=enrich-1 \
  -e ORACLE_NATS_URL=nats://<controller-ip>:4222 \
  -e ORACLE_CAPABILITIES=graph_enrichment \
  -e ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1 \
  -e ORACLE_RELEX_URL=http://<relex-host>:8004 \
  oracle-worker:latest
```

## Monitoring workers

### Health endpoint

Every worker exposes a `/health` endpoint:

```bash
curl -s http://<worker-ip>:8080/health
```

Response:

```json
{
  "status": "healthy",
  "worker_id": "gpu-1",
  "capabilities": ["parsing", "embedding", "extraction"],
  "queue_depth": 0,
  "current_task": null
}
```

### Prometheus / Grafana

Enable the monitoring profile:

```bash
docker compose --profile monitoring up -d
```

Then open Grafana at http://localhost:3000 (admin/admin by default).

Pre-configured dashboards:
- **ORACLE Worker Overview** — queue depth, task throughput, worker health
- **GPU Utilization** — VRAM, temperature, CUDA utilization per node

---

## Troubleshooting workers

| Symptom | Check |
|---------|-------|
| Worker starts but does not receive tasks | NATS URL is reachable from worker: `curl <controller-ip>:4222` |
| Tasks timeout with no execution | GPU is visible inside the container: `docker exec oracle-worker-gpu-1 nvidia-smi` |
| GPU OOM during extraction | Reduce `ORACLE_BATCH_SIZE` or run fewer concurrent tasks |
| Worker drops from NATS after 5 minutes | Check `NATS_AUTH_TOKEN` matches the controller |
| `tei-emb` takes 5+ min to start first time | Expected — it downloads embedding models on first start |

---

*Last updated: 2026-05-31*
