# Graph Report - oracle  (2026-05-26)

## Corpus Check
- 79 files · ~90,459 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 2178 nodes · 6505 edges · 49 communities detected
- Extraction: 47% EXTRACTED · 53% INFERRED · 0% AMBIGUOUS · INFERRED: 3439 edges (avg confidence: 0.56)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- [[_COMMUNITY_Ingestion Pipeline Core|Ingestion Pipeline Core]]
- [[_COMMUNITY_Discovery and Config|Discovery and Config]]
- [[_COMMUNITY_Dispatch and NATS Flow|Dispatch and NATS Flow]]
- [[_COMMUNITY_TUI Data Store|TUI Data Store]]
- [[_COMMUNITY_Investigation Reporting|Investigation Reporting]]
- [[_COMMUNITY_LLM Routing and Export|LLM Routing and Export]]
- [[_COMMUNITY_Schema and Registry|Schema and Registry]]
- [[_COMMUNITY_Specialists and Graph Quality|Specialists and Graph Quality]]
- [[_COMMUNITY_Worker Pool Management|Worker Pool Management]]
- [[_COMMUNITY_Ingestion Metrics|Ingestion Metrics]]
- [[_COMMUNITY_Telemetry and Timing|Telemetry and Timing]]
- [[_COMMUNITY_Graph Data Science|Graph Data Science]]
- [[_COMMUNITY_Ingestion Ledger|Ingestion Ledger]]
- [[_COMMUNITY_NATS Bus Transport|NATS Bus Transport]]
- [[_COMMUNITY_Cache Management|Cache Management]]
- [[_COMMUNITY_Performance Profiling|Performance Profiling]]
- [[_COMMUNITY_Entity Resolution|Entity Resolution]]
- [[_COMMUNITY_Migrations and Smoke Tests|Migrations and Smoke Tests]]
- [[_COMMUNITY_GPU Mutex Control|GPU Mutex Control]]
- [[_COMMUNITY_Sequence Packing|Sequence Packing]]
- [[_COMMUNITY_Semantic Chunking|Semantic Chunking]]
- [[_COMMUNITY_Chunking Worker Pool|Chunking Worker Pool]]
- [[_COMMUNITY_Vector Store Writes|Vector Store Writes]]
- [[_COMMUNITY_Initial Migration|Initial Migration]]
- [[_COMMUNITY_Oracle Package Root|Oracle Package Root]]
- [[_COMMUNITY_GPU Mutex Helper|GPU Mutex Helper]]
- [[_COMMUNITY_Checkpointer Rationale A|Checkpointer Rationale A]]
- [[_COMMUNITY_Checkpointer Rationale B|Checkpointer Rationale B]]
- [[_COMMUNITY_Cache Manager Edge A|Cache Manager Edge A]]
- [[_COMMUNITY_Cache Manager Edge B|Cache Manager Edge B]]
- [[_COMMUNITY_Cache Manager Edge C|Cache Manager Edge C]]
- [[_COMMUNITY_Metrics Rationale A|Metrics Rationale A]]
- [[_COMMUNITY_Profiler Edge A|Profiler Edge A]]
- [[_COMMUNITY_Profiler Edge B|Profiler Edge B]]
- [[_COMMUNITY_Parser Rationale A|Parser Rationale A]]
- [[_COMMUNITY_Parser Rationale B|Parser Rationale B]]
- [[_COMMUNITY_Parser Rationale C|Parser Rationale C]]
- [[_COMMUNITY_Ledger Rationale A|Ledger Rationale A]]
- [[_COMMUNITY_Ledger Rationale B|Ledger Rationale B]]
- [[_COMMUNITY_Entity Resolution Edge A|Entity Resolution Edge A]]
- [[_COMMUNITY_Entity Resolution Edge B|Entity Resolution Edge B]]
- [[_COMMUNITY_Entity Resolution Edge C|Entity Resolution Edge C]]
- [[_COMMUNITY_Exporter Rationale|Exporter Rationale]]
- [[_COMMUNITY_Dispatcher Rationale A|Dispatcher Rationale A]]
- [[_COMMUNITY_Dispatcher Rationale B|Dispatcher Rationale B]]
- [[_COMMUNITY_Visualization Root|Visualization Root]]
- [[_COMMUNITY_Metrics Rationale B|Metrics Rationale B]]
- [[_COMMUNITY_Metrics Rationale C|Metrics Rationale C]]
- [[_COMMUNITY_Metrics Rationale D|Metrics Rationale D]]

