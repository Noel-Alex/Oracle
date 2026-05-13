# Duplicate Module Audit — ORACLE Ingestion Pipeline

**Task:** t_2aa51506  
**Date:** 2026-05-13  
**Status:** Audit of duplicate ingestion modules before distributed refactor

## Executive Summary

All duplicate modules were **already deleted** in commit `392e3d1` ("refactor: clean codebase - remove all duplicate/dead files"). The task body listed 8 file pairs/groups to compare, but 7 of those files no longer exist on disk. This audit documents what was deleted, what remains, and the implications for the distributed refactor.

One **broken import** was found in a test file that still references a deleted module.

## 1. Duplicate Groups — Keep/Remove/Merge Table

| Group | Files (as listed) | Status | Canonical | Removed | Decision |
|-------|-------------------|--------|-----------|---------|----------|
| Coordinator | `coordinator.py` vs `coordinator_optimized.py` | DONE | ✅ `coordinator.py` (24KB, 671 line) | ❌ `coordinator_optimized.py` | Kept `coordinator.py`. Optimized version was superseded and deleted. |
| Parser | `parser.py` vs `parser_v2_backup.py` vs `parser_v2_optimized.py` vs `parser_v2.py` | DONE | ✅ `parser_v2.py` (37KB, 1035 lines, Docling-based) | ❌ `parser.py` ❌ `parser_v2_backup.py` ❌ `parser_v2_optimized.py` | Kept `parser_v2.py`. All v1 and backup variants deleted. |
| Entity Extraction | `entity_extraction.py` vs `entity_extraction_optimized.py` vs `spacy_old` | DONE | ✅ `entity_extraction.py` (28KB, 781 lines, GLiNER2) | ❌ `entity_extraction_optimized.py` ❌ `entity_extraction_spacy_old.py` | Kept `entity_extraction.py`. GLiNER2 confirmed (per user preference). |
| File Discovery | `file_discovery.py` vs `file_discovery_v2.py` | DONE | ✅ `file_discovery_v2.py` (24KB) | ❌ `file_discovery.py` | Kept `file_discovery_v2.py`. v1 deleted. |
| Chunking | `chunking.py` vs `chunking_enhanced.py` | DONE | ✅ `chunking.py` (35KB) | ❌ `chunking_enhanced.py` | Kept `chunking.py`. Enhanced variant deleted. |

## 2. Current Live Module Inventory

12 files remain in `oracle/ingestion/`:

| Module | Size | Lines | Role |
|--------|------|-------|------|
| `__init__.py` | 0B | 0 | Empty package marker |
| `coordinator.py` | 24KB | 671 | Main pipeline orchestrator (all 6 stages) |
| `file_discovery_v2.py` | 24KB | — | File discovery worker |
| `parser_v2.py` | 37KB | 1035 | Docling-based document parser |
| `chunking.py` | 35KB | — | Semantic chunking |
| `embedding.py` | 36KB | — | TEI embedding worker |
| `entity_extraction.py` | 28KB | 781 | GLiNER2 entity extraction |
| `vector_store.py` | 22KB | — | Qdrant vector storage |
| `nats_bus.py` | 25KB | — | NATS JetStream swarm bus |
| `cache_manager.py` | 17KB | — | Embedding/result caching |
| `metrics.py` | 23KB | — | Prometheus metrics + collector |
| `performance_profiler.py` | 14KB | — | Performance profiling |
| `sequence_packing.py` | 12KB | — | GPU batch packing for entity extraction |

## 3. Imports That Will Break (for distributed refactor)

### Currently Broken (dead import)

| File | Line | Import | Problem |
|------|------|--------|---------|
| `tests/test_comprehensive_throughput.py` | 19 | `from oracle.ingestion.coordinator_optimized import ...` | **BROKEN** — `coordinator_optimized.py` was deleted. Should import from `coordinator.py` instead. |

### Will Break When Moving to Distributed Workers

These imports are currently cross-module within the monolithic `oracle/ingestion/` package. When modules are split into separate worker containers, each worker imports others from the same package. This will break unless we structure a shared library:

