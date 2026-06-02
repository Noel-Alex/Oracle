# ORACLE Installation Guide

> Verified bring-up steps for the current repository state.

**Estimated time:** 15-30 minutes on a warm machine, longer if Docker images and models need to download.

## What You Need

- Linux
- Docker with the Compose plugin
- Python `3.12`
- Node.js and npm
- One LLM provider key for LiteLLM
- Optional NVIDIA GPU for dockerized `tei-emb` and `gliner`

- Optional NVIDIA GPU with 12GB+ VRAM for `tei-emb`, `gliner`, `coref`, and `relex` (inline relation extraction). All four GPU services co-exist at ~7.8GB.

## 1. Clone the Repo

```bash
git clone <your-repo-url> oracle
cd oracle
```

## 2. Configure `.env`

```bash
cp .env.example .env
```

Set at least:

```bash
POSTGRES_PASSWORD=<strong-password>
NATS_AUTH_TOKEN=<strong-token>
LITELLM_MASTER_KEY=<32-byte-hex>
OPENROUTER_API_KEY=<or another provider key>
```

Generate the LiteLLM master key with:

```bash
openssl rand -hex 32
```

## 3. Start The Core Docker Stack

```bash
docker compose up -d
```

This starts:

- `postgres`
- `nats`
- `litellm`
- `falkordb`
- `falkordb-browser`
- `qdrant`
- `worker`

Check status:

```bash
docker compose ps
```

## 4. Initialize NATS JetStream

This is a required post-start step for the current setup.

```bash
docker compose --profile manual-start up nats-init
```

The expected summary looks like:

```text
Summary: 0 created, 7 existing, 0 errors
Done.
```

## 5. Verify Core Endpoints

```bash
curl -fsS http://127.0.0.1:8222/healthz
curl -fsS http://127.0.0.1:16333/healthz
curl -fsS http://127.0.0.1:4000/health/liveliness
curl -fsS http://127.0.0.1:18080/health
```

Expected responses:

- NATS: `{"status":"ok"}` or `ok`
- Qdrant: `healthz check passed`
- LiteLLM: `"I'm alive!"`
- Worker: `{"status": "ok"}`

## 6. Optional: Start Monitoring

```bash
docker compose -f monitoring/docker-compose.monitoring.yml up -d
docker compose -f monitoring/docker-compose.monitoring.yml ps
```

Useful URLs:

- Grafana: `http://localhost:13000`
- Prometheus: `http://localhost:19090`
- Loki: `http://localhost:13100`
- Alertmanager: `http://localhost:19093`

## 7. Optional: Start GPU Services

If the host has a working NVIDIA runtime:

```bash
docker compose --profile gpu up -d tei-emb gliner coref relex
```

Verify:

```bash
curl -fsS http://127.0.0.1:7997/health    # TEI embeddings
curl -fsS http://127.0.0.1:8001/health    # GLiNER-bi-v2 entity extraction (5,400 ent/sec)
curl -fsS http://127.0.0.1:8003/health    # F-COREF pronoun resolution (344 chunks/sec)
curl -fsS http://127.0.0.1:8004/health    # GLiNER-Relex inline relation extraction (317 rel/sec)
```

Notes:

- `tei-emb` is required for the current embedding path.
- `gliner` runs GLiNER-bi-v2 (bi-encoder) for entity extraction. Optional if local Python can load it directly.
- `coref` runs F-COREF for pronoun resolution. Optional — set `ORACLE_ENABLE_COREF=true` to enable.
- `relex` hosts GLiNER-Relex-large (530M params) for inline relation extraction during the extraction phase. First startup downloads the model (~2GB, 1-2 min). No capability flag needed — runs automatically when `ORACLE_RELEX_URL` is set (defaults to `http://localhost:8004`).
- **GPU memory**: All four GPU services co-exist at ~7.8GB VRAM on a 12GB card (TEI ~2GB, GLiNER-bi ~370MB, coref ~500MB, Relex ~3GB).
- vLLM (MiniCPM5-1B, `:8002`) is deprecated but kept as optional fallback. Only used when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1` AND `ORACLE_ENRICHMENT_BACKEND=vllm`. Do not use in new deployments.

### 7.1 Verify Relex Relation Extraction

Run the Relex integration tests:

```bash
# Full test suite — health, model load, accuracy on 25 pairs, throughput, no-hallucination
python tests/test_relex_enrichment.py
```

Requirements: `pip install httpx`.

For legacy vLLM tests (only if vLLM is running and `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`):

```bash
python tests/test_vllm_enrichment.py --smoke
```

## 8. Start the Command Center Backend

Run this from the repo root:

```bash
set -a
source .env
export ORACLE_LEDGER_DSN="postgresql://oracle:${POSTGRES_PASSWORD}@localhost:15432/oracle"
export FALKORDB_HOST=localhost
export FALKORDB_PORT=17379
.venv/bin/python command-center/api/main.py
```

Expected backend URL:

- `http://localhost:8010`

Health check:

```bash
curl -fsS http://127.0.0.1:8010/health
```

## 9. Start The Frontend

In another terminal:

```bash
cd command-center/frontend
npm run dev -- --host 0.0.0.0
```

Expected frontend URL:

- `http://localhost:5173`

The Vite dev server proxies:

- `/api/*` to `http://localhost:8010`
- `/ws/*` to `ws://localhost:8010`

## 10. Run A Verified Ingestion Smoke Test

This is the fastest end-to-end validation path that was verified against the current repo.

```bash
mkdir -p tmp/oracle-smoke-corpus
cat <<'EOF' > tmp/oracle-smoke-corpus/sample_text.txt
ORACLE smoke test input.
This file verifies local file discovery and text parsing.
EOF

cat <<'EOF' > tmp/oracle-smoke-corpus/machine_learning.md
# Machine Learning Smoke Document

Embeddings map text into vectors.
Entity extraction should identify organizations, locations, and dates when present.
EOF

.venv/bin/python tests/test_complete_e2e.py \
  --corpus tmp/oracle-smoke-corpus \
  --output tmp/oracle-smoke-output
```

Expected result:

```text
Overall: PASS
```

The smoke pass verifies:

- file discovery
- document parsing
- semantic chunking
- embeddings via `tei-emb`
- Qdrant storage
- entity extraction

## 11. Run The Kept Throughput Validation

The main retained end-to-end validation path is the LiteLLM-free throughput run:

```bash
ORACLE_E2E_SKIP_LITELLM=1 .venv/bin/python tests/test_e2e_without_litellm.py
```

Artifacts:

- Markdown report: `reports/e2e-without-litellm-report.md`
- JSON result: `tests/e2e_results_no_litellm.json`

## Verified URLs

- Frontend: `http://localhost:5173`
- Backend: `http://localhost:8010`
- Backend health: `http://localhost:8010/health`
- FalkorDB browser: `http://localhost:13500`
- LiteLLM: `http://localhost:4000`
- NATS monitor: `http://localhost:8222`
- Qdrant dashboard: `http://localhost:16333/dashboard`
- Grafana: `http://localhost:13000`

## Current Caveats

- The compose file uses **FalkorDB**, not Neo4j, as the active graph service.
- A stale `oracle-neo4j` container may show up as an orphan from older runs.
- The dockerized `worker` currently logs recurring NATS `fetch_error` messages even after `nats-init` and a restart. Container health is green, but treat that worker path as noisy until fixed.

## Shutdown

```bash
docker compose down
docker compose -f monitoring/docker-compose.monitoring.yml down
```

Wipe persisted volumes only if you want a full reset:

```bash
docker compose down -v
docker compose -f monitoring/docker-compose.monitoring.yml down -v
```

## Related Docs

- [README.md](README.md)
- [TROUBLESHOOTING.md](TROUBLESHOOTING.md)
- [WORKER_GUIDE.md](WORKER_GUIDE.md)
- [monitoring/README.md](monitoring/README.md)

*Last updated: 2026-05-31*