## God Nodes (most connected - your core abstractions)
1. `ORACLE Telemetry — Structured logging, metrics, and tracing.  This package provi` - 174 edges
2. `TaskCommandMessage` - 83 edges
3. `DocumentParser` - 80 edges
4. `EmbeddingWorker` - 77 edges
5. `OracleNATSBus` - 76 edges
6. `IngestionLedger` - 73 edges
7. `FileDiscoveryWorker` - 71 edges
8. `TaskAction` - 71 edges
9. `EntityExtractionWorker` - 70 edges
10. `InvestigationState` - 63 edges

## Surprising Connections (you probably didn't know these)
- `ORACLE Telemetry -- Example usage of all telemetry APIs.  Run with:     cd oracl` --uses--> `MetricsRegistry`  [INFERRED]
  oracle/telemetry/example.py → oracle/telemetry/metrics.py
- `Show current configuration.` --uses--> `OracleConfig`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Validate configuration.` --uses--> `OracleConfig`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Edit configuration file.` --uses--> `OracleConfig`  [INFERRED]
  oracle/config_cli.py → oracle/config.py
- `Initialize configuration.` --uses--> `OracleConfig`  [INFERRED]
  oracle/config_cli.py → oracle/config.py

## Communities

### Community 0 - "Ingestion Pipeline Core"
Cohesion: 0.03
Nodes (198): BaseHTTPRequestHandler, ChunkingCancelledError, ChunkingError, ChunkingLimitExceededError, ChunkingProgress, ChunkingStats, ChunkingStrategy, ChunkingTimeoutError (+190 more)

### Community 1 - "Discovery and Config"
Cohesion: 0.02
Nodes (164): BenchmarkEntry, BenchmarkRegistry, cli(), _compute_config_hash(), _extract_from_report(), _flatten_dict(), from_dict(), _get_corpus_info() (+156 more)

### Community 2 - "Dispatch and NATS Flow"
Cohesion: 0.04
Nodes (134): PostgreSQL checkpoint backend for LangGraph.  Provides AsyncPostgresSaver initia, CheckpointerPool, dsn_from_env(), from_dsn(), PostgreSQL checkpoint backend for LangGraph.  Provides AsyncPostgresSaver initia, Run AsyncPostgresSaver's table-creation SQL if not already present.          Mus, Close all connections in the pool., Build a DSN from typical environment variables.      Reads: ``POSTGRES_USER``, ` (+126 more)

### Community 3 - "TUI Data Store"
Cohesion: 0.03
Nodes (64): App, Clear all cache entries., Container, EventEntry, EvidenceView, GraphSummary, HypothesisView, InvestigationSnapshot (+56 more)

### Community 4 - "Investigation Reporting"
Cohesion: 0.03
Nodes (95): _add_confidence_bar(), _add_metadata(), _citations_appendix(), _confidence_badge(), _doc_head(), DOCXExporter, _esc(), _evidence_appendix() (+87 more)

### Community 5 - "LLM Routing and Export"
Cohesion: 0.03
Nodes (70): Initialize embedding worker.                  Args:             model_name: Name, Check if TEI server is available., Check if Qdrant server is available., _count_edge_types(), _count_node_types(), ExportFilter, ExportResult, GraphExporter (+62 more)

### Community 6 - "Schema and Registry"
Cohesion: 0.07
Nodes (105): _apply_contradiction_updates(), build_tool_node(), claim_trace_node(), contradiction_check_node(), entity_lookup_node(), graph_search_node(), model_call_node(), LangGraph-compatible adapter nodes for ORACLE tools.  Every tool gets an async n (+97 more)

### Community 7 - "Specialists and Graph Quality"
Cohesion: 0.09
Nodes (67): element_id_safe(), GraphQualityChecker, Graph quality metrics and validation., Find potential duplicate entities by name., Check for broken relationships (relationships to deleted nodes)., Evaluate graph integrity, connectivity, and data quality., Measure graph connectivity metrics., Check how many entities have full metadata. (+59 more)

### Community 8 - "Worker Pool Management"
Cohesion: 0.05
Nodes (54): cmd_dead(), cmd_drain(), cmd_health(), cmd_recover(), cmd_start(), cmd_status(), cmd_stop(), ORACLE Pool Manager CLI — control worker pool via command line.  Usage:     pyth (+46 more)

### Community 9 - "Ingestion Metrics"
Cohesion: 0.04
Nodes (62): Async context manager exit., active_tasks_dec(), active_tasks_inc(), _build_context_processor(), _build_trace_id(), _build_worker_id(), get_default_registry(), get_global_context() (+54 more)