| Importing File | Imports From | Risk Level | Notes |
|----------------|--------------|------------|-------|
| `coordinator.py` | `file_discovery_v2` | HIGH | Coordinator uses `FileDiscoveryWorker` as a local object. Will need NATS-based dispatch. |
| `coordinator.py` | `parser_v2` | HIGH | Uses `DocumentParser` locally. Will need NATS dispatch. |
| `coordinator.py` | `chunking` | HIGH | Uses `SemanticChunker` locally. Will need NATS dispatch. |
| `coordinator.py` | `embedding` | HIGH | Uses `EmbeddingWorker` + `AsyncEmbeddingPool`. Will need NATS dispatch. |
| `coordinator.py` | `entity_extraction` | HIGH | Uses `EntityExtractionWorker`. Will need NATS dispatch. |
| `coordinator.py` | `vector_store` | HIGH | Uses `VectorStoreWorker`. Will need NATS dispatch. |
| `coordinator.py` | `metrics` | LOW | Prometheus metrics — should be shared library. |
| `file_discovery_v2.py` | `parser_v2` (DocumentType enum) | MEDIUM | Cross-module enum dependency. DocumentType needs to be shared. |
| `worker.py` | `embedding` | MEDIUM | Lazy import of `EmbeddingWorker`. |
| `worker.py` | `entity_extraction` | MEDIUM | Lazy import of `EntityExtractionWorker`. |
| `worker.py` | `parser_v2` | MEDIUM | Lazy import of `DocumentParser`. |

## 4. Shared Library Code vs Worker Runtime Code Classification

### Candidate Shared Library (imported by multiple workers)

| Module | Why Shared |
|--------|-----------|
| `metrics.py` | Used by coordinator and all workers need to report metrics |
| `nats_bus.py` | Communication backbone — every worker needs it |
| `cache_manager.py` | Embedding cache shared across workers |
| `performance_profiler.py` | Profiling shared across all workers |
| `sequence_packing.py` | Pure utility, no I/O, shared by entity extraction |

Data classes that need to be in the shared library:
- `ParsedDocument` (from `parser_v2.py`) — passed between parser → chunker
- `TextChunk` (from `chunking.py`) — passed between chunker → embedder/entity_extract
- `Entity` (from `entity_extraction.py`) — passed through pipeline
- `VectorPoint` (from `vector_store.py`) — final output format
- `DocumentType` enum (from `parser_v2.py`) — used by file_discovery and parser
- `NatsConfig`, `TaskMessage`, `ResultMessage` (from `nats_bus.py`) — bus protocol types

### Candidate Worker Runtime Code (runs in its own container)

| Module | Worker Type | Dependencies on Shared |
|--------|------------|----------------------|
| `file_discovery_v2.py` | Discovery Worker | `parser_v2.DocumentType` |
| `parser_v2.py` | Parsing Worker | `cache_manager`, `metrics` |
| `chunking.py` | Chunking Worker | `metrics` |
| `embedding.py` | Embedding Worker | `nats_bus`, `cache_manager`, `metrics`, `vector_store.VectorPoint` |
| `entity_extraction.py` | Entity Worker | `nats_bus`, `sequence_packing`, `cache_manager`, `metrics`, `Entity` |
| `vector_store.py` | Storage Worker | `nats_bus`, `metrics` |

### Coordinator Role After Distribute

| Aspect | Current | After Distribute |
|--------|---------|-----------------|
| IngestionCoordinator | Local worker orchestration | NATS task publisher + progress aggregator |
| IngestionConfig | Single config dataclass | Config split: shared config (NATS, Redis) + per-worker config |
| IngestionProgress/Stats | Local tracking | Aggregated from worker progress messages |
| Worker instantiation | `__init__` creates all workers | Removed — workers are separate Docker processes |

## 5. Proposed Follow-ups

| Priority | Task | Assignee Profile | Depends On |
|----------|------|-----------------|------------|
| P0 | Fix broken import in `tests/test_comprehensive_throughput.py` | oracle-refactorer | None |
| P0 | Extract shared types/dataclasses into `oracle/shared/` for NATS serialization | oracle-refactorer | None |
| P1 | Extract `nats_bus.py` dependencies for use in worker containers | oracle-refactorer | P0 |
| P1 | Refactor coordinator to NATS-based task dispatch | oracle-refactorer | P0, P1 |
| P1 | Split each worker module into standalone Docker entrypoints | oracle-refactorer | P0, P1 |
| P2 | Add integration tests for NATS-based pipeline | oracle-refactorer | P1, P1 |

## 6. Risk Assessment

| Risk | Severity | Mitigation |
|------|----------|-----------|
| `ParsedDocument`, `TextChunk`, etc. not serializable for NATS | HIGH | Define Pydantic models or msgspec schemas in shared library |
| GLiNER2 model loading requires GPU (RTX 4080) | HIGH | Entity extraction worker needs CUDA container |
| TEI embedding is HTTP-based, not local | MEDIUM | Embedding worker connects to TEI server URL |
| Qdrant shared state between vector_store workers | MEDIUM | Use distributed Qdrant cluster, not local |
| NATS JetStream message size limits (5MB default) | LOW | Chunking already produces small chunks |
