# Decision D019: Swarm-First Architecture (Supersedes D016)

**Date:** 2026-05-13  
**Category:** Architecture  
**Status:** ✅ Approved  
**Supersedes:** D016 (Scope Lock — Single Machine v1, Swarm v2)

## Decision

ORACLE is now **swarm-first**. The project will begin implementation at full-scale distributed architecture. The previous v1-first assumption (single machine, SQLite checkpointing, no message queue) is superseded.

All six infrastructure pillars are treated as **Phase 0/1**:

| Component | Role | Priority |
|-----------|------|----------|
| **PostgreSQL** | Checkpointing, investigation ledger | Phase 0 |
| **NATS JetStream** | Task distribution, async communication | Phase 0 |
| **LiteLLM Gateway** | Multi-model routing, failover, rate limiting | Phase 0 |
| **Docker Worker Pool** | Horizontal scaling, distributed ingestion | Phase 1 |
| **Shared Neo4j** | Knowledge graph, GDS algorithms | Phase 0 |
| **Shared Qdrant** | Vector storage, semantic search | Phase 0 |

## What Changed vs D016

| Aspect | D016 (v1-first, superseded) | D019 (swarm-first, active) |
|--------|-----------|-----------|
| Checkpoint storage | SQLite → later migrate to PostgreSQL | PostgreSQL from day one |
| Task distribution | Direct function calls | NATS JetStream from day one |
| Model routing | Direct API calls | LiteLLM Gateway from day one |
| Horizontal scaling | Phase 2+ after v1 works | Phase 1 with worker pool |
| Neo4j/Qdrant | Single-machine only | Shared services, multi-worker |
| Concurrent investigations | One at a time (SQLite lock) | Many at a time (PostgreSQL row-level locking) |

## Migration Context from v1 Docs

The following existing documents remain as **research artifacts and migration reference** — they document the work that brought us here but do not represent current architecture direction:

| Document | Status |
|----------|--------|
| `docs/IMPLEMENTATION_ROADMAP.md` | ⚠️ Superseded — v1-phase roadmap. Retain as migration context. |
| `docs/DECISION_LOG.md` entries D001, D015, D016 | ⚠️ Superseded — SQLite/Temporal decisions replaced. Retain for historical trail. |
| `docs/MASTER_TODO.md` | ⚠️ Superseded — v1-phase tasks. Replace with swarm-first task list. |
| `docs/RISK_ASSESSMENT.md` | ⚠️ Partially superseded — risk matrix needs swarm-first update. Retain as baseline. |
| `docs/ORACLE_AUGMENTED_MASTER_PLAN.md` | ⚠️ Partially superseded — validated tech stack remains relevant; implementation phases superseded. |
| `docs/ORACLE_SWARM_ARCHITECTURE.md` | ✅ Still valid — this is the swarm architecture spec we're building toward. |
| `docs/ORACLE_MULTI_MODEL_ORCHESTRATION.md` | ✅ Still valid — LiteLLM routing strategy applies to swarm-first. |
| `docs/ORACLE_HORIZONTAL_SCALING.md` | ✅ Still valid — describes the swarm we're building first. |
| `docs/ORACLE_AGENT_COMMUNICATION_PROTOCOL.md` | ✅ Still valid — agent communication model applies. |
| `docs/DECISION_D017_GPU_MUTEX.md` | ✅ Still valid — GPU mutex applies regardless of architecture. |
| `docs/DECISION_D018_MODEL_STACK.md` | ✅ Still valid — model stack unchanged. |
| `docs/CONFIGURATION_MANAGEMENT.md` | ✅ Still valid — config system applies to both. |
| `docs/NEO4J_OPTIMIZATION_DEEP_DIVE.md` | ✅ Still valid — Neo4j optimization applies to shared instance. |
| `docs/SECURITY_HARDENING_GUIDE.md` | ✅ Still valid — security principles apply. |
| `docs/DEPLOYMENT_AUTOMATION.md` | ✅ Still valid — deployment approach for swarm. |
| `docs/SCHEMA_MIGRATION_STRATEGY.md` | ✅ Still valid — applies to PostgreSQL now. |
| `docs/DISASTER_RECOVERY_PROCEDURES.md` | ✅ Still valid — DR procedures for swarm infrastructure. |
| `docs/MONITORING_OBSERVABILITY_STRATEGY.md` | ✅ Still valid — monitoring for swarm. |
| `docs/SMOKE_TEST_CORPUS_PLAN.md` | ✅ Still valid — test corpus applies. |
| `docs/TESTING_STRATEGY.md` | ✅ Still valid — testing approach applies. |
| `docs/MEDIA_HANDLING_STRATEGY.md` | ✅ Still valid — media handling unchanged. |

None of the superseded documents are deleted. They carry a "⚠️ Superseded" marker at the top of this document and will be updated in place with a header note when the migration is complete.

## What's Already Built (Reusable)

The existing codebase at `oracle/` contains substantial v1-oriented code that remains usable in the swarm-first context:

| Module | Reuse Assessment | Notes |
|--------|------------------|-------|
| `oracle/gpu_mutex.py` | ✅ Full reuse | Priority queue, asyncio.Lock — works in swarm worker context |
| `oracle/config.py` | ✅ Full reuse | Hierarchical YAML config — supports dev/staging/production |
| `oracle/config_cli.py` | ✅ Full reuse | CLI interface for config management |
| `oracle/ingestion/chunking.py` | ✅ Full reuse | Semantic/header/paragraph/sentence chunkers — stateless, worker-ready |
| `oracle/ingestion/file_discovery_v2.py` | ✅ Full reuse | File walking, dedup — can be called from workers |
| `oracle/ingestion/parser_v2.py` | ✅ Full reuse | Docling + LiteParse, async parser pool — stateless, worker-ready |
| `oracle/ingestion/entity_extraction.py` | ✅ Full reuse | GLiNER2 wrapper — stateless, worker-ready |
| `oracle/ingestion/embedding.py` | ✅ Full reuse | infinity-emb client, GPU mutex integration — worker-ready |
| `oracle/ingestion/vector_store.py` | ✅ Full reuse | Qdrant writer — already targets Qdrant, not SQLite |
| `oracle/ingestion/nats_bus.py` | ✅ Already swarm-aware | Exists but minimal — needs expansion for full JetStream |
| `oracle/ingestion/cache_manager.py` | ✅ Full reuse | File hash caching, stateful progress tracking |
| `oracle/ingestion/metrics.py` | ✅ Full reuse | Throughput/latency counters |
| `oracle/ingestion/performance_profiler.py` | ✅ Full reuse | Profiling utilities |
| `oracle/ingestion/sequence_packing.py` | ✅ Full reuse | Batch optimization |
| `oracle/ingestion/coordinator.py` | ⚠️ Partial reuse | Contains v1 orchestration (SQLite ledger) — core logic reusable, storage layer swapped to NATS+PostgreSQL |

## Critical Path

```
1. PostgreSQL setup (Docker, schema, LangGraph checkpointer)
   │
2. NATS JetStream setup (Docker, streams, consumers)
   │
3. LiteLLM Gateway setup (Docker, provider config, routing rules)
   │
4. Shared Neo4j + Qdrant setup or confirm existing containers
   │
5. Docker worker image (base image, Oracle ingestion modules, NATS client)
   │
6. NATS bus expansion (task/results/agent streams, full message schemas)
   │
7. Refactor coordinator → NATS publisher (replacing SQLite ledger writes)
   │
8. LangGraph checkpointer migration (AsyncSqliteSaver → PostgresSaver)
   │
9. Worker loop implementation (subscribe → execute → ACK → publish)
   │
10. Horizontal scaling validation (2+ workers, concurrent investigations)
```

Steps 1-4 are Phase 0 (infrastructure). Steps 5-8 are Phase 1 (swarm integration). Steps 9-10 are Phase 2 (scaling).

## Immediate Implementation Tasks

1. **[Phase 0]** Docker Compose with PostgreSQL (LangGraph checkpointer schema) + NATS JetStream + LiteLLM Gateway + Neo4j + Qdrant
2. **[Phase 0]** PostgreSQL schema: investigations, hypotheses, named_graphs tables + LangGraph checkpoints
3. **[Phase 0]** LangGraph `PostgresSaver` integration (replace `AsyncSqliteSaver`)
4. **[Phase 0]** LiteLLM configuration with current provider stack (Groq, Gemini, OpenRouter, local Ollama)
5. **[Phase 1]** NATS JetStream streams expansion: `oracle.tasks.*`, `oracle.results.*`, `oracle.agents.*` with durable consumers
6. **[Phase 1]** Worker Docker image: Python 3.12, Oracle ingestion modules, NATS client, GPU mutex
7. **[Phase 1]** Refactor `coordinator.py` SQLite ledger → NATS publish for task distribution
8. **[Phase 1]** Worker loop: subscribe by capability → execute ingestion node → ACK → publish result
9. **[Phase 2]** Multi-worker concurrent ingestion test (2+ Docker containers)
10. **[Phase 2]** Concurrent investigation validation (LangGraph + PostgreSQL row-level locking)

## Residual Risks

| Risk | Status | Mitigation |
|------|--------|------------|
| PostgreSQL operational overhead (vs SQLite) | **Accepted** | Docker Compose handles deployment; LangGraph manages checkpointer swap |
| NATS JetStream complexity (vs direct calls) | **Accepted** | Well-documented patterns in ORACLE_SWARM_ARCHITECTURE.md; proven in production systems |
| Multi-worker GPU mutex coordination | **Open** | Current `gpu_mutex.py` is asyncio.Lock (single-process). Need distributed lock or per-worker GPU for horizontal scaling. |
| Worker onboarding friction (friends joining swarm) | **Deferred** | Docker worker image reduces setup to `docker-compose up`. Full investigation in D020. |
| LiteLLM single point of failure | **Mitigated** | Direct API fallbacks coded into agent; LiteLLM is proxy, not dependency. |

## Trade-offs

**Why swarm-first (not v1-first) is the right call now:**

1. The PostgreSQL ↔ SQLite checkpointer swap in LangGraph is documented and supported — there's no lock-in to SQLite.
2. NATS JetStream adds complexity but eliminates the SQLite single-writer bottleneck entirely.
3. Building swarm-first avoids the "we'll refactor later" trap — the infrastructure is the hard part, agent logic is easy to adapt.
4. Existing ingestion modules are **stateless** — chunking, parsing, embedding, entity extraction, vector store writes are all worker-ready with zero changes.
5. The only component that needs rearchitecture is the coordinator (SQLite ledger → NATS publish), and `nats_bus.py` already exists as a skeleton.

---

**Document Maintainer:** ORACLE Development Team  
**Review Cycle:** Monthly  
**Next Review:** 2026-06-13
