# ORACLE — Master Working TODO
**Created:** 2026-05-13
**Status:** Phases 0-1 nearly complete. Phases 2-10 + Swarm remaining.
**Rule:** Update this file after every task. Change [ ] to [x] and append completion notes.
         Never delete history. Always commit before moving to next item.

---

## STATUS FORMAT
[ ] TODO = not started
[~] IN PROGRESS = currently working
[x] DONE = implemented, tested, committed, merged

---

## PHASE 0 — Infrastructure (90% complete)

[ ] Neo4j with GDS plugin in docker-compose
  Note: Required for Phase 2. Image: neo4j:5-community with GDS library.

[ ] infinity-emb service in docker-compose (replaces/augments TEI for 10-50x throughput)
  Note: docs validate infinity-emb over TEI. May need GPU mount.

[ ] API keys configuration (Groq, Gemini, OpenRouter)
  Note: Store in env/config, never hardcoded. Blocks Phase 3.

[ ] LiteLLM Gateway proxy in docker-compose
  Note: docs/ORACLE_SWARM_ARCHITECTURE.md validates for multi-model load balancing.

[ ] Redis service in docker-compose
  Note: For caching/sessions. Required by multiple components per docs.

[ ] PostgreSQL service in docker-compose
  Note: For LangGraph checkpointing at scale. SQLite default, PostgreSQL for production.

[ ] Prometheus + Grafana stack in docker-compose
  Note: docs/MONITORING_OBSERVABILITY_STRATEGY.md.

---

## PHASE 1 — Ingestion Pipeline (80% complete, needs cleanup & hardening)

[~] Code cleanup: consolidate duplicate files
  - coordinator.py (640L) + coordinator_optimized.py (731L) → single coordinator.py
  - parser.py + parser_v2_backup.py + parser_v2_optimized.py → single parser.py
  - entity_extraction.py + entity_extraction_optimized.py + entity_extraction_spacy_old.py → single file
  - file_discovery.py + file_discovery_v2.py → single file
  - chunking.py + chunking_enhanced.py → single file
  - Remove dead test files from investigation loops

[ ] NATS consumer wired into ingestion pipeline
  Note: nats_bus.py publisher works; consumer exists but not integrated into embedding flow.

[ ] SQLite ingestion ledger
  Note: Track which files/chunks are ingested for incremental re-ingestion.

[ ] Fault tolerance & retry logic at pipeline level

[ ] Incremental re-ingestion (detect changed files, only re-process deltas)

[ ] Progress tracking with persistence (survive restarts mid-pipeline)

[ ] Formalize error handling system (structured error taxonomy, not just logging)

[ ] Large-scale ingestion test against 300GB corpus
  Note: Current test uses 21 files. Need real-world scale verification.

[ ] CI/CD pipeline with automated tests on commit

---

## PHASE 2 — Knowledge Graph Layer (EMPTY — oracle/knowledge_graph/__init__.py only)

[ ] Neo4j connection pool with authentication and async driver

[ ] Schema definition: Node types
  - Entity (person, org, concept, location, event, date, quantity)
  - Chunk (text chunk with embeddings)
  - Document (source document metadata)
  - Claim (assertion with confidence score)
  - Inference (derived conclusion)
  - Source (external citation)

[ ] Schema definition: Relationship types
  - MENTIONED_IN (entity → chunk)
  - RELATES_TO (entity ↔ entity)
  - SUPPORTED_BY (claim → chunk/entity)
  - CONTRADICTS (claim ↔ claim)
  - DERIVED_FROM (inference → claim)
  - CITES (document → source)

[ ] Cypher query builder (typed, parameterized, safe)

[ ] Graph creation from ingested chunks/entities (auto-link during ingestion)

[ ] Entity resolution / deduplication (merge same-entity across documents)

[ ] GDS PageRank integration (entity importance scoring)

[ ] GDS Louvain community detection (topic clustering)

[ ] Algorithm result storage model

