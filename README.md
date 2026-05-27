# ORACLE

**Omnidirectional Research Agent with Corpus Logic and Epistemological Engine**

ORACLE is a distributed autonomous research system that ingests large document corpora, builds a living knowledge graph, and conducts open-ended investigations.

---

## What it is

- **Ingestion pipeline** — parse, chunk, and embed documents from hundreds of file types.
- **Knowledge graph** — entities, relationships, and claims stored in Neo4j.
- **Vector search** — semantic chunk retrieval via Qdrant.
- **Research agent** — LangGraph orchestrates specialist agents that investigate hypotheses.
- **Distributed workers** — NATS JetStream dispatches tasks to GPU and CPU workers.
- **Report generation** — publish structured investigation reports.

---

## Quick start

Prerequisites: Linux, Docker, NVIDIA GPU with CUDA 12+ (for GPU workers), one LLM API key.

```bash
# 1. Clone and configure
git clone <repo-url> oracle && cd oracle
cp .env.example .env
# Edit .env and set your keys

# 2. Start infrastructure
./scripts/bootstrap.sh

# 3. Verify
python -m pytest tests/e2e_validation.py -xvs
```

For detailed steps, see [INSTALL.md](INSTALL.md).

---

## Documentation

| Document | Purpose |
|----------|---------|
| [INSTALL.md](INSTALL.md) | Fresh install from zero to running |
| [WORKER_GUIDE.md](WORKER_GUIDE.md) | Single and multi-node worker setup |
| [ENV_REFERENCE.md](ENV_REFERENCE.md) | Every environment variable |
| [ARCHITECTURE.md](ARCHITECTURE.md) | Services, data flow, and scaling model |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common failures and fixes |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Build, test, and extend from source |
| [E2E_VALIDATION.md](E2E_VALIDATION.md) | Validate a fresh install |

---

## Architecture at a glance

```
 Controller node
  ┌──────────┐  ┌──────────┐  ┌──────────┐
  │ Postgres │  │   NATS   │  │  Neo4j   │
  └──────────┘  └──────────┘  └──────────┘
  ┌──────────┐  ┌──────────┐  ┌──────────┐
  │ LiteLLM  │  │  Qdrant  │  │  Worker  │
  └──────────┘  └──────────┘  └──────────┘

 GPU Node (optional)
  ┌─────────────────┐  ┌─────────────────┐
  │  tei-emb        │  │  gliner         │
  │ (embeddings)    │  │ (N.E.R.)        │
  └─────────────────┘  └─────────────────┘
```

For details, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Contributing

See [DEVELOPMENT.md](DEVELOPMENT.md).

---

*Last updated: 2026-05-17*
