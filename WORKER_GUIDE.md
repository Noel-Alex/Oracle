# ORACLE Distributed Worker Guide

> Running ORACLE workers across one or many GPU nodes.

The ORACLE swarm is split into **controllers** (orchestrate, send tasks) and **workers** (pull tasks from NATS, do the work). Each worker declares what it can do (parsing, embedding, entity extraction), and the dispatcher routes tasks accordingly.

---

## Quick start: single GPU node

If you are running on a single GPU host, the simplest setup is to start the GPU services alongside the core infrastructure:

```bash
# On the controller node (GPU-capable)
docker compose --profile gpu up -d tei-emb gliner

# Then start the CPU worker (or a GPU worker if you prefer)
docker compose up -d worker
```

If your GPU has 12GB+ VRAM and you want both TEI and GLiNER on the same GPU:

```bash
# Use a single GPU worker that does everything
docker compose --profile gpu up -d tei-emb gliner worker
```

---

## Multi-node worker setup

### What runs where

| Component | Controller node | GPU worker nodes | CPU worker nodes |
|-----------|-----------------|------------------|------------------|
| postgres | yes | no | no |
| nats | yes | no | no |
| neo4j | yes | no | no |
| qdrant | yes | no | no |
| litellm | yes | no | no |
| tei-emb | optional | yes | no |
| gliner | optional | yes | no |
| oracle-worker | no | yes | yes |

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
| `graph_writes` | Write to Neo4j | no |
| `reporting` | Generate reports | no |
| `gpu_extraction` | Combined extraction + embedding | yes |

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

*Last updated: 2026-05-17*