### Community 10 - "Telemetry and Timing"
Cohesion: 0.04
Nodes (58): cmd_list(), ConcurrentEmbeddingPool, ORACLE Concurrent Embedding Worker (Production Grade)  This module implements hi, High-performance async embedding pool with concurrent batch processing., Embed and store chunks with concurrency.          Args:             chunks: list, _default_trace_id(), _default_worker_id(), extract_context_from_headers() (+50 more)

### Community 11 - "Graph Data Science"
Cohesion: 0.04
Nodes (57): Resolve entities and return graph-ready dicts with canonical IDs.      This is t, resolve_entities_for_graph(), compute_betweenness_centrality(), compute_degree_centrality(), compute_louvain(), compute_pagerank(), GDSAnalysisResult, GraphCatalog (+49 more)

### Community 12 - "Ingestion Ledger"
Cohesion: 0.05
Nodes (28): Async context manager entry., Async context manager exit., _AsyncConn, FailedEntry, Distributed Ingestion Ledger for ORACLE -- PostgreSQL-backed.  Tracks every file, A file that failed processing and optionally needs retry., Convenience wrapper around psycopg 3 async connection + cursor.      psycopg 3 d, Open the pool and create all tables if missing. (+20 more)

### Community 13 - "NATS Bus Transport"
Cohesion: 0.05
Nodes (30): AgentMessage, EmbeddingPoint, from_json(), NatsConfig, OracleNATSBus, parse_agent(), parse_result(), parse_task() (+22 more)

### Community 14 - "Cache Management"
Cohesion: 0.05
Nodes (31): CacheEntry, CacheManager, _generate_key(), get_cache_manager(), init_cache_manager(), LRUCache, ORACLE Cache Manager (Production Grade)  This module provides comprehensive cach, Put a value in the cache.                  Args:             key: Cache key (+23 more)

### Community 15 - "Performance Profiling"
Cohesion: 0.05
Nodes (25): get_profiler(), PerformanceProfiler, PipelineTimer, profile_stage(), ORACLE Performance Profiler (Production Grade)  This module provides comprehensi, Record a stage execution manually.                  Args:             stage_name, Get metrics for a specific stage.                  Args:             stage_name:, Get metrics for all stages.                  Returns:             Dictionary of (+17 more)

### Community 16 - "Entity Resolution"
Cohesion: 0.05
Nodes (28): AliasRecord, _canonical_id_for_entity(), CanonicalEntity, _detect_type_conflict(), EntityResolutionResult, _fuzzy_ratio(), _is_initial_variant(), _normalize_text() (+20 more)

### Community 17 - "Migrations and Smoke Tests"
Cohesion: 0.08
Nodes (24): _load_module(), Migration, MigrationResult, MigrationRunner, Neo4j schema migration runner., Return list of (migration_id, is_applied) sorted by id., Scan migrations dir for Python modules that define MIGRATION_ID., Create internal unique constraint on _MigrationHistory. (+16 more)

### Community 18 - "GPU Mutex Control"
Cohesion: 0.11
Nodes (18): context(), get_gpu_mutex(), GPUMutex, GPUPriority, GPURequest, ORACLE GPU Mutex System  Provides GPU access control with priority queue to prev, Acquire GPU access with priority.                  Args:             priority: P, Release GPU access.                  Args:             request_id: Request ID fr (+10 more)

### Community 19 - "Sequence Packing"
Cohesion: 0.08
Nodes (17): calculate_optimal_batch_size(), DynamicBatchSizer, estimate_sequence_length(), Sequence Packing Optimization for Entity Extraction  This module implements sequ, Unpack results from packed batches back to individual chunks.                  A, Calculate packing efficiency statistics.                  Args:             chun, Packs multiple short chunks into a single batch to maximize GPU utilization., Dynamically adjusts batch size based on sequence lengths and GPU memory. (+9 more)

### Community 20 - "Semantic Chunking"
Cohesion: 0.13
Nodes (13): ChunkMetadata, Estimate token count for text.                  Args:             text: Text to, Count words in text.                  Args:             text: Text to count word, Split text into sentences.                  Args:             text: Text to spli, Split text into paragraphs.                  Args:             text: Text to spl, Extract headers from text.                  Args:             text: Text to extr, Chunk text using fixed-size strategy.                  Args:             text: T, Chunk text using sentence-based strategy.                  Args:             tex (+5 more)

