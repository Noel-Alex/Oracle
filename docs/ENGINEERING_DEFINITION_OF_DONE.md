# ORACLE — Engineering Definition of Done

**Status:** MANDATORY  
**Applies to:** All ORACLE Kanban tasks  
**Enforced by:** Every worker completion handoff  
**Date:** 2026-05-13  

---

This document defines the mandatory completion criteria for every engineering task in the ORACLE project. No task is considered "done" until every applicable item below is satisfied. Workers must verify these gates before calling `kanban_complete` or submitting a handoff comment.

---

## 1. Pre-Implementation: Read Relevant Docs

Before writing any implementation code, the worker MUST:

- [ ] Read all existing docs in `docs/` relevant to the task area (architecture, decisions, strategy docs).
- [ ] Check `TODO.md` for existing context, dependencies, or prior work on this item.
- [ ] Check existing code to avoid duplicate functionality or re-implementing what already exists.
- [ ] If a decision document (D0xx) exists for the area, read it and follow its constraints.

**Rationale:** ORACLE has extensive documentation. Writing code without reading the relevant docs leads to rework, duplicated modules, and architectural drift.

---

## 2. Async I/O: No Blocking Calls

All I/O-bound operations MUST use async patterns:

- [ ] **Network I/O:** HTTP requests use `aiohttp` or `httpx.AsyncClient` — never `requests`.
- [ ] **Disk I/O:** File reads/writes use `aiofiles` or `asyncio.to_thread` — no blocking `open()` in hot paths.
- [ ] **Database I/O:** Neo4j uses the official `neo4j.AsyncGraphDatabase` driver. Qdrant uses `AsyncQdrantClient`. PostgreSQL uses `asyncpg` or `aiosqlite`.
- [ ] **Queue I/O:** NATS operations use `nats-py` async client (`await nc.publish()`, `await nc.subscribe()`).
- [ ] **Model/LiteLLM calls:** LiteLLM calls use `litellm.acompletion()`, not `litellm.completion()`.
- [ ] **No `time.sleep()` in any code path** — use `asyncio.sleep()`.

**Rationale:** ORACLE is throughput-first. A single blocking call in an ingestion pipeline processing 300GB destroys GPU and CPU utilization.

---

## 3. Batching: Aggregate Wherever Possible

Operations that process multiple items MUST batch them:

- [ ] **Embeddings:** `aembed_documents()` / `embed_batch()` — never loop single embeddings.
- [ ] **Entity extraction:** Batch texts together for GLiNER2 — pass lists, not single strings.
- [ ] **Vector writes (Qdrant):** Use `upsert()` with point lists, not per-point calls.
- [ ] **Graph writes (Neo4j):** Use `UNWIND` with parameterized arrays, not per-entity transactions.
- [ ] **NATS messages:** Batch when possible; use JetStream publish with multiple messages.
- [ ] **DB writes:** Bulk INSERT/UPDATE with `executemany`-style patterns.

**Rationale:** Each network round-trip to Qdrant, Neo4j, or NATS costs 1-10ms. At 300GB scale with millions of chunks, per-item calls add up to hours of wasted latency.

---

## 4. Connection Pooling: Reuse, Don't Recreate

All persistent service connections MUST be pooled and reused:

- [ ] **Neo4j:** Use `AsyncGraphDatabase.driver()` with connection pool config (`max_connection_lifetime`, `max_connection_pool_size`). Initialize once per service lifetime.
- [ ] **Qdrant:** Use `AsyncQdrantClient` — the client internally pools HTTP connections. Create once, reuse.
- [ ] **NATS:** Use `nats.connect()` with `max_reconnect_attempts` and `reconnect_time_wait`. The client auto-reconnects.
- [ ] **PostgreSQL:** Use `asyncpg` connection pool (`asyncpg.create_pool()`) — not per-query connections.
- [ ] **LiteLLM/Model clients:** Initialize the LiteLLM Gateway proxy once; do not create per-request sessions. Use persistent `httpx.AsyncClient` with `limits=httpx.Limits(max_connections=N)`.
- [ ] **No connection creation inside hot loops** — initialize at service startup, close at shutdown.

**Rationale:** Creating a new connection per operation at corpus scale OOMs services and exhausts Neo4j's connection table.

---

## 5. Official SDKs Only for Production Paths

- [ ] Production code uses official SDKs: `neo4j` (not raw HTTP to Neo4j bolt), `qdrant-client` (not raw REST), `nats-py` (not raw TCP), `asyncpg`/`aiosqlite` (not raw file manipulation for DB).
- [ ] Internal abstractions (e.g., `oracle.ingestion.vector_store`, `oracle.graph`) wrap SDKs — they are the only layer allowed to talk to external services.
- [ ] HTTP `requests`-based fallbacks are acceptable for prototyping but MUST be replaced with SDK calls before marking done.

**Rationale:** Official SDKs handle serialization, retries, connection pooling, and protocol correctness. Raw HTTP calls bypass these guarantees.

---

## 6. Unit Tests: Local Logic Coverage

- [ ] All pure/local logic (parsing, chunking, transformation, validation, utility functions) has unit tests.
- [ ] Tests use `pytest`, `pytest-asyncio` for async code.
- [ ] Target: 80%+ coverage for the module being changed.
- [ ] Tests run in under 30 seconds (no external services, no GPU).
- [ ] Tests are in `tests/` mirroring the `oracle/` package structure.
- [ ] No tests use `time.sleep()` — use `freezegun` or `pytest-asyncio` time control.

**Rationale:** Unit tests catch regressions before they reach integration. They must be fast to run on every commit.

---

## 7. Integration Tests: Service Boundary Coverage

