# ORACLE Troubleshooting Guide

> Common failures, what they look like, and how to fix them.

---

## Bootstrap / install failures

### `bootstrap.sh` hangs on "Waiting for services to become healthy..."

**What it looks like:**

```
Waiting for services to become healthy...
  PostgreSQL................................. (stops here)
```

**Diagnose:**

```bash
# See the actual error
docker compose logs postgres | tail -n 30
```

**Most common causes:

1. **Port collision** — something else is using `15432`.

```bash
ss -tlnp | grep 15432  # or lsof -i :15432
```

Fix: change the port in `docker-compose.yml` or stop the conflicting service.

2. **Disk full** — Postgres needs temp space for WAL.

```bash
df -h /var/lib/docker  # or wherever Docker stores data
```

3. **Container already exists from a previous run** — the old one is still alive.

```bash
# Brute-force fix
docker compose down -v  # WARN: this drops all data volumes
docker ps -a | grep oracle
# remove any stragglers
docker rm -f <container-name>
```

---

### Neo4j browser at localhost:17474 shows "Connection refused"

**What it looks like:**

```
This site can not be reached
```

**Diagnose:**

```bash
docker compose logs neo4j | tail -n 30
```

**Common causes:**

- Neo4j is still booting: it takes 60-90 seconds. The bootstrap script waits, but the browser may time out. Just wait and refresh.
- Wrong password: default is `neo4j/neo4j_secret`. If you changed `NEO4J_PASSWORD` in `.env`, make sure the browser login uses `neo4j/<your-new-password>`.
- `dbms.memory.heap.initial_size` is too high for your host RAM: reduce it in the Neo4j environment block.

---

### `tei-emb` or `gliner` fail to start

**Typical symptoms:**

```
ERROR: NVIDIA driver compatibility
# or
tei-emb: OOMKilled
```

**Check 1: NVIDIA runtime is available.**

```bash
docker run --rm --gpus all nvidia/cuda:12.0-base nvidia-smi
```

If this fails, enable the Docker GPU runtime: https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/install.html

**Check 2: free VRAM.**

```bash
nvidia-smi  # look at the top row for "Used / Total"
```

te and GLiNER together want ~10-11GB VRAM. If your GPU has <12GB, run them on separate GPU nodes or scale down the models.

---

### Worker logs `NATS: no responders available for request`

**What it means:** The worker can connect to NATS, but the expected stream subjects do not exist.

**Fix:**

```bash
# Re-initialize JetStream streams
python scripts/init-nats-streams.py
```

Or, if running inside Docker:

```bash
docker compose up oracle-nats-init
```

---

## Runtime failures

### LiteLLM returns 4xx/5xx errors

**LiteLLM proxy rejects requests:**

```bash
# Check proxy health
curl -s http://localhost:4000/health
```

If healthy, check the proxy logs:

```bash
docker compose logs litellm | tail -n 30
```

Common issues:
- **Rate limited:** Add a fallback model in `config/litellm-config.yaml`.
- **Wrong API key:** Verify `OPENROUTER_API_KEY` is set correctly in `.env`.
- **Model string not matched:** Check the `model_list` in `config/litellm-config.yaml` and ensure your request uses a matching `model_name`.

### Qdrant returns "collection not found"

This means the ingestion pipeline never ran or failed before reaching the vector store step.

**Fix: force a re-run on your test corpus:**

```bash
python -m pytest tests/test_complete_e2e.py -xvs  # this re-runs the full pipeline
```

Or manually trigger the ingestion pipeline through the worker.

### GPU out of memory during extraction

**Symptom:** Worker logs show `CUDA out of memory`.

**Immediate fix:**

```bash
# Stop the GPU services and restart with lower batch size
docker compose stop tei-emb gliner
# Reconfigure the TEI args in docker-compose.yml: lower max-concurrent-requests
```

**Proper fix:** Split TEI and GLiNER onto different GPU nodes, or upgrade GPU. See [WORKER_GUIDE.md](WORKER_GUIDE.md). If you only have a single GPU, consider running `tei-emb` without GPU:

```bash
# CPU-only mode
docker compose stop tei-emb
# Edit docker-compose.yml, remove the GPU section from tei-emb
docker compose up -d tei-emb
```

### Investigation cannot resume

**Symptom:** `InvestigationState.load()` returns `None` or the investigation starts from scratch.

**Diagnose:**

```bash
# Look for checkpoints
psql -h localhost -p 15432 -U oracle -d oracle -c "SELECT * FROM checkpoints WHERE investigation_id = 'your-inv-id';"
```

If nothing appears:
1. Check the worker is configured with `POSTGRES_DSN` pointing at the right database.
2. Verify the connection string in `.env` matches what the container sees.

---

## E2E test failures

### `test_e2e_without_litellm.py` fails with `no live workers`

**Diagnose:**

```bash
# Verify worker is running
docker ps | grep oracle-worker
# Verify NATS connectivity
nats str info ORACLE_WORKERS
```

If no worker is listed, start one:

```bash
docker compose up -d worker
```

If a worker is listed but `no live workers`: the worker is running but has not registered its capabilities. Check the worker logs for NATS authentication failures or `capability_registration` errors.

---

*Last updated: 2026-05-17*
