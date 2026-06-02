# ORACLE Troubleshooting Guide

> Common failures, what they look like, and how to fix them.

---

## Bootstrap / install failures

### `docker compose up -d` stalls or a core service never turns healthy

**What it looks like:**

```
docker compose up -d
# one or more services stay in "starting" or "unhealthy"
```

**Diagnose:**

```bash
docker compose ps
docker compose logs postgres | tail -n 30
docker compose logs nats | tail -n 30
docker compose logs qdrant | tail -n 30
docker compose logs litellm | tail -n 30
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

### FalkorDB browser at localhost:13500 does not load

**What it looks like:**

```
This site can’t be reached
```

**Diagnose:**

```bash
docker compose ps falkordb falkordb-browser
docker compose logs falkordb | tail -n 30
docker compose logs falkordb-browser | tail -n 30
```

**Common causes:**

- FalkorDB is still starting. Wait for `falkordb` to go healthy, then refresh.
- `falkordb-browser` depends on `falkordb`; if the database is unhealthy, the browser will not be useful.
- An old `oracle-neo4j` container may exist, but it is not part of the active stack.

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
docker compose --profile manual-start up nats-init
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

**Fix: force a re-run on a small local corpus:**

```bash
mkdir -p tmp/oracle-smoke-corpus
cat <<'EOF' > tmp/oracle-smoke-corpus/sample_text.txt
ORACLE smoke test input.
EOF
.venv/bin/python tests/test_complete_e2e.py --corpus tmp/oracle-smoke-corpus --output tmp/oracle-smoke-output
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

## Benchmark and throughput scripts moved out of the root

The benchmark and throughput scripts now live under `benchmarks/scripts/`.

Examples:

```bash
python benchmarks/scripts/benchmark_bible_ingestion.py --help
python benchmarks/scripts/oracle_benchmark_suite.py
```

## `docker compose up -d` warns about `oracle-neo4j` as an orphan

The active stack now uses **FalkorDB**, not Neo4j. If you previously ran an older compose file, Docker may warn about an orphaned `oracle-neo4j` container.

What it means:

- It is leftover state from an older stack definition.
- It does not mean the current compose file is trying to start Neo4j.

What to do:

```bash
docker ps -a --format 'table {{.Names}}\t{{.Status}}'
```

If you no longer need the old container, remove it manually:

```bash
docker rm -f oracle-neo4j
```

## Worker health is green but logs show `fetch_error`

Symptom:

- `docker compose ps` shows `worker` as healthy
- `docker compose logs worker` shows repeated:
  `fetch_error capability=...: nats: ServiceUnavailableError`

Observed state on 2026-05-29:

- `nats-init` completed successfully
- restarting `worker` did not clear the errors
- the local ingestion smoke test still passed independently

What to check:

```bash
docker compose --profile manual-start up nats-init
docker compose restart worker
docker compose logs --tail=80 worker
```

Additional clue seen in the worker logs:

- `stream_error ... duplicate subjects detected`

Interpretation:

- the container health endpoint is not a sufficient signal for worker readiness
- there is likely a JetStream stream/consumer configuration issue or stale NATS state

Recommended stance for now:

- treat the worker as **noisy / partially operational**
- use the explicit ingestion smoke test in `INSTALL.md` to validate the pipeline

---

*Last updated: 2026-05-29*
