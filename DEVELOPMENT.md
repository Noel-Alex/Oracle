# ORACLE Development Guide

> How to build, test, and run ORACLE from source.

**Prerequisites:** Python 3.12+, Docker, Docker Compose.

---

## Repo layout

```
oracle/                      # Main Python package
  ingestion/                 # Ingestion pipeline
    entity_classifier.py     #   GLiNER label → typed graph node mapping (645 lines)
    relationship_inference.py #   Pattern-based relationship typing (699 lines, 27 rules)
    relex_inline.py          #   Inline GLiNER-Relex scoring (zero-dep, ~317 rel/sec)
    entity_resolution.py     #   Exact/fuzzy/alias entity dedup
    dispatcher.py            #   NATS-based file dispatch with classifier+inference wiring
    coordinator.py           #   Monolithic coordinator (legacy, being replaced by NATS)
    ledger.py                #   Per-file, per-stage tracking with retry queue (903 lines)
    performance_profiler.py  #   Stage-level metrics and bottleneck detection (427 lines)
    metrics.py               #   Prometheus ingestion metrics
  knowledge_graph/           # FalkorDB graph operations
    __init__.py              #   Typed entity/relationship merges, investigation writes (1,070 lines)
    investigation_writer.py  #   Investigation artifact persistence (428 lines)
  agent/                     # LangGraph investigation orchestration
    specialists.py           #   6 specialist agents with ModelRouter wiring (784 lines)
    specialist_schemas.py    #   Pydantic output models (280 lines)
    dispatcher.py            #   Distributed NATS agent dispatch (472 lines)
  tools/                     # Typed tool system
    schemas.py               #   Pydantic I/O schemas for 8 base tools
    registry.py              #   ToolRegistry singleton with demo+real executors (339 lines)
    executors.py             #   8 base tool backends (FalkorDB, Qdrant, TEI, LiteLLM) (1,568 lines)
    new_tools.py             #   4 domain tool backends (970 lines)
  tui/                       # Textual TUI (terminal monitoring)
  reporting/                 # Report generation
    report_engine.py         #   Confidence blending + provenance chains (503 lines)
    generator.py             #   Markdown/HTML/PDF/DOCX export (198 lines)
  benchmarks/                # Offline benchmark suite
    quality_checks.py        #   7 categories, 30 checks (1,462 lines)
    stress_test.py           #   6 scenarios (1,233 lines)
    throughput_benchmarks.py #   Per-stage + pipeline benchmarks (997 lines)
  worker_pool/               # NATS worker pool management
  telemetry/                 # Structured logging, Prometheus metrics, OTEL tracing
  profiles.py                # Corpus profile system (epstein_files, bible_kjv, default)
  investigation_graph.py     # 8-node dynamic LangGraph investigation (1,019 lines)
  investigation_state.py     # Hypothesis lifecycle, contradiction detection (582 lines)
  checkpointer.py            # PostgreSQL LangGraph checkpointing (175 lines)
  model_router.py            # LLM routing with keyword classification (460 lines)
  worker.py                  # NATS worker entrypoint (1,099 lines)
tests/                       # Test suite
  test_complete_e2e.py       # Minimal smoke validation
  test_e2e_without_litellm.py # Main throughput-oriented E2E validation
scripts/                     # Bootstrap + operational scripts
  precompute_graph_layout.py # Server-side graph layout computation
  diagnostics/               # Local operational helpers
config/                      # LiteLLM, Grafana, Prometheus configs
docker/                      # Dockerfiles + gliner server
docs/                        # Detailed design docs (28 files)
test_corpus/                 # Optional local-only corpus, ignored by git
```

---

## Local-only data

The repository no longer tracks sample corpora, generated graph outputs, or benchmark input data such as `bible_kjv.txt`.

- Keep ad hoc corpora in `test_corpus/` or `oracle/test_corpus/` locally when you need them.
- Keep benchmark-only input files such as `bible_kjv.txt` in the project root locally when running the TEI benchmark scripts.
- Use the smoke-test snippets in [README.md](README.md) and [INSTALL.md](INSTALL.md) if you want a minimal reproducible corpus without restoring the old tracked fixtures.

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

You need FalkorDB, Qdrant, Postgres, and NATS for local dev. LiteLLM is optional for the retained validation scripts.