- [ ] Code that interacts with external services (Neo4j, Qdrant, NATS, PostgreSQL) has integration tests.
- [ ] Integration tests use `testcontainers` for ephemeral Neo4j/Qdrant/PostgreSQL/PostgreSQL containers, or mock fixtures when containers are not feasible.
- [ ] Tests verify: connection establishment, query correctness, data round-trip, error handling on service failure.
- [ ] Integration tests are separated from unit tests (mark with `@pytest.mark.integration`).

**Rationale:** Unit mocks lie. Integration tests verify the actual protocol and SDK behavior.

---

## 8. E2E Tests: Pipeline-Affecting Changes

- [ ] Any change that affects the end-to-end ingestion pipeline, agent workflow, or query path requires an E2E test run.
- [ ] E2E tests use the full docker-compose stack (`docker-compose up -d`) or the existing test fixtures.
- [ ] Run `pytest tests/e2e/` or the equivalent pipeline validation script.
- [ ] Verify no regressions against the previous E2E baseline.

**Rationale:** Pipeline-affecting changes can silently corrupt data or break downstream components. E2E tests catch cross-component failures.

---

## 9. Profiling/Benchmarks: Hot Path Documentation

- [ ] Any new hot path (embedding, parsing, chunking, entity extraction, vector/graph writes) includes profiling or benchmark documentation.
- [ ] Document: operations per second, latency per item, memory footprint, batch size tuning.
- [ ] If a change claims a performance improvement, include before/after numbers.
- [ ] Use `pytest-benchmark` or manual `time.perf_counter()` measurements.

**Rationale:** 300GB-scale throughput requires measured performance, not estimates. Every optimization must be quantified.

---

## 10. Codebase Hygiene: Zero Dead Artifacts

Before marking done, verify:

- [ ] **No dead code:** Unused functions, classes, or imports removed.
- [ ] **No backup files:** `_backup.py`, `_old.py`, `_v2.py`, `_optimized.py` — consolidate or delete.
- [ ] **No commented-out blocks:** If it's not needed, delete it. If it might be needed, it's in git history.
- [ ] **No unresolved TODOs:** Every TODO in the changed files must have a tracking item in `TODO.md` or be resolved.
- [ ] **No duplicate modules:** Same functionality in two files — merge into one, delete the other.
- [ ] **All imports resolve:** `python -c "import oracle.package_name"` succeeds for changed packages.
- [ ] **Git clean:** `git status` shows only intentional changes.

**Rationale:** Dead code accumulates. At 300GB scale, every unnecessary import and dead function adds cognitive load and potential for bugs.

---

## 11. Git Commit Required

- [ ] All changes committed to the ORACLE repository before handoff.
- [ ] Commit message follows convention: `phase:brief-description` (e.g., `phase1: consolidate duplicate parser files`).
- [ ] Commit message explains what changed and why.
- [ ] **Commit hash MUST be included in the handoff.**

---

## 12. Handoff Metadata: Mandatory Fields

Every task completion handoff (via `kanban_complete` or `kanban_comment` for review-required) MUST include:

| Field | Description |
|-------|-------------|
| `changed_files` | List of all files added, modified, or deleted |
| `tests_run` | Number of tests executed |
| `tests_passed` | Number of tests that passed (must equal tests_run or explain failures) |
| `benchmarks` | Any performance measurements (before/after, ops/sec, latency) |
| `throughput_before_after` | Quantified throughput comparison if applicable |
| `commit_hash` | Git commit SHA of the completed work |
| `residual_risk` | Known limitations, unaddressed edge cases, or things to watch for |
| `decisions` | Key technical choices made during implementation |

---

## Enforcement Matrix by Task Type

| Task Type | Async I/O | Batching | Pooling | Unit Tests | Integration | E2E | Profiling | Hygiene |
|-----------|:---------:|:--------:|:-------:|:----------:|:-----------:|:---:|:---------:|:-------:|
| Ingestion pipeline change | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| New service integration | ✅ | ✅ | ✅ | ✅ | ✅ | — | — | ✅ |
| Agent logic change | ✅ | — | — | ✅ | — | ✅ | — | ✅ |
| Infrastructure/config change | — | — | ✅ | — | ✅ | ✅ | — | — |
| Pure utility/library code | — | — | — | ✅ | — | — | ✅ | ✅ |
| Documentation only | — | — | — | — | — | — | — | ✅ |
| Bug fix (hot path) | ✅ | — | ✅ | ✅ | ✅ | ✅ | ✅ | ✅ |
| Bug fix (non-hot path) | — | — | — | ✅ | — | — | — | ✅ |

✅ = Must satisfy  
— = Not applicable by default

---

## Worker Checklist (Quick Reference)

For workers completing a task, use this checklist before handoff:

```
PRE-IMPLEMENTATION:
  [ ] Read relevant docs in docs/
  [ ] Check TODO.md for context
  [ ] Check existing code for duplicates

IMPLEMENTATION:
  [ ] Async I/O for all external operations
  [ ] Batching for bulk operations
  [ ] Connection pooling for services
  [ ] Official SDKs (not raw HTTP)

TESTING:
  [ ] Unit tests written and passing
  [ ] Integration tests (if touching services)
  [ ] E2E tests (if pipeline-affecting)
  [ ] Profiling/benchmarks documented (hot paths)

CLEANUP:
  [ ] No dead code, backup files, commented blocks
  [ ] No unresolved TODOs without tracking
  [ ] No duplicate modules
  [ ] All imports resolve

HANDOFF:
  [ ] Git committed with clear message
  [ ] changed_files listed
  [ ] tests_run / tests_passed counted
  [ ] benchmarks documented (if hot path)
  [ ] throughput_before_after noted (if applicable)
  [ ] commit_hash included
  [ ] residual_risk identified
```
