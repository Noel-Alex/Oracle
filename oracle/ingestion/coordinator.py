"""
ORACLE Ingestion Coordinator (Production Grade)

This module implements the main coordinator for the ingestion pipeline,
orchestrating all workers and managing the end-to-end process.

Key Features:
- Orchestrates all ingestion workers
- Manages pipeline state and progress
- Handles errors and recovery
- Provides comprehensive monitoring
- Supports cancellation and resumption
- Smart resource management
"""

import asyncio
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Dict, Any, List, Callable
import structlog

from oracle.ingestion.metrics import (
    get_metrics_collector,
    ContractMetricsCollector,
    ingestion_parsing_rate_docs_per_second,
    ingestion_chunking_rate_chunks_per_second,
    ingestion_embedding_rate_chunks_per_second,
    ingestion_extraction_rate_chunks_per_second,
    ingestion_error_rate_percent,
    ingestion_queue_size,
)

from oracle.ingestion.file_discovery import (
    FileDiscoveryWorker,
    FileFilter,
    DiscoveredFile,
    DiscoveryProgress,
    DiscoveryStats,
)
from oracle.ingestion.parser import (
    DocumentParser,
    ParsedDocument,
    ParserProgress,
    ParserStats,
)
from oracle.ingestion.chunking import (
    SemanticChunker,
    TextChunk,
    ChunkingProgress,
    ChunkingStats,
    ChunkingStrategy,
)
from oracle.ingestion.embedding import (
    EmbeddingWorker,
    EmbeddingResult,
    EmbeddingProgress,
    EmbeddingStats,
)
from oracle.ingestion.entity_extraction import (
    EntityExtractionWorker,
    Entity,
    EntityExtractionResult,
    EntityExtractionProgress,
    EntityExtractionStats,
    AsyncEntityExtractionPool,
)
from oracle.ingestion.vector_store import (
    VectorStoreWorker,
    VectorPoint,
    VectorStoreResult,
    VectorStoreProgress,
    VectorStoreStats,
)

logger = structlog.get_logger()


class IngestionStage(Enum):
    """Ingestion pipeline stages."""
    DISCOVERY = "discovery"
    PARSING = "parsing"
    CHUNKING = "chunking"
    EMBEDDING = "embedding"
    ENTITY_EXTRACTION = "entity_extraction"
    VECTOR_STORAGE = "vector_storage"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


@dataclass
class IngestionConfig:
    """Configuration for ingestion pipeline."""
    # Discovery config
    discovery_root: str
    discovery_patterns: List[str] = field(default_factory=lambda: ["**/*.txt", "**/*.md", "**/*.pdf", "**/*.docx"])
    discovery_exclude_patterns: List[str] = field(default_factory=lambda: ["**/.git/**", "**/node_modules/**"])
    discovery_max_files: int = 10000
    discovery_max_depth: int = 10
    
    # Parsing config
    parsing_timeout: int = 300
    parsing_max_retries: int = 3
    
    # Chunking config
    chunking_strategy: str = "semantic"
    chunking_chunk_size: int = 512
    chunking_chunk_overlap: int = 64
    chunking_max_chunks: int = 10000
    
    # Embedding config
    embedding_model: str = "jina-embeddings-v5-text-small"
    embedding_dim: int = 1024
    embedding_batch_size: int = 32
    embedding_timeout: int = 300
    
    # Entity extraction config
    entity_extraction_model: str = "urchade/gliner_multi-v2.1"
    entity_extraction_types: List[str] = field(default_factory=lambda: ["person", "organization", "location", "event", "date"])
    entity_extraction_batch_size: int = 128
    entity_extraction_timeout: int = 300
    
    # Vector store config
    vector_store_url: str = "http://localhost:16333"
    vector_store_collection: str = "oracle_vectors"
    vector_store_batch_size: int = 100
    vector_store_timeout: int = 300
    
    # General config
    max_workers: int = 4
    enable_progress: bool = True
    enable_monitoring: bool = True
    enable_entity_extraction: bool = True  # Skip when GPU service unavailable