[ ] Provenance graph: Claim schema with confidence scoring

[ ] Provenance: Inference chain tracking

[ ] Provenance: Contradiction detection

[ ] Provenance: Source attribution for every claim

[ ] Graph query caching layer

[ ] Graph export system (JSON for 3d-force-graph visualization)

[ ] Knowledge graph test suite

---

## PHASE 3 — Research Agent Core (EMPTY — oracle/agent/__init__.py only)

[ ] LangGraph orchestrator (main investigation state machine)

[ ] InvestigationState data model (full schema for pause/resume)

[ ] Agent state machine with super-step boundaries

[ ] Tool registry (dynamic loading/unloading)

[ ] Context manager (history, retrieved context, injected knowledge)

[ ] Memory system integration (Honcho for persistent cross-session context)

[ ] Tool: Graph query tool (Neo4j)

[ ] Tool: Vector search tool (Qdrant)

[ ] Tool: Entity extraction tool (on-demand GLiNER2)

[ ] Tool: Web search tool (external research)

[ ] Tool: Reasoning tool (multi-model LLM with fallback)

[ ] Multi-model orchestration:
  - Model selection by task type
  - Fallback chain (primary → secondary → tertiary)
  - Cost tracking and budget limits
  - LiteLLM integration

[ ] Specialist agents (6):
  - SourceCritic
  - Historian
  - Statistician
  - DevilsAdvocate
  - PatternDetector
  - ReportWriter

[ ] Investigation planner (decompose query into steps)

[ ] Step executor (run each step with tools)

[ ] Result aggregator (combine step results)

[ ] Investigation journal (rolling Markdown with AI summaries)

[ ] Hypothesis management (Hypothesis class, confidence tracking, evidence scoring)

[ ] SQLite/PostgreSQL checkpointing (AsyncSqliteSaver)

[ ] Agent lifecycle tests

[ ] Tool integration tests

[ ] End-to-end investigation workflow tests

---

## PHASE 4 — TUI Interface (EMPTY — oracle/tui/__init__.py only)

[ ] Textual TUI application

[ ] Main layout: multi-panel architecture

[ ] Investigation panel

[ ] Agent log panel

[ ] Corpus stats panel

[ ] Command system (/investigate, /status, /corpus, etc.)

[ ] Status display

[ ] Log display with colorization

[ ] Graph preview widget

[ ] Keyboard shortcuts

[ ] Theme system (oracle.tcss, cyberpunk theme)

[ ] Command palette (fuzzy search)

[ ] TUI event handling (async events from pipeline)

[ ] TUI test suite

---

## PHASE 5 — Visualization Engine (EMPTY — oracle/visualization/__init__.py only)

[ ] FastAPI server

[ ] API: GET /api/graph — export knowledge graph as JSON

[ ] API: GET /api/entities — list entities with metadata

[ ] API: GET /api/chunks/{id} — chunk content with context

[ ] API: GET /api/search — vector search endpoint

[ ] API: GET /api/stats — corpus/graph statistics

[ ] 3d-force-graph frontend (knowledge.html, WebGL)

[ ] Node styling (colors/sizes by entity type)

[ ] Edge styling (particles, colors by relationship type)

[ ] Interaction: click expand/collapse

[ ] Interaction: tooltips

[ ] Interaction: camera controls

[ ] Performance: incremental loading

[ ] Performance: node sampling for large graphs

[ ] Export: PNG, SVG, PDF

[ ] Visualization test suite

---

## PHASE 6 — Report Generation (EMPTY — oracle/reporting/__init__.py only)

[ ] Report compiler

[ ] Citation builder (full bibliography)

[ ] Report templates (Jinja2)

[ ] Sections: executive summary, findings, evidence chains, recommendations, methodology

[ ] Markdown generation

[ ] HTML generation

[ ] PDF export

[ ] DOCX export

[ ] Quality assurance checks

[ ] Report distribution

[ ] Report test suite

---