### Community 21 - "Chunking Worker Pool"
Cohesion: 0.13
Nodes (10): AsyncChunkingPool, Async context manager entry., Async context manager exit., High-performance async chunking pool for concurrent document chunking., Initialize chunking pool.                  Args:             max_workers: Maximu, Cancel the ongoing chunking operation., Get chunking statistics., Chunk a document with pool limiting.                  Args:             text: Te (+2 more)

### Community 22 - "Vector Store Writes"
Cohesion: 0.14
Nodes (9): AsyncVectorStorePool, High-performance async vector store pool for concurrent point storage., Initialize vector store pool.                  Args:             max_workers: Ma, Cancel the ongoing vector store operation., Get vector store statistics., Store a single vector point with pool limiting.                  Args:, Store multiple vector points in batches with progress tracking., Update progress information.                  Args:             force: Force upd (+1 more)

### Community 23 - "Initial Migration"
Cohesion: 0.5
Nodes (1): Initial ORACLE knowledge graph schema: constraints and indexes for all node and

### Community 24 - "Oracle Package Root"
Cohesion: 1.0
Nodes (0): 

### Community 25 - "GPU Mutex Helper"
Cohesion: 1.0
Nodes (1): Context manager for GPU access.                  Args:             priority: Pri

### Community 26 - "Checkpointer Rationale A"
Cohesion: 1.0
Nodes (1): Factory that opens the underlying pool immediately.

### Community 27 - "Checkpointer Rationale B"
Cohesion: 1.0
Nodes (1): Yield an AsyncPostgresSaver bound to a checked-out connection.

### Community 28 - "Cache Manager Edge A"
Cohesion: 1.0
Nodes (1): Age of the cache entry in seconds.

### Community 29 - "Cache Manager Edge B"
Cohesion: 1.0
Nodes (1): Time since last access in seconds.

### Community 30 - "Cache Manager Edge C"
Cohesion: 1.0
Nodes (1): Generate a cache key from file path and additional arguments.                  A

### Community 31 - "Metrics Rationale A"
Cohesion: 1.0
Nodes (1): Context manager that tracks operation duration, emits a structured         JSON

### Community 32 - "Profiler Edge A"
Cohesion: 1.0
Nodes (1): Average time per call.

### Community 33 - "Profiler Edge B"
Cohesion: 1.0
Nodes (1): Context manager for profiling a stage.                  Args:             stage_

### Community 34 - "Parser Rationale A"
Cohesion: 1.0
Nodes (1): Alias for content for backward compatibility.

### Community 35 - "Parser Rationale B"
Cohesion: 1.0
Nodes (1): Character count of the document content.

### Community 36 - "Parser Rationale C"
Cohesion: 1.0
Nodes (1): Detect document type from file extension (cached).                  Args:

### Community 37 - "Ledger Rationale A"
Cohesion: 1.0
Nodes (1): SHA-256 of file content for idempotency checks.

### Community 38 - "Ledger Rationale B"
Cohesion: 1.0
Nodes (1): SHA-256 of a file on disk.

### Community 39 - "Entity Resolution Edge A"
Cohesion: 1.0
Nodes (1): All text variations that map to this canonical entity.

### Community 40 - "Entity Resolution Edge B"
Cohesion: 1.0
Nodes (1): Unique chunk ids where this entity was observed.

### Community 41 - "Entity Resolution Edge C"
Cohesion: 1.0
Nodes (1): Unique document ids where this entity was observed.

### Community 42 - "Exporter Rationale"
Cohesion: 1.0
Nodes (1): Resolve a node id from prefixed record fields.

### Community 43 - "Dispatcher Rationale A"
Cohesion: 1.0
Nodes (1): Reconstruct PendingTask objects from the checkpointed state.          LangGraph

### Community 44 - "Dispatcher Rationale B"
Cohesion: 1.0
Nodes (1): Serialize PendingTask objects into state-compatible dicts.

### Community 45 - "Visualization Root"
Cohesion: 1.0
Nodes (0): 

### Community 46 - "Metrics Rationale B"
Cohesion: 1.0
Nodes (1): Record a finished task (counter + histogram).

### Community 47 - "Metrics Rationale C"
Cohesion: 1.0
Nodes (1): Record a task failure.

### Community 48 - "Metrics Rationale D"
Cohesion: 1.0
Nodes (1): Set current queue depth for a capability.

