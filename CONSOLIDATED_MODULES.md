# Ingestion Module Consolidation — Migration Notes

**Task:** t_ead981cb  
**Date:** 2026-05-13  
**Status:** Complete

## Summary

Consolidated duplicate ingestion modules into canonical names with clean imports and
removed all `_v2` suffixes. The `__init__.py` is now populated with a full public API
re-exporting all canonical modules.

## File Changes

### Renamed (canonical)
| Old Name | New Name | Reason |
|----------|----------|--------|
| `parser_v2.py` | `parser.py` | Canonical parser — v1 was deleted |
| `file_discovery_v2.py` | `file_discovery.py` | Canonical file discovery — v1 was deleted |

### Import Updates
| File | Change |
|------|--------|
| `coordinator.py` | `parser_v2` → `parser`, `file_discovery_v2` → `file_discovery` |
| `file_discovery.py` | `parser_v2` → `parser` (DocumentType import) |
| `worker.py` | `parser_v2` → `parser` (DocumentParser import) |
| `tests/test_comprehensive_throughput.py` | `coordinator_optimized` → `coordinator`, `IngestionCoordinatorOptimized` → `IngestionCoordinator`, removed invalid `enable_profiling`/`enable_caching` params |
| `oracle/ingestion/__init__.py` | Was empty (0 bytes), now exports public API for all 12 ingestion modules |

### No files removed
All duplicates were already removed in the prior task (commit 392e3d1). This task
consolidates naming and creates the public API surface.

## Verification

- All 12 ingestion modules import cleanly with `.venv` python
- No stale references to `parser_v2`, `file_discovery_v2`, or `coordinator_optimized`
- 122 tests collected by pytest (1 was skipped for needing Qdrant/TEI/NATS)
- `test_metrics_contract.py`: 19 passed, 2 skipped
- `test_config.py`: 20 passed
- `test_checkpoint.py`, `test_litellm.py`, `test_model_router.py`: imported clean
- E2E test (`test_complete_e2e.py`) times out without external services (expected)

## Module Map (Final)

| Module | Size | Role | Worker-Safety |
|--------|------|------|---------------|
| `parser.py` | 36KB | Docling-based document parser | Lazy-init, model preloading OK |
| `chunking.py` | 35KB | Semantic chunking | Pure computation + metrics, safe |
| `entity_extraction.py` | 28KB | GLiNER2 entity extraction | Model loading, needs GPU |
| `embedding.py` | 36KB | TEI embedding client | HTTP client, safe |
| `file_discovery.py` | 24KB | File discovery worker | Filesystem only, safe |
| `coordinator.py` | 24KB | Pipeline orchestrator | All stages, monolithic |
| `vector_store.py` | 22KB | Qdrant vector storage | DB client, safe |
| `nats_bus.py` | 25KB | NATS JetStream bus | Messaging, safe |
| `cache_manager.py` | 17KB | Embedding cache | In-memory, safe |
| `metrics.py` | 23KB | Prometheus + logging | Shared, safe |
| `performance_profiler.py` | 14KB | Stage profiling | Shared, safe |
| `sequence_packing.py` | 12KB | GPU batch packing | Pure util, safe |

## Residual Risks

1. **Monolithic coordinator**: Still instantiates all workers locally. Future distributed
   refactor will replace with NATS-based task dispatch.
2. **Enum coupling**: `DocumentType` is defined in `parser.py` but imported by
   `file_discovery.py`. A future `oracle/shared/types.py` could decouple this.
3. **Model preload side effects**: `DocumentParser()` triggers Docling model download
   on first use. Workers should use `preload_models=False` for cold-start speed.
4. **E2E test requires infrastructure**: Qdrant, TEI, NATS, Docling not installed on
   CI. Test should have a mock/skip mode.