## PHASE 7 — Hermes Integration (NO CODE)

[ ] ACP communication protocol

[ ] CLI interface (oracle CLI with subcommands)

[ ] MCP server: web search

[ ] MCP server: code execution

[ ] MCP server: graph query

[ ] Memory integration (Honcho)

[ ] Hermes skill (oracle.md documentation)

[ ] Hermes integration tests

---

## PHASE 8 — Testing & QA (NO COVERAGE BEYOND INGESTION)

[ ] Unit tests: knowledge graph (80%+ coverage)

[ ] Unit tests: agent (80%+ coverage)

[ ] Unit tests: TUI

[ ] Unit tests: visualization

[ ] Unit tests: report generation

[ ] Integration tests (all component interactions)

[ ] End-to-end workflow tests

[ ] Performance benchmarks (against docs targets)

[ ] Load testing with large corpus

[ ] Stress testing

[ ] Security tests

[ ] CI/CD pipeline

---

## PHASE 9 — Documentation Enhancement

[ ] README.md (quick start, installation, usage)

[ ] Configuration reference

[ ] Troubleshooting guide

[ ] Architecture deep-dive

[ ] Contribution guidelines

[ ] API documentation

[ ] Performance tuning guide

[ ] Schema migration strategy

[ ] Backup and restore procedures

---

## PHASE 10 — Deployment & Operations

[ ] Production deployment process

[ ] Monitoring (Prometheus + Grafana dashboards)

[ ] Alerting rules

[ ] Scheduled backups (Neo4j, Qdrant, SQLite)

[ ] Tested restore procedures

[ ] Zero-downtime update procedures

[ ] Access control / API authentication

[ ] Encryption at rest

[ ] Encryption in transit (TLS)

[ ] Secrets management

[ ] 300GB corpus ingestion benchmark

---

## SWARM — Distributed Architecture (FUTURE)

[ ] LiteLLM Gateway cluster

[ ] NATS JetStream cluster

[ ] Worker pool across multiple GPUs

[ ] PostgreSQL migration (multi-writer)

[ ] LangGraph horizontal scaling

[ ] Long-running persistence (months)

[ ] Swarm coordination protocol

---

## HOUSEKEEPING RULES (applies to all work)

0. Read `docs/ENGINEERING_DEFINITION_OF_DONE.md` before starting any implementation. All tasks MUST satisfy its criteria. Every handoff must include required metadata fields (changed_files, tests_run, commit_hash, residual_risk, etc.).
0b. Before marking any phase complete, follow `docs/PHASE_COMPLETION_PROTOCOL.md` exactly — all 12 steps in order. Never skip steps.
0c. After every pipeline-affecting change: run the E2E regression gate (`python tests/test_complete_e2e.py`). The gate MUST pass before committing. Failure diagnostics are in `tests/e2e_results.json`. See `docs/E2E_REGRESSION_GATE.md` for criteria.
1. After every task: git add, commit with clear message, merge to main
2. After every phase: run full E2E test, verify no regressions
3. Regularly: scan for dead files, backup files, debug artifacts — delete them
4. Regularly: profile hot paths — embed_batch, parser, chunker, vector writes
5. Always: async where possible, batch where possible, zero blocking calls
6. Always: no dead code, no TODOs left unresolved, no commented-out blocks
7. When stuck: re-read relevant docs, write plan in this file, research, then implement
8. When moving between phases: full scan of docs for that phase first

---

## COMPLETION LOG

### Phase 0/1 Cleanup — 2026-05-13 (IN PROGRESS)
- [x] Fixed 76% Qdrant data loss (duplicate chunk IDs)
- [x] Added NATS JetStream to docker-compose
- [x] Created nats_bus.py (publisher working, consumer scaffold)
- [x] Created vector_store.py abstraction
- [x] Cleaned up 9 dead test files
- [x] Merged fix/alternative-qdrant-approach to main
- [~] Still need: consolidate remaining duplicate files (coordinator, parser, etc.)