## Knowledge Gaps
- **640 isolated node(s):** `DirectoryConfig`, `PostgreSQLConfig`, `NATSConfig`, `LiteLLMConfig`, `Neo4jConfig` (+635 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **Thin community `Oracle Package Root`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `GPU Mutex Helper`** (1 nodes): `Context manager for GPU access.                  Args:             priority: Pri`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Checkpointer Rationale A`** (1 nodes): `Factory that opens the underlying pool immediately.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Checkpointer Rationale B`** (1 nodes): `Yield an AsyncPostgresSaver bound to a checked-out connection.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Cache Manager Edge A`** (1 nodes): `Age of the cache entry in seconds.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Cache Manager Edge B`** (1 nodes): `Time since last access in seconds.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Cache Manager Edge C`** (1 nodes): `Generate a cache key from file path and additional arguments.                  A`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Metrics Rationale A`** (1 nodes): `Context manager that tracks operation duration, emits a structured         JSON`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Profiler Edge A`** (1 nodes): `Average time per call.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Profiler Edge B`** (1 nodes): `Context manager for profiling a stage.                  Args:             stage_`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Parser Rationale A`** (1 nodes): `Alias for content for backward compatibility.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Parser Rationale B`** (1 nodes): `Character count of the document content.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Parser Rationale C`** (1 nodes): `Detect document type from file extension (cached).                  Args:`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Ledger Rationale A`** (1 nodes): `SHA-256 of file content for idempotency checks.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Ledger Rationale B`** (1 nodes): `SHA-256 of a file on disk.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Entity Resolution Edge A`** (1 nodes): `All text variations that map to this canonical entity.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Entity Resolution Edge B`** (1 nodes): `Unique chunk ids where this entity was observed.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Entity Resolution Edge C`** (1 nodes): `Unique document ids where this entity was observed.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Exporter Rationale`** (1 nodes): `Resolve a node id from prefixed record fields.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Dispatcher Rationale A`** (1 nodes): `Reconstruct PendingTask objects from the checkpointed state.          LangGraph`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Dispatcher Rationale B`** (1 nodes): `Serialize PendingTask objects into state-compatible dicts.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Visualization Root`** (1 nodes): `__init__.py`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Metrics Rationale B`** (1 nodes): `Record a finished task (counter + histogram).`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Metrics Rationale C`** (1 nodes): `Record a task failure.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.
- **Thin community `Metrics Rationale D`** (1 nodes): `Set current queue depth for a capability.`
  Too small to be a meaningful cluster - may be noise or needs more connections extracted.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `ORACLE Telemetry — Structured logging, metrics, and tracing.  This package provi` connect `Ingestion Pipeline Core` to `Discovery and Config`, `Dispatch and NATS Flow`, `TUI Data Store`, `Investigation Reporting`, `LLM Routing and Export`, `Schema and Registry`, `Specialists and Graph Quality`, `Worker Pool Management`, `Ingestion Metrics`, `Telemetry and Timing`, `Graph Data Science`, `Ingestion Ledger`, `NATS Bus Transport`, `Cache Management`, `Performance Profiling`, `Migrations and Smoke Tests`, `Semantic Chunking`, `Chunking Worker Pool`, `Vector Store Writes`?**
  _High betweenness centrality (0.352) - this node is a cross-community bridge._
- **Why does `OracleTUI` connect `TUI Data Store` to `Ingestion Pipeline Core`?**
  _High betweenness centrality (0.055) - this node is a cross-community bridge._
- **Why does `InvestigationState` connect `Investigation Reporting` to `Dispatch and NATS Flow`, `LLM Routing and Export`?**
  _High betweenness centrality (0.054) - this node is a cross-community bridge._
- **Are the 165 inferred relationships involving `ORACLE Telemetry — Structured logging, metrics, and tracing.  This package provi` (e.g. with `SemanticChunker` and `TextChunk`) actually correct?**
  _`ORACLE Telemetry — Structured logging, metrics, and tracing.  This package provi` has 165 INFERRED edges - model-reasoned connections that need verification._
- **Are the 110 inferred relationships involving `str` (e.g. with `.save()` and `.validate()`) actually correct?**
  _`str` has 110 INFERRED edges - model-reasoned connections that need verification._
- **Are the 77 inferred relationships involving `TaskCommandMessage` (e.g. with `ORACLE Telemetry — Structured logging, metrics, and tracing.  This package provi` and `PipelineContext`) actually correct?**
  _`TaskCommandMessage` has 77 INFERRED edges - model-reasoned connections that need verification._
- **Are the 59 inferred relationships involving `DocumentParser` (e.g. with `IngestionTask` and `IngestionResult`) actually correct?**
  _`DocumentParser` has 59 INFERRED edges - model-reasoned connections that need verification._