@dataclass
class IngestionProgress:
    """Progress information for ingestion pipeline."""
    stage: IngestionStage
    current_stage_progress: float
    overall_progress: float
    elapsed_time_seconds: float
    estimated_time_remaining_seconds: float
    files_discovered: int = 0
    files_parsed: int = 0
    documents_chunked: int = 0
    chunks_embedded: int = 0
    entities_extracted: int = 0
    vectors_stored: int = 0
    errors: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert progress to dictionary."""
        return {
            'stage': self.stage.value,
            'current_stage_progress': self.current_stage_progress,
            'overall_progress': self.overall_progress,
            'elapsed_time_seconds': self.elapsed_time_seconds,
            'estimated_time_remaining_seconds': self.estimated_time_remaining_seconds,
            'files_discovered': self.files_discovered,
            'files_parsed': self.files_parsed,
            'documents_chunked': self.documents_chunked,
            'chunks_embedded': self.chunks_embedded,
            'entities_extracted': self.entities_extracted,
            'vectors_stored': self.vectors_stored,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


@dataclass
class IngestionStats:
    """Statistics for ingestion pipeline."""
    total_files: int = 0
    files_discovered: int = 0
    files_parsed: int = 0
    files_failed: int = 0
    documents_chunked: int = 0
    chunks_created: int = 0
    chunks_embedded: int = 0
    entities_extracted: int = 0
    vectors_stored: int = 0
    discovery_time_seconds: float = 0.0
    parsing_time_seconds: float = 0.0
    chunking_time_seconds: float = 0.0
    embedding_time_seconds: float = 0.0
    entity_extraction_time_seconds: float = 0.0
    vector_storage_time_seconds: float = 0.0
    total_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert stats to dictionary."""
        return {
            'total_files': self.total_files,
            'files_discovered': self.files_discovered,
            'files_parsed': self.files_parsed,
            'files_failed': self.files_failed,
            'documents_chunked': self.documents_chunked,
            'chunks_created': self.chunks_created,
            'chunks_embedded': self.chunks_embedded,
            'entities_extracted': self.entities_extracted,
            'vectors_stored': self.vectors_stored,
            'discovery_time_seconds': self.discovery_time_seconds,
            'parsing_time_seconds': self.parsing_time_seconds,
            'chunking_time_seconds': self.chunking_time_seconds,
            'embedding_time_seconds': self.embedding_time_seconds,
            'entity_extraction_time_seconds': self.entity_extraction_time_seconds,
            'vector_storage_time_seconds': self.vector_storage_time_seconds,
            'total_time_seconds': self.total_time_seconds,
            'throughput_files_per_sec': self.files_parsed / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'throughput_chunks_per_sec': self.chunks_embedded / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


class IngestionCoordinator:
    """
    Main coordinator for the ingestion pipeline.
    
    Features:
    - Orchestrates all ingestion workers
    - Manages pipeline state and progress
    - Handles errors and recovery
    - Provides comprehensive monitoring
    - Supports cancellation and resumption
    - Smart resource management
    """
    
    def __init__(
        self,
        config: IngestionConfig,
        progress_callback: Optional[Callable[[IngestionProgress], None]] = None,
    ):
        """
        Initialize ingestion coordinator.
        
        Args:
            config: Ingestion configuration
            progress_callback: Optional progress callback
        """
        self.config = config
        self.progress_callback = progress_callback
        self.metrics: ContractMetricsCollector = get_metrics_collector()
        
        # Initialize workers
        self._discovery_worker = FileDiscoveryWorker(
            corpus_path=Path(config.discovery_root),
            file_filter=FileFilter.ALL,
            max_files=config.discovery_max_files,
            max_depth=config.discovery_max_depth,
            include_patterns=config.discovery_patterns,
            exclude_patterns=config.discovery_exclude_patterns,
        )
        
        self._parser = DocumentParser(
            timeout_seconds=config.parsing_timeout,
            retry_attempts=config.parsing_max_retries,
        )
        
        self._chunker = SemanticChunker(
            strategy=ChunkingStrategy(config.chunking_strategy),
            chunk_size=config.chunking_chunk_size,
            chunk_overlap=config.chunking_chunk_overlap,
            max_chunks=config.chunking_max_chunks,
        )
        
        self._embedding_worker = EmbeddingWorker(
            model_name=config.embedding_model,
            embedding_dim=config.embedding_dim,
            batch_size=config.embedding_batch_size,
            timeout_seconds=config.embedding_timeout,
        )
        
        self._entity_worker = EntityExtractionWorker(
            model_name=config.entity_extraction_model,
            batch_size=config.entity_extraction_batch_size,
            timeout_seconds=config.entity_extraction_timeout,
            entity_types=config.entity_extraction_types,
        )
        
        self._vector_store = VectorStoreWorker(
            qdrant_url=config.vector_store_url,
            collection_name=config.vector_store_collection,
            vector_dim=config.embedding_dim,
            batch_size=config.vector_store_batch_size,
            timeout_seconds=config.vector_store_timeout,
        )
        
        # State management
        self._stage = IngestionStage.DISCOVERY
        self._cancelled = False
        self._start_time = 0.0
        self._last_progress_time = 0.0
        
        # Statistics
        self._stats = IngestionStats()
        
        # Intermediate data
        self._discovered_files: List[DiscoveredFile] = []
        self._parsed_documents: List[ParsedDocument] = []
        self._chunks: List[TextChunk] = []
        self._embeddings: List[EmbeddingResult] = []
        self._entities: List[Entity] = []
        
        logger.info(
            "ingestion_coordinator_initialized",
            config=config,
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing ingestion operation."""
        logger.info("ingestion_coordinator_cancelled")
        self._cancelled = True
        self._discovery_worker.cancel()
        self._parser.cancel()
        self._chunker.cancel()
        self._embedding_worker.cancel()
        self._entity_worker.cancel()
        self._vector_store.cancel()
    
    def get_stats(self) -> IngestionStats:
        """Get ingestion statistics."""
        return self._stats
    
    def get_progress(self) -> IngestionProgress:
        """Get current ingestion progress."""
        elapsed = time.time() - self._start_time if self._start_time > 0 else 0.0
        
        # Calculate overall progress based on stage
        stage_weights = {
            IngestionStage.DISCOVERY: 0.1,
            IngestionStage.PARSING: 0.2,
            IngestionStage.CHUNKING: 0.2,
            IngestionStage.EMBEDDING: 0.2,
            IngestionStage.ENTITY_EXTRACTION: 0.15,
            IngestionStage.VECTOR_STORAGE: 0.15,
        }
        
        stage_progress = 0.0
        overall_progress = 0.0
        
        # Get list of stages in order
        stage_order = [
            IngestionStage.DISCOVERY,
            IngestionStage.PARSING,
            IngestionStage.CHUNKING,
            IngestionStage.EMBEDDING,
            IngestionStage.ENTITY_EXTRACTION,
            IngestionStage.VECTOR_STORAGE,
        ]
        
        current_stage_index = stage_order.index(self._stage)
        
        for i, stage in enumerate(stage_order):
            if i < current_stage_index:
                # Add full weight for completed stages
                overall_progress += stage_weights[stage]
            elif i == current_stage_index:
                # Add partial weight for current stage
                overall_progress += stage_weights[stage] * stage_progress
        
        return IngestionProgress(
            stage=self._stage,
            current_stage_progress=stage_progress,
            overall_progress=overall_progress,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=0.0,  # TODO: Calculate
            files_discovered=self._stats.files_discovered,
            files_parsed=self._stats.files_parsed,
            documents_chunked=self._stats.documents_chunked,
            chunks_embedded=self._stats.chunks_embedded,
            entities_extracted=self._stats.entities_extracted,
            vectors_stored=self._stats.vectors_stored,
            errors=self._stats.errors,
        )
    
    def _update_progress(self, force: bool = False) -> None:
        """Update progress information."""
        if not self.progress_callback:
            return
        
        # Throttle progress updates (max once per second)
        now = time.time()
        if not force and now - self._last_progress_time < 1.0:
            return
        
        self._last_progress_time = now
        
        progress = self.get_progress()
        
        try:
            self.progress_callback(progress)
        except Exception as e:
            logger.warning(f"Error in progress callback: {e}")
    
    async def run(self) -> IngestionStats:
        """
        Run the complete ingestion pipeline.
        
        Returns:
            Final ingestion statistics
        """
        self._start_time = time.time()
        self._stage = IngestionStage.DISCOVERY
        
        logger.info("ingestion_pipeline_started", config=self.config)
        
        try:
            # Stage 1: File Discovery
            await self._run_discovery()
            
            # Stage 2: Document Parsing
            await self._run_parsing()
            
            # Stage 3: Semantic Chunking
            await self._run_chunking()
            
            # Stage 4: Embedding Generation
            await self._run_embedding()
            
            # Stage 5: Entity Extraction (skip if disabled — e.g. no GPU service)
            if self.config.enable_entity_extraction:
                await self._run_entity_extraction()
            else:
                logger.info("entity_extraction_stage_skipped", reason="disabled")
            
            # Stage 6: Vector Storage
            await self._run_vector_storage()
            
            # Mark as completed
            self._stage = IngestionStage.COMPLETED
            self._update_progress(force=True)
            
            logger.info("ingestion_pipeline_completed", stats=self._stats)
            
            return self._stats
            
        except Exception as e:
            logger.error("ingestion_pipeline_failed", error=str(e))
            self._stage = IngestionStage.FAILED
            self._stats.errors.append(str(e))
            self._update_progress(force=True)
            raise
    
    async def _run_discovery(self) -> None:
        """Run file discovery stage."""
        logger.info("discovery_stage_started")
        self._stage = IngestionStage.DISCOVERY
        
        start_time = time.time()
        
        # Discover files
        self._discovered_files = await self._discovery_worker.discover_files()
        
        elapsed = time.time() - start_time
        self._stats.discovery_time_seconds = elapsed
        self._stats.files_discovered = len(self._discovered_files)
        self._stats.total_files = len(self._discovered_files)
        
        logger.info(
            "discovery_stage_completed",
            files_discovered=len(self._discovered_files),
            elapsed_time_seconds=elapsed,
        )
    
    async def _run_parsing(self) -> None:
        """Run document parsing stage."""
        logger.info("parsing_stage_started")
        self._stage = IngestionStage.PARSING
        
        start_time = time.time()
        
        # Parse documents
        for file_info in self._discovered_files:
            if self._cancelled:
                raise Exception("Ingestion cancelled")
            
            try:
                document = await self._parser.parse(file_info.path)
                self._parsed_documents.append(document)
                self._stats.files_parsed += 1
            except Exception as e:
                logger.error("parsing_failed", file_path=str(file_info.path), error=str(e))
                self._stats.files_failed += 1
                self._stats.errors.append(f"Parsing failed for {file_info.path}: {e}")
        
        elapsed = time.time() - start_time
        self._stats.parsing_time_seconds = elapsed

        if self._stats.files_parsed > 0:
            rate = self._stats.files_parsed / elapsed if elapsed > 0 else 0
            self.metrics.record_throughput("parsing", self._stats.files_parsed, elapsed)
            ingestion_parsing_rate_docs_per_second.set(rate)

        logger.info(
            "parsing_stage_completed",
            documents_parsed=len(self._parsed_documents),
            elapsed_time_seconds=elapsed,
        )
    
    async def _run_chunking(self) -> None:
        """Run semantic chunking stage."""
        logger.info("chunking_stage_started")
        self._stage = IngestionStage.CHUNKING
        
        start_time = time.time()
        
        # Chunk documents
        for document in self._parsed_documents:
            if self._cancelled:
                raise Exception("Ingestion cancelled")
            
            try:
                chunks = await self._chunker.chunk(document.content, document.metadata.file_path)
                self._chunks.extend(chunks)
                self._stats.documents_chunked += 1
                self._stats.chunks_created += len(chunks)
            except Exception as e:
                logger.error("chunking_failed", document_id=document.metadata.file_path, error=str(e))
                self._stats.errors.append(f"Chunking failed for {document.metadata.file_path}: {e}")
        
        elapsed = time.time() - start_time
        self._stats.chunking_time_seconds = elapsed

        if self._stats.chunks_created > 0:
            rate = self._stats.chunks_created / elapsed if elapsed > 0 else 0
            self.metrics.record_throughput("chunking", self._stats.chunks_created, elapsed)
            ingestion_chunking_rate_chunks_per_second.set(rate)

        logger.info(
            "chunking_stage_completed",
            documents_chunked=self._stats.documents_chunked,
            chunks_created=self._stats.chunks_created,
            elapsed_time_seconds=elapsed,
        )
    
    async def _run_embedding(self) -> None:
        """Run embedding generation stage with batch processing."""
        logger.info("embedding_stage_started")
        self._stage = IngestionStage.EMBEDDING

        start_time = time.time()

        # Batch process embeddings for maximum throughput
        # This is the KEY OPTIMIZATION - process all chunks in batches instead of one at a time
        chunks_data = [
            (chunk.text, chunk.metadata.chunk_id, {
                "document_id": chunk.metadata.source_document,
                "chunk_index": chunk.metadata.chunk_index,
            })
            for chunk in self._chunks
        ]

        # Use batch processing from embedding pool
        from oracle.ingestion.embedding import AsyncEmbeddingPool
        embedding_pool = AsyncEmbeddingPool(
            max_workers=self.config.max_workers,
            worker_config={
                "model_name": self.config.embedding_model,
                "embedding_dim": self.config.embedding_dim,
                "batch_size": self.config.embedding_batch_size,
                "timeout_seconds": self.config.embedding_timeout,
            },
        )

        results = await embedding_pool.embed_batch(
            chunks_data,
            batch_size=self.config.embedding_batch_size,
        )
        self._embeddings.extend(results)
        self._stats.chunks_embedded += len(results)

        elapsed = time.time() - start_time
        self._stats.embedding_time_seconds = elapsed

        if self._stats.chunks_embedded > 0:
            rate = self._stats.chunks_embedded / elapsed if elapsed > 0 else 0
            self.metrics.record_throughput("embedding", self._stats.chunks_embedded, elapsed)
            ingestion_embedding_rate_chunks_per_second.set(rate)

        logger.info(
            "embedding_stage_completed",
            chunks_embedded=self._stats.chunks_embedded,
            elapsed_time_seconds=elapsed,
            throughput_chunks_per_sec=self._stats.chunks_embedded / elapsed if elapsed > 0 else 0,
        )
    
    async def _run_entity_extraction(self) -> None:
        """Run entity extraction stage with batch processing."""
        logger.info("entity_extraction_stage_started")
        self._stage = IngestionStage.ENTITY_EXTRACTION

        start_time = time.time()

        # Batch process entity extraction for maximum throughput
        # This is the KEY OPTIMIZATION - process all chunks in batches instead of one at a time
        chunks_data = [
            (chunk.text, chunk.metadata.chunk_id)
            for chunk in self._chunks
        ]

        # Use batch processing from entity extraction pool
        entity_pool = AsyncEntityExtractionPool(
            max_workers=self.config.max_workers,
            worker_config={
                "model_name": self.config.entity_extraction_model,
                "batch_size": self.config.entity_extraction_batch_size,
                "timeout_seconds": self.config.entity_extraction_timeout,
                "entity_types": self.config.entity_extraction_types,
            },
            batch_size=self.config.entity_extraction_batch_size,
        )

        results = await entity_pool.extract_batch(
            chunks_data,
            batch_size=self.config.entity_extraction_batch_size,
        )
        for result in results:
            self._entities.extend(result.entities)
            self._stats.entities_extracted += len(result.entities)

        elapsed = time.time() - start_time
        self._stats.entity_extraction_time_seconds = elapsed

        if self._stats.entities_extracted > 0:
            rate = len(results) / elapsed if elapsed > 0 else 0
            self.metrics.record_throughput("extraction", len(results), elapsed)
            ingestion_extraction_rate_chunks_per_second.set(rate)

        logger.info(
            "entity_extraction_stage_completed",
            entities_extracted=self._stats.entities_extracted,
            elapsed_time_seconds=elapsed,
            throughput_chunks_per_sec=len(results) / elapsed if elapsed > 0 else 0,
        )
    
    async def _run_vector_storage(self) -> None:
        """Run vector storage stage."""
        logger.info("vector_storage_stage_started")
        self._stage = IngestionStage.VECTOR_STORAGE
        
        start_time = time.time()
        
        import uuid
        
        # Store vectors
        for i, (chunk, embedding) in enumerate(zip(self._chunks, self._embeddings)):
            if self._cancelled:
                raise Exception("Ingestion cancelled")
            
            try:
                point_uuid = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk.metadata.chunk_id))
                point = VectorPoint(
                    id=point_uuid,
                    vector=embedding.embedding,
                    payload={
                        "text": chunk.text,
                        "document_id": chunk.metadata.source_document,
                        "chunk_index": chunk.metadata.chunk_index,
                        "chunk_id": chunk.metadata.chunk_id,
                        "entities": [e.to_dict() for e in self._entities if e.chunk_id == chunk.metadata.chunk_id],
                    },
                )
                result = await self._vector_store.store(point)
                if not result.success:
                    raise Exception(result.error or "Unknown vector storage error")
                self._stats.vectors_stored += 1
            except Exception as e:
                logger.error("vector_storage_failed", chunk_id=chunk.metadata.chunk_id, error=str(e))
                self._stats.errors.append(f"Vector storage failed for {chunk.metadata.chunk_id}: {e}")
        
        elapsed = time.time() - start_time
        self._stats.vector_storage_time_seconds = elapsed
        self._stats.total_time_seconds = time.time() - self._start_time
        
        logger.info(
            "vector_storage_stage_completed",
            vectors_stored=self._stats.vectors_stored,
            elapsed_time_seconds=elapsed,
        )
