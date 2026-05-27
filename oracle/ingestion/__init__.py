"""
ORACLE Ingestion Pipeline — Canonical Modules

Public API for the ingestion pipeline. All internal worker classes and
implementation details are behind these imports.

Shared data types live in the modules where they are defined, and are
re-exported here for convenience.

Canonical file map:
  parser.py          — DocumentParser, ParsedDocument, DocumentType
  chunking.py        — SemanticChunker, TextChunk, ChunkingStrategy
  entity_extraction.py — EntityExtractionWorker, Entity
  embedding.py       — EmbeddingWorker, AsyncEmbeddingPool
  file_discovery.py  — FileDiscoveryWorker
  coordinator.py     — IngestionCoordinator, IngestionConfig, IngestionProgress, IngestionStats
  vector_store.py    — VectorStoreWorker, VectorPoint
  nats_bus.py        — OracleNATSBus, NatsConfig, TaskMessage, ResultMessage
  cache_manager.py   — CacheManager, LRUCache
  metrics.py         — ContractMetricsCollector, MetricRecord, setup_structured_logging
  performance_profiler.py — PerformanceProfiler
  sequence_packing.py — SequencePacker, DynamicBatchSizer
  ledger.py          — IngestionLedger, LedgerEntry, StageRecord, FailedEntry
"""

# --- Deferred module imports ---
# Parser is lazy-loaded to avoid structlog dependency for dispatcher/protocol tests.
# Access via `from oracle.ingestion import DocumentParser` still works.
__lazy_modules = {
    'parser': None,
}

_parser_names = {
    'DocumentParser', 'ParsedDocument', 'DocumentMetadata', 'DocumentType',
    'ParserError', 'ParserCancelledError', 'ParserTimeoutError',
    'ParserLimitExceededError', 'ParserProgress', 'ParserStats', 'AsyncParserPool',
}

