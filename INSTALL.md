# ORACLE Installation Guide

> Getting ORACLE running — from a fresh machine to a working research agent.

**Estimated time:** 30-60 minutes (most is waiting for Docker).

---

## What you need

- Linux with Docker and Docker Compose
- NVIDIA GPU with CUDA 12+ (for GLiNER2 + embedding acceleration)
- One API key (OpenRouter free tier works)
- 16GB+ RAM, 40GB+ disk, CUDA 12+

---

## 1. Clone and enter the repo

```bash
git clone <your-repo-url> oracle
cd oracle
```

---

## 2. Configure environment

Copy the template and fill in your keys.

```bash
cp .env.example .env
```

Edit `.env` with at minimum:

```bash
# Required — get a free key at openrouter.com/keys
OPENROUTER_API_KEY=sk-or-v1-...

# Required — any 32-char hex string
LITELLM_MASTER_KEY=$(openssl rand -hex 32)

# Required — any strong password
NEO4J_PASSWORD=<your-neo4j-password>
POSTGRES_PASSWORD=<your-postgres-password>
NATS_AUTH_TOKEN=<your-nats-token>
```

Everything else can stay at defaults for a first install.

---

## 3. Start infrastructure

```bash
./scripts/bootstrap.sh
```

This pulls images, starts services, and waits for health checks. It can take 5-10 minutes on first run while it downloads Neo4j, Qdrant, and the rest.

When it finishes, you will see:

```
[OK] Phase 0 infrastructure is ready.

Service endpoints:
  PostgreSQL:  localhost:15432
  NATS:        localhost:4222
  NATS mon:    localhost:8222
  LiteLLM:     localhost:4000
  Neo4j:       localhost:17474 (browser), localhost:17687 (bolt)
  Qdrant:      localhost:16333
```

Test each one:

```bash
curl -s http://localhost:17474 | head -n1  # Neo4j
```

```bash
curl -s http://localhost:4000/health          # LiteLLM
```

---

## 4. Verify installation

```bash
python -m pytest tests/e2e_validation.py -xvs
```

If `pytest` is not available, install it first:

```bash
pip install pytest pytest-asyncio
```

Expected: all tests pass. If anything fails, see [TROUBLESHOOTING.md](TROUBLESHOOTING.md).

---

## 5. Start a GPU worker (optional, on the same or another GPU node)

**On the controller machine with a GPU:**

```bash
docker compose --profile gpu up -d tei-emb gliner
```

Verify GPU services:

```bash
curl -s http://localhost:7997/health  # TEI
curl -s http://localhost:8001/health   # GLiNER
```

---

## 6. Start the ingestion worker

```bash
docker compose --profile gpu up -d worker
```

Check the worker health endpoint:

```bash
curl -s http://localhost:18080/health
```

---

## Next steps

- **Add more workers:** See [WORKER_GUIDE.md](WORKER_GUIDE.md)
- **Configure more models:** See [ENV_REFERENCE.md](ENV_REFERENCE.md)
- **Run the first investigation:** See the `oracle/` CLI — `python -m oracle.cli --help`
- **Troubleshoot:** See [TROUBLESHOOTING.md](TROUBLESHOOTING.md)

---

## Quick commands reference

| Command | Purpose |
|---------|---------|
| `docker compose up -d` | Start all core services |
| `docker compose --profile gpu up -d` | Start GPU services |
| `docker compose --profile monitoring up -d` | Start Prometheus + Grafana |
| `docker compose logs -f <service>` | Watch a specific service |
| `docker compose down` | Stop everything |
| `docker compose down -v` | Stop and wipe data volumes |
| `python -m pytest tests/e2e_validation.py -xvs` | Run E2E validation |

---

*Last updated: 2026-05-17*