```bash
docker compose up -d postgres nats qdrant falkordb
```

### 3. Run the test suite

```bash
# Main throughput-oriented validation (needs infrastructure; LiteLLM skipped)
pytest tests/test_e2e_without_litellm.py -xvs

# Minimal smoke validation for ingestion correctness
pytest tests/test_complete_e2e.py -xvs
```

---

## Benchmark suite

All benchmarks run offline with synthetic data — no external services required:

```bash
# Quality checks — 7 categories, 30 individual checks
# Verifies: entity classification, entity resolution, relationship inference,
#           graph write idempotency, provenance chains, typed entity completeness,
#           profile consistency
python -m oracle.benchmarks.quality_checks

# Stress tests — 6 scenarios
# Verifies: large corpus discovery, document batch handling, connection pool
#           exhaustion, deep traversal, entity resolution at scale,
#           extraction concurrency
python -m oracle.benchmarks.stress_test --quick

# Throughput benchmarks — per-stage and full pipeline
# Measures: parse, chunk, embed, extract, graph write, full pipeline ops/sec
#           with mean/median/p95/p99 latency and bottleneck identification
python -m oracle.benchmarks.throughput_benchmarks --iterations 5

# Cross-module import verification
python -c "from oracle.investigation_graph import build_investigation_graph; print('OK')"
python -c "from oracle.tools.executors import wire_all_executors; print('OK')"
python -c "from oracle.tools.new_tools import wire_domain_executors; print('OK')"
python -c "from oracle.knowledge_graph.investigation_writer import write_investigation_graph; print('OK')"
```

---

## Key modules reference

### Typed knowledge graph

Entities are stored with multi-label FalkorDB nodes. The pipeline during ingestion is:

```
GLiNER extraction → entity_classifier.py → relationship_inference.py (pattern) + relex_inline.py (Relex) → _merge_relationships() → graph MERGE
```

- **`oracle/ingestion/entity_classifier.py`**: `classify_entity()`, `classify_entities_batch()`, `enrich_entities_for_graph()`. Maps GLiNER labels (`person`, `organization`, `location`, `date`, `event`, `money`, `law`) to concrete graph node types with sub-classification (org_type, loc_type, event_type).
- **`oracle/ingestion/relationship_inference.py`**: `RelationshipInferenceEngine` with `infer_relationships()` and `infer_all_from_chunk()`. 27 pattern rules covering all entity pair combinations. Returns typed (`KNOWS`, `PASSENGER_ON`, etc.) and generic (`RELATES_TO`) relationships.
- **`oracle/ingestion/relex_inline.py`**: `score_relations_inline()` — calls GLiNER-Relex API for joint NER+relation scoring. Maps 34 zero-shot Relex labels to 13 FalkorDB edge types via `RELATION_LABEL_MAP`. Runs inline during extract result handling (~317 rel/sec on encoder-forward pass).
- **`oracle/ingestion/dispatcher.py`**: `_merge_relationships()` combines pattern-inferred + Relex-scored relationships, deduplicating by (source_id, target_id, type). Pattern wins at confidence ≥0.7, Relex wins at <0.5, higher confidence wins in 0.5-0.7 range. Merged relationships flow through `inferred_relationships` payload field to GraphWorker.
- **`oracle/knowledge_graph/__init__.py`**: `_merge_entities_batched()` handles multi-label nodes via FOREACH/CASE Cypher. `_merge_typed_relations()` creates typed relationships from `inferred_relationships`. `write_investigation_graph()` persists investigation artifacts.

### Tool system

```
registry.py → executors.py (8 base) + new_tools.py (4 domain) → FalkorDB/Qdrant/TEI/LiteLLM
```

- **`oracle/tools/registry.py`**: Singleton `ToolRegistry` with Pydantic validation, demo fallbacks, and `run_tool()` API. `wire_all_executors()` replaces demo stubs with real backends.
- **`oracle/tools/executors.py`**: 8 base tool executors (graph_search, vector_search, entity_lookup, claim_trace, source_fetch, contradiction_check, model_call, report_note). Uses `functools.partial` to bake backend dependencies.
- **`oracle/tools/new_tools.py`**: 4 domain tool executors (temporal_query, relationship_path, passenger_list, financial_flow) with full Cypher query construction.

### Investigation pipeline

```
investigation_graph.py (LangGraph) → tools → investigation_state.py → investigation_writer.py → FalkorDB
                                                                     → report_engine.py → Markdown/HTML/PDF/DOCX
```

- **`oracle/investigation_graph.py`**: 8-node LangGraph state machine (planner, tool_dispatcher, evidence_collector, hypothesis_generator, orchestrator, challenger, reporter, completer). Dynamic loop with conditional routing via `_orchestrator_router()`.
- **`oracle/investigation_state.py`**: `InvestigationState` with hypothesis lifecycle, contradiction detection, evidence tracking, and hypothesis merging.
- **`oracle/knowledge_graph/investigation_writer.py`**: MERGE-based persistence of Investigation, Claim, Evidence, Hypothesis, Contradiction, Finding nodes with typed relationships. `read_investigation_state()` for round-trip.
- **`oracle/reporting/report_engine.py`**: `ReportEngine` takes real `InvestigationState`, computes confidence (40% base + 60% evidence, minus contradiction penalties, plus provenance bonus). `ReportGenerator` facade with Markdown/HTML/PDF/DOCX exporters.

### Agentic AI layer (Phase 4 — partial)

- **`oracle/agent/specialists.py`**: 6 specialists (SourceCritic, Historian, Statistician, DevilsAdvocate, PatternDetector, ReportWriter) wired to `ModelRouter` via `_call_model()`. Falls back to mock analysis when no router is available.
- **`oracle/agent/specialist_schemas.py`**: Pydantic models for all specialist outputs. **Not yet wired** — `parse_model_response()` methods produce minimal output from raw text.
- **`oracle/model_router.py`**: Task-aware LLM routing with keyword classification into 6 task classes, primary+fallback chains, exponential backoff on 429s, per-call metrics.

### Corpus profiles

- **`oracle/profiles.py`**: `CorpusProfile` dataclass and `ProfileRegistry` with built-in profiles for `epstein_files`, `bible_kjv`, and `default`. Configures entity types, chunk sizes, and relationship rules per dataset.

---

## Making changes

### Code style

Black and Ruff are configured in `pyproject.toml`. Run them before committing:

```bash
black oracle/ tests/
ruff check --fix oracle/ tests/
```

### Test everything you change

The in-repo validation surface is intentionally small now. If you add new behavior, either extend one of the retained E2E validations or add a new narrowly justified test instead of rebuilding the old broad test matrix by default.

Run the benchmark suite before submitting changes that touch ingestion, tools, or the investigation pipeline:

```bash
python -m oracle.benchmarks.quality_checks
python -m oracle.benchmarks.stress_test --quick
```

### Configuration changes

The config lives in `oracle/config.py` and `oracle/config_cli.py`.

- Add new fields to the dataclass in `config.py`.
- Add CLI parsing in `config_cli.py`.
- Update the `.env.example` template with the new variable.

---

## Adding a specialist agent

Specialist agents are defined in `oracle/agent/specialists.py`. Each agent extends the `Specialist` base class and is registered via `@specialist_registry.register("name")`:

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

Specialists are wired to `ModelRouter` via `_call_model()`. When no router is available, they fall back to `_mock_analysis()`.

---

## Adding a new tool

1. Define Pydantic input/output schemas in `oracle/tools/schemas.py` (base) or `oracle/tools/new_tools.py` (domain).
2. Register the schema in `oracle/tools/registry.py`'s `_init_schemas()`.
3. Write an async executor function that takes the validated input and returns a dict matching the output schema.
4. If a default demo executor is needed, add it to `_DEMO_EXECUTORS` in `registry.py`.
5. Wire the real backend in `wire_all_executors()` (executors.py) or `wire_domain_executors()` (new_tools.py).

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
- **Entity merging too aggressive:** Entities with similar names merge regardless of context. This is a known gap — context-aware disambiguation is planned but not yet implemented.
- **Graph writes not appearing:** Check that `enrich_entities_for_graph()` ran (classifier wired in dispatcher), pattern inference produced relationships, Relex inline scoring succeeded (check for `relex_inline_scored` log line), `_merge_relationships()` deduplicated them, and `_merge_typed_relations()` created typed graph edges.
- **Tool returning demo results:** The registry falls back to demo executors when backends aren't wired. Call `wire_all_executors(registry, ...)` with real backends before running investigations.

---

*Last updated: 2026-05-30*