def __getattr__(name: str):
    if name in _parser_names:
        if __lazy_modules['parser'] is None:
            from oracle.ingestion import parser as _p
            __lazy_modules['parser'] = _p
        return getattr(__lazy_modules['parser'], name)
    if name in _sequence_packing_names:
        if __lazy_modules.get('sequence_packing') is None:
            from oracle.ingestion import sequence_packing as _sp
            __lazy_modules['sequence_packing'] = _sp
        return getattr(__lazy_modules['sequence_packing'], name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

from oracle.ingestion.chunking import (
    SemanticChunker,
    TextChunk,
    ChunkMetadata,
    ChunkingStrategy,
    ChunkingError,
    ChunkingCancelledError,
    ChunkingTimeoutError,
    ChunkingLimitExceededError,
    ChunkingProgress,
    ChunkingStats,
    AsyncChunkingPool,
)

from oracle.ingestion.entity_extraction import (
    EntityExtractionWorker,
    Entity,
    EntityExtractionResult,
    EntityType,
    EntityExtractionError,
    EntityExtractionCancelledError,
    EntityExtractionTimeoutError,
    EntityExtractionProgress,
    EntityExtractionStats,
    AsyncEntityExtractionPool,
)

from oracle.ingestion.embedding import (
    EmbeddingWorker,
    EmbeddingResult,
    EmbeddingError,
    EmbeddingCancelledError,
    EmbeddingTimeoutError,
    EmbeddingLimitExceededError,
    QdrantError,
    EmbeddingProgress,
    EmbeddingStats,
    AsyncEmbeddingPool,
)

from oracle.ingestion.file_discovery import (
    FileDiscoveryWorker,
    DiscoveredFile,
    FileFilter,
    DiscoveryError,
    DiscoveryCancelledError,
    DiscoveryLimitExceededError,
    DiscoveryStats,
    DiscoveryProgress,
)

from oracle.ingestion.coordinator import (
    IngestionCoordinator,
    IngestionConfig,
    IngestionProgress,
    IngestionStats,
    IngestionStage,
)

from oracle.ingestion.vector_store import (
    VectorStoreWorker,
    VectorPoint,
    VectorStoreResult,
    VectorStoreError,
    VectorStoreCancelledError,
    VectorStoreTimeoutError,
    QdrantConnectionError,
    CollectionNotFoundError,
    VectorStoreProgress,
    VectorStoreStats,
    AsyncVectorStorePool,
)

# --- Shared library modules ---
from oracle.ingestion.nats_bus import (
    OracleNATSBus as _LegacyOracleNATSBus,
    NatsConfig as _LegacyNatsConfig,
    TaskMessage as _LegacyTaskMessage,
    ResultMessage as _LegacyResultMessage,
    AgentMessage as _LegacyAgentMessage,
    EmbeddingPoint,
    load_nats_config as _legacy_load_nats_config,
)

# Re-export nats_protocol types (new canonical protocol)
from oracle.ingestion.nats_protocol import (
    OracleNATSBus,
    NatsConfig,
    TaskMessage,
    ResultMessage,
    AgentMessage,
    TaskCommandMessage,
    TaskResultMessage,
    AgentHeartbeatMessage,
    InvestigationLifecycleMessage,
    load_nats_config,
    # Stream constants
    STREAM_DEFS,
    STREAM_INGESTION,
    STREAM_EXTRACTION,
    STREAM_EMBEDDING,
    STREAM_GRAPH_WRITES,
    STREAM_INVESTIGATION,
    STREAM_RESULTS,
    DLQ_SUFFIX,
    # Enums
    TaskStatus,
    TaskAction,
    InvestigationAction,
    MessageType,
    # Validation
    validate_message,
    # Backward compat
    EmbeddingBus,
)


from oracle.ingestion.cache_manager import (
    CacheManager,
    CacheEntry,
    LRUCache,
    get_cache_manager,
    init_cache_manager,
)

from oracle.ingestion.metrics import (
    ContractMetricsCollector,
    MetricRecord,
    LoggingContext,
    setup_structured_logging,
    set_logging_context,
    get_logging_context,
    get_global_context,
    set_global_context,
    get_metrics_collector,
    track_performance,
    metrics_update_loop,
    PROMETHEUS_AVAILABLE,
    ingestion_parsing_rate_docs_per_second,
    ingestion_chunking_rate_chunks_per_second,
    ingestion_embedding_rate_chunks_per_second,
    ingestion_extraction_rate_chunks_per_second,
    ingestion_error_rate_percent,
    ingestion_queue_size,
)

from oracle.ingestion.performance_profiler import (
    PerformanceProfiler,
    StageMetrics,
    get_profiler,
    profile_stage,
    PipelineTimer,
)

# --- Deferred imports (torch-dependent) ---
__lazy_modules['sequence_packing'] = None
_sequence_packing_names = {
    'SequencePacker', 'DynamicBatchSizer',
    'estimate_sequence_length', 'calculate_optimal_batch_size',
}

from oracle.ingestion.ledger import (
    IngestionLedger,
    LedgerEntry,
    StageRecord,
    FailedEntry,
    StageStatus,
    FileStatus,
)

# --- NATS pipeline dispatch ---
from oracle.ingestion.dispatcher import (
    FileDiscoveryDispatcher,
    PipelineStageHandler,
    ParseResultHandler,
    ChunkResultHandler,
    EmbedResultHandler,
    ExtractResultHandler,
    GraphResultHandler,
    PipelineRouter,
    PipelineContext,
    create_pipeline_components,
    close_pipeline_components,
    # Stage constants
    STAGE_PARSE,
    STAGE_CHUNK,
    STAGE_EXTRACT,
    STAGE_EMBED,
    STAGE_QDRANT,
    STAGE_GRAPH,
)

from oracle.ingestion.pipeline_worker import (
    ParseWorker,
    ChunkWorker,
    ExtractWorker,
    EmbedWorker,
    GraphWorker,
    WORKER_CLASSES,
)

__all__ = [
    # Parser
    "DocumentParser",
    "ParsedDocument",
    "DocumentMetadata",
    "DocumentType",
    "ParserError",
    "ParserCancelledError",
    "ParserTimeoutError",
    "ParserLimitExceededError",
    "ParserProgress",
    "ParserStats",
    "AsyncParserPool",
    # Chunking
    "SemanticChunker",
    "TextChunk",
    "ChunkMetadata",
    "ChunkingStrategy",
    "ChunkingError",
    "ChunkingCancelledError",
    "ChunkingTimeoutError",
    "ChunkingLimitExceededError",
    "ChunkingProgress",
    "ChunkingStats",
    "AsyncChunkingPool",
    # Entity extraction
    "EntityExtractionWorker",
    "Entity",
    "EntityExtractionResult",
    "EntityType",
    "EntityExtractionError",
    "EntityExtractionCancelledError",
    "EntityExtractionTimeoutError",
    "EntityExtractionProgress",
    "EntityExtractionStats",
    "AsyncEntityExtractionPool",
    # Embedding
    "EmbeddingWorker",
    "EmbeddingResult",
    "EmbeddingError",
    "EmbeddingCancelledError",
    "EmbeddingTimeoutError",
    "EmbeddingLimitExceededError",
    "QdrantError",
    "EmbeddingProgress",
    "EmbeddingStats",
    "AsyncEmbeddingPool",
    # File discovery
    "FileDiscoveryWorker",
    "DiscoveredFile",
    "FileFilter",
    "DiscoveryError",
    "DiscoveryCancelledError",
    "DiscoveryLimitExceededError",
    "DiscoveryStats",
    "DiscoveryProgress",
    # Coordinator
    "IngestionCoordinator",
    "IngestionConfig",
    "IngestionProgress",
    "IngestionStats",
    "IngestionStage",
    # Vector store
    "VectorStoreWorker",
    "VectorPoint",
    "VectorStoreResult",
    "VectorStoreError",
    "VectorStoreCancelledError",
    "VectorStoreTimeoutError",
    "QdrantConnectionError",
    "CollectionNotFoundError",
    "VectorStoreProgress",
    "VectorStoreStats",
    "AsyncVectorStorePool",
    # NATS bus (nats_protocol — canonical)
    "OracleNATSBus",
    "NatsConfig",
    "TaskMessage",
    "ResultMessage",
    "AgentMessage",
    "TaskCommandMessage",
    "TaskResultMessage",
    "AgentHeartbeatMessage",
    "InvestigationLifecycleMessage",
    "EmbeddingPoint",
    "load_nats_config",
    # NATS stream/constants
    "STREAM_DEFS",
    "STREAM_INGESTION",
    "STREAM_EXTRACTION",
    "STREAM_EMBEDDING",
    "STREAM_GRAPH_WRITES",
    "STREAM_INVESTIGATION",
    "STREAM_RESULTS",
    "DLQ_SUFFIX",
    "TaskStatus",
    "TaskAction",
    "InvestigationAction",
    "MessageType",
    "validate_message",
    "EmbeddingBus",
    # Cache
    "CacheManager",
    "CacheEntry",
    "LRUCache",
    "get_cache_manager",
    "init_cache_manager",
    # Metrics
    "ContractMetricsCollector",
    "MetricRecord",
    "LoggingContext",
    "setup_structured_logging",
    "set_logging_context",
    "get_logging_context",
    "get_global_context",
    "set_global_context",
    "get_metrics_collector",
    "track_performance",
    "metrics_update_loop",
    "PROMETHEUS_AVAILABLE",
    # Performance
    "PerformanceProfiler",
    "StageMetrics",
    "get_profiler",
    "profile_stage",
    "PipelineTimer",
    # Sequence packing
    "SequencePacker",
    "DynamicBatchSizer",
    "estimate_sequence_length",
    "calculate_optimal_batch_size",
    # Ledger
    "IngestionLedger",
    "LedgerEntry",
    "StageRecord",
    "FailedEntry",
    "StageStatus",
    "FileStatus",
    # NATS pipeline dispatch
    "FileDiscoveryDispatcher",
    "PipelineStageHandler",
    "ParseResultHandler",
    "ChunkResultHandler",
    "EmbedResultHandler",
    "ExtractResultHandler",
    "GraphResultHandler",
    "PipelineRouter",
    "PipelineContext",
    "create_pipeline_components",
    "close_pipeline_components",
    "STAGE_PARSE",
    "STAGE_CHUNK",
    "STAGE_EXTRACT",
    "STAGE_EMBED",
    "STAGE_QDRANT",
    "STAGE_GRAPH",
    # Pipeline workers
    "ParseWorker",
    "ChunkWorker",
    "ExtractWorker",
    "EmbedWorker",
    "GraphWorker",
    "WORKER_CLASSES",
]
