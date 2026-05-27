# ORACLE Development Guide

> How to build, test, and run ORACLE from source.

**Prerequisites:** Python 3.12+, Docker, Docker Compose.

---

## Repo layout

```
oracle/                 # Main Python package
  ingestion/            # Ingestion pipeline (parser, embedder, etc.)
  knowledge_graph/      # Neo4j graph operations
  agent/                # LangGraph investigation orchestration
  tui/                  # Textual TUI
  reporting/            # Report generation
  visualization/          # FastAPI + 3D graph visualization
  worker_pool/          # NATS worker pool management
tests/                  # Pytest suite
scripts/                # Bootstrap + operational scripts
config/                 # LiteLLM, Grafana, Prometheus configs
docker/                 # Dockerfiles + gliner server
docs/                   # Detailed design docs
test_corpus/            # Small test corpus for dev
```

---

## Local Python development (no Docker)

### 1. Install dependencies

```bash
# Recommended: use a virtual environment
python3.12 -m venv .venv
source .venv/bin/activate

# Install the package in editable mode
pip install -e ".[dev]"
```

### 2. Start only the infrastructure in Docker

You need Neo4j, Qdrant, Postgres, and NATS for local dev. LiteLLM is recommended but not strictly required for unit tests (see `test_e2e_without_litellm.py`).

```bash
docker compose up -d nats qdrant neo4j
```

### 3. Run the test suite

```bash
# Full suite (needs infrastructure + LiteLLM + GPU)
pytest -xvs

# Fast unit tests (no external services)
pytest tests/test_config.py tests/test_nats_protocol.py -xvs

# E2E without LLM (needs infrastructure)
pytest tests/test_e2e_without_litellm.py -xvs
```

---

## Making changes

### Code style

Black and Ruff are configured in `pyproject.toml`. Run them before committing:

```bash
black oracle/ tests/
ruff check --fix oracle/ tests/
```

### Test everything you change

If you touch `oracle/ingestion/chunking.py`, add or update `tests/test_chunking.py`. If no test exists, write a minimal one.

### Configuration changes

The config lives in `oracle/config.py` and `oracle/config_cli.py`.

- Add new fields to the dataclass in `config.py`.
- Add CLI parsing in `config_cli.py`.
- Update the `.env.example` template with the new variable.

---

## Adding a specialist agent

Specialist agents are defined in `oracle/agent/specialists.py`. Each agent is a function that receives a `TaskContext` and returns a `SpecialistResult`.

Example:

```python
@specialist_registry.register("my_specialist")
class MySpecialist(Specialist):
    def run(self, context: TaskContext) -> SpecialistResult:
        return SpecialistResult(
            output="Analysis complete",
            confidence=0.95,
            citations=[]
        )
```

---

## Docker development workflow

### Rebuild the worker image after code changes

```bash
# Default CPU variant
docker build -f Dockerfile.worker --target cpu -t oracle-worker:latest .

# GPU variant
docker build -f Dockerfile.worker --target gpu -t oracle-worker:gpu .
```

### Run the worker with your local code (bind mount)

```bash
docker run -it --rm \
  --env-file .env \
  -v $(pwd)/oracle:/app/oracle:ro \
  oracle-worker:latest
```

---

## Debugging tips

- **Investigation not resuming:** Check `checkpoints` table in Postgres or the checkpoint file in `checkpoints/`.
- **Pipeline stuck:** Check `orchestrator` logs — if the coordinator crashed, the pipeline stops but does not report failure.
- **NATS tasks not being acknowledged:** If a task finishes but stays in the JetStream pending counter, the worker may have crashed before calling `msg.ack()`. Check worker logs.

---

*Last updated: 2026-05-17*
