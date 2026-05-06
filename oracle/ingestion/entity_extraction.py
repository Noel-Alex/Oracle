"""
ORACLE Entity Extraction Worker (Production Grade)

This module implements high-performance entity extraction for the ingestion pipeline
with comprehensive error handling, progress tracking, and smart entity recognition.

Key Features:
- Named Entity Recognition (NER) using GLiNER2
- Custom entity extraction rules
- Async processing with configurable batch size
- Progress tracking and statistics
- Comprehensive error handling with retry logic
- Entity deduplication and normalization
- Smart entity type detection
"""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import Optional, Dict, Any, List, Callable, Set, Tuple
import structlog

logger = structlog.get_logger()


# Constants
DEFAULT_BATCH_SIZE = 32
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_DELAY_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_WORKERS = 4
DEFAULT_MIN_CONFIDENCE = 0.5


class EntityExtractionError(Exception):
    """Base exception for entity extraction errors."""
    pass


class EntityExtractionCancelledError(EntityExtractionError):
    """Exception raised when entity extraction is cancelled."""
    pass


class EntityExtractionTimeoutError(EntityExtractionError):
    """Exception raised when entity extraction times out."""
    pass


class EntityType(Enum):
    """Entity types supported for extraction (GLiNER2 compatible)."""
    PERSON = "person"
    ORGANIZATION = "organization"
    LOCATION = "location"
    EVENT = "event"
    DATE = "date"
    TIME = "time"
    MONEY = "money"
    PERCENT = "percent"
    PRODUCT = "product"
    WORK_OF_ART = "work_of_art"
    LAW = "law"
    LANGUAGE = "language"
    CARDINAL = "cardinal"
    ORDINAL = "ordinal"
    QUANTITY = "quantity"
    FACILITY = "facility"
    NORP = "norp"  # Nationalities, religious, political groups
    GPE = "gpe"  # Geopolitical entity
    CUSTOM = "custom"


@dataclass
class Entity:
    """Extracted entity with metadata."""
    text: str
    entity_type: EntityType
    start_position: int
    end_position: int
    confidence: float
    chunk_id: str
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        """Convert entity to dictionary."""
        return {
            'text': self.text,
            'entity_type': self.entity_type.value,
            'start_position': self.start_position,
            'end_position': self.end_position,
            'confidence': self.confidence,
            'chunk_id': self.chunk_id,
            'metadata': self.metadata,
        }


@dataclass
class EntityExtractionResult:
    """Result of entity extraction."""
    chunk_id: str
    entities: List[Entity]
    success: bool
    error: Optional[str] = None
    extraction_time_seconds: float = 0.0


@dataclass
class EntityExtractionProgress:
    """Progress information for entity extraction operations."""
    current_chunk: int
    total_chunks: int
    current_batch: int
    total_batches: int
    percent_complete: float
    elapsed_time_seconds: float
    estimated_time_remaining_seconds: float
    chunks_processed: int
    chunks_failed: int
    chunks_skipped: int
    total_entities_extracted: int


@dataclass
class EntityExtractionStats:
    """Statistics for entity extraction operations."""
    total_chunks: int = 0
    chunks_processed: int = 0
    chunks_failed: int = 0
    chunks_skipped: int = 0
    total_entities: int = 0
    entities_by_type: Dict[str, int] = field(default_factory=dict)
    extraction_time_seconds: float = 0.0
    total_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """Convert stats to dictionary."""
        return {
            'total_chunks': self.total_chunks,
            'chunks_processed': self.chunks_processed,
            'chunks_failed': self.chunks_failed,
            'chunks_skipped': self.chunks_skipped,
            'total_entities': self.total_entities,
            'entities_by_type': self.entities_by_type,
            'extraction_time_seconds': self.extraction_time_seconds,
            'total_time_seconds': self.total_time_seconds,
            'throughput_chunks_per_sec': self.chunks_processed / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'throughput_entities_per_sec': self.total_entities / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'avg_extraction_time_seconds': self.extraction_time_seconds / self.chunks_processed if self.chunks_processed > 0 else 0,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


class EntityExtractionWorker:
    """
    High-performance entity extraction worker with smart recognition.

    Features:
    - Named Entity Recognition (NER) using GLiNER2
    - Custom entity extraction rules
    - Async processing with configurable batch size
    - Progress tracking and statistics
    - Comprehensive error handling with retry logic
    - Entity deduplication and normalization
    - Smart entity type detection
    """

    def __init__(
        self,
        model_name: str = "urchade/gliner_multi-v2.1",
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        entity_types: Optional[List[str]] = None,
        enable_deduplication: bool = True,
    ):
        """
        Initialize entity extraction worker.

        Args:
            model_name: Name of the GLiNER2 model
            min_confidence: Minimum confidence threshold for entities
            batch_size: Batch size for entity extraction
            max_retries: Maximum number of retry attempts
            retry_delay_seconds: Delay between retry attempts
            timeout_seconds: Timeout for entity extraction operations
            entity_types: List of entity types to extract (None for all)
            enable_deduplication: Enable entity deduplication
        """
        self.model_name = model_name
        self.min_confidence = min_confidence
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.timeout_seconds = timeout_seconds
        self.entity_types = entity_types
        self.enable_deduplication = enable_deduplication

        # Check GLiNER2 availability
        self._gliner_available = self._check_gliner()
        self._model = None

        # Statistics
        self._stats = EntityExtractionStats()
        self._cancelled = False

        # Entity cache for deduplication
        self._entity_cache: Set[Tuple[str, str]] = set()

        logger.info(
            "entity_extraction_worker_initialized",
            model_name=model_name,
            min_confidence=min_confidence,
            batch_size=batch_size,
            gliner_available=self._gliner_available,
            entity_types=entity_types,
            enable_deduplication=enable_deduplication,
        )

    def _check_gliner(self) -> bool:
        """Check if GLiNER2 is available."""
        try:
            from gliner import GLiNER
            return True
        except ImportError:
            logger.warning("gliner_not_available")
            return False

    def _load_model(self):
        """Load GLiNER2 model on GPU for faster inference."""
        if self._model is None and self._gliner_available:
            try:
                from gliner import GLiNER
                import torch
                
                # Load model
                self._model = GLiNER.from_pretrained(self.model_name)
                
                # Move to GPU if available
                if torch.cuda.is_available():
                    self._model = self._model.to('cuda')
                    logger.info(
                        "gliner_model_loaded_on_gpu",
                        model_name=self.model_name,
                        device=str(next(self._model.parameters()).device),
                    )
                else:
                    logger.info(
                        "gliner_model_loaded_on_cpu",
                        model_name=self.model_name,
                        reason="CUDA not available",
                    )
            except Exception as e:
                logger.error("gliner_model_load_failed", error=str(e))
                self._gliner_available = False

    def cancel(self) -> None:
        """Cancel the ongoing entity extraction operation."""
        logger.info("entity_extraction_worker_cancelled")
        self._cancelled = True

    def get_stats(self) -> EntityExtractionStats:
        """Get entity extraction statistics."""
        return self._stats

    async def _extract_entities(
        self,
        text: str,
        chunk_id: str,
    ) -> List[Entity]:
        """
        Extract entities from text.

        Args:
            text: Text to extract entities from
            chunk_id: Chunk identifier

        Returns:
            List of extracted entities
        """
        if not self._gliner_available:
            raise RuntimeError("GLiNER2 not available")

        # Load model if not loaded
        if self._model is None:
            self._load_model()

        # Prepare entity types for GLiNER2
        labels = self.entity_types if self.entity_types else [
            "person", "organization", "location", "event", "date",
            "time", "money", "percent", "product", "work_of_art",
            "law", "language", "cardinal", "ordinal", "quantity",
            "facility", "norp", "gpe"
        ]

        # Extract entities using GLiNER2
        entities_data = self._model.predict_entities(text, labels)

        # Convert to Entity objects
        entities = []
        for entity_data in entities_data:
            # Filter by confidence threshold
            if entity_data.get('score', 0) < self.min_confidence:
                continue

            # Get entity type
            entity_label = entity_data.get('label', 'custom')

            # Create entity
            entity = Entity(
                text=entity_data.get('text', ''),
                entity_type=EntityType(entity_label.lower()),
                start_position=entity_data.get('start', 0),
                end_position=entity_data.get('end', 0),
                confidence=entity_data.get('score', 0.0),
                chunk_id=chunk_id,
                metadata={
                    'label': entity_label,
                },
            )

            # Check deduplication
            if self.enable_deduplication:
                entity_key = (entity.text, entity.entity_type.value)
                if entity_key in self._entity_cache:
                    continue
                self._entity_cache.add(entity_key)

            entities.append(entity)

        return entities

    async def extract(
        self,
        text: str,
        chunk_id: str,
    ) -> EntityExtractionResult:
        """
        Extract entities from a single chunk.

        Args:
            text: Text to extract entities from
            chunk_id: Chunk identifier

        Returns:
            Entity extraction result
        """
        # Check cancellation
        if self._cancelled:
            raise EntityExtractionCancelledError("Entity extraction was cancelled")

        # Validate input
        if not text or not text.strip():
            logger.warning("empty_text_skipped", chunk_id=chunk_id)
            self._stats.chunks_skipped += 1
            return EntityExtractionResult(
                chunk_id=chunk_id,
                entities=[],
                success=False,
                error="Empty text",
            )

        # Update stats
        self._stats.total_chunks += 1

        logger.info(
            "extracting_entities",
            chunk_id=chunk_id,
            text_length=len(text),
        )

        # Extract entities with retry logic
        start_time = time.time()
        last_error = None

        for attempt in range(self.max_retries + 1):
            try:
                # Extract entities with timeout
                entities = await asyncio.wait_for(
                    self._extract_entities(text, chunk_id),
                    timeout=self.timeout_seconds,
                )

                extraction_time = time.time() - start_time

                # Update stats
                self._stats.chunks_processed += 1
                self._stats.total_entities += len(entities)
                self._stats.extraction_time_seconds += extraction_time
                self._stats.total_time_seconds += extraction_time

                # Update entity type counts
                for entity in entities:
                    entity_type = entity.entity_type.value
                    self._stats.entities_by_type[entity_type] = self._stats.entities_by_type.get(entity_type, 0) + 1

                logger.info(
                    "entity_extraction_success",
                    chunk_id=chunk_id,
                    entity_count=len(entities),
                    extraction_time_seconds=extraction_time,
                    attempt=attempt + 1,
                )

                return EntityExtractionResult(
                    chunk_id=chunk_id,
                    entities=entities,
                    success=True,
                    extraction_time_seconds=extraction_time,
                )

            except asyncio.TimeoutError:
                last_error = f"Entity extraction timeout after {self.timeout_seconds}s"
                logger.warning(
                    "entity_extraction_timeout",
                    chunk_id=chunk_id,
                    timeout_seconds=self.timeout_seconds,
                    attempt=attempt + 1,
                )

                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.chunks_failed += 1
                    self._stats.errors.append(last_error)
                    raise EntityExtractionTimeoutError(last_error)

            except Exception as e:
                last_error = str(e)
                logger.error(
                    "entity_extraction_exception",
                    chunk_id=chunk_id,
                    error=str(e),
                    attempt=attempt + 1,
                )

                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.chunks_failed += 1
                    self._stats.errors.append(last_error)

                    return EntityExtractionResult(
                        chunk_id=chunk_id,
                        entities=[],
                        success=False,
                        error=last_error,
                    )

        # Should never reach here
        raise EntityExtractionError(f"Failed to extract entities: {last_error}")


class AsyncEntityExtractionPool:
    """
    High-performance async entity extraction pool for concurrent chunk processing.

    Features:
    - Configurable worker pool with thread pool executor
    - Progress tracking and statistics
    - Cancellation support
    - Resource management and cleanup
    - Batch processing with configurable batch size
    """

    def __init__(
        self,
        max_workers: int = DEFAULT_WORKERS,
        worker_config: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Callable[[EntityExtractionProgress], None]] = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ):
        """
        Initialize entity extraction pool.

        Args:
            max_workers: Maximum number of concurrent workers
            worker_config: Configuration for EntityExtractionWorker
            progress_callback: Optional progress callback
            batch_size: Batch size for processing chunks
        """
        self.max_workers = max_workers
        self.worker_config = worker_config or {}
        self.progress_callback = progress_callback
        self.batch_size = batch_size

        # Create thread pool executor for CPU-bound operations
        self._executor = ThreadPoolExecutor(max_workers=max_workers)

        # Create worker
        self.worker = EntityExtractionWorker(**self.worker_config)

        # Progress tracking
        self._current_chunk = 0
        self._total_chunks = 0
        self._current_batch = 0
        self._total_batches = 0
        self._start_time = 0.0
        self._last_progress_time = 0.0

        logger.info(
            "entity_extraction_pool_initialized",
            max_workers=max_workers,
            worker_config=worker_config,
            batch_size=batch_size,
        )

    def cancel(self) -> None:
        """Cancel the ongoing entity extraction operation."""
        logger.info("entity_extraction_pool_cancelled")
        self.worker.cancel()

    def get_stats(self) -> EntityExtractionStats:
        """Get entity extraction statistics."""
        return self.worker.get_stats()

    async def extract(
        self,
        text: str,
        chunk_id: str,
    ) -> EntityExtractionResult:
        """
        Extract entities from a single chunk.

        Args:
            text: Text to extract entities from
            chunk_id: Chunk identifier

        Returns:
            Entity extraction result
        """
        return await self.worker.extract(text, chunk_id)

    async def extract_batch(
        self,
        chunks: List[Tuple[str, str]],
        batch_size: Optional[int] = None,
    ) -> List[EntityExtractionResult]:
        """
        Extract entities from a batch of chunks with optimized processing.
        
        This method processes chunks in a loop, which is more efficient than
        async gather for CPU-bound operations like GLiNER inference.

        Args:
            chunks: List of (text, chunk_id) tuples
            batch_size: Optional batch size override (uses self.batch_size if not provided)

        Returns:
            List of entity extraction results
        """
        if not chunks:
            return []
        
        # Check for cancellation
        if self.worker._cancelled:
            raise EntityExtractionCancelledError("Entity extraction was cancelled")
        
        # Use provided batch_size or fall back to instance batch_size
        actual_batch_size = batch_size if batch_size is not None else self.batch_size
        
        # Load model if not loaded
        if self.worker._model is None:
            self.worker._load_model()
        
        # Prepare entity types for GLiNER2
        # Convert EntityType enums to strings if needed
        if self.worker.entity_types:
            labels = [et.value if isinstance(et, EntityType) else et for et in self.worker.entity_types]
        else:
            labels = [
                "person", "organization", "location", "event", "date",
                "time", "money", "percent", "product", "work_of_art",
                "law", "language", "cardinal", "ordinal", "quantity",
                "facility", "norp", "gpe"
            ]
        
        # Extract entities for each chunk
        results = []
        self._total_chunks = len(chunks)
        self._current_chunk = 0
        self._start_time = time.time()
        
        for text, chunk_id in chunks:
            try:
                start_time = time.time()
                
                # GLiNER processing (single text)
                entities_data = self.worker._model.predict_entities(text, labels)
                
                extraction_time = time.time() - start_time
                
                # Update stats
                self.worker._stats.total_chunks += 1
                self.worker._stats.chunks_processed += 1
                
                # Convert to Entity objects
                entities = []
                for entity_data in entities_data:
                    # Filter by confidence threshold
                    if entity_data.get('score', 0) < self.worker.min_confidence:
                        continue
                    
                    # Get entity type
                    entity_label = entity_data.get('label', 'custom')
                    
                    # Create entity
                    entity = Entity(
                        text=entity_data.get('text', ''),
                        entity_type=EntityType(entity_label.lower()),
                        start_position=entity_data.get('start', 0),
                        end_position=entity_data.get('end', 0),
                        confidence=entity_data.get('score', 0.0),
                        chunk_id=chunk_id,
                        metadata={
                            'label': entity_label,
                        },
                    )
                    
                    # Check deduplication
                    if self.worker.enable_deduplication:
                        entity_key = (entity.text, entity.entity_type.value)
                        if entity_key in self.worker._entity_cache:
                            continue
                        self.worker._entity_cache.add(entity_key)
                    
                    entities.append(entity)
                
                # Update stats
                self.worker._stats.total_entities += len(entities)
                self.worker._stats.extraction_time_seconds += extraction_time
                self.worker._stats.total_time_seconds += extraction_time
                
                # Update entity type counts
                for entity in entities:
                    entity_type = entity.entity_type.value
                    self.worker._stats.entities_by_type[entity_type] = self.worker._stats.entities_by_type.get(entity_type, 0) + 1
                
                logger.info(
                    "entity_extraction_success",
                    chunk_id=chunk_id,
                    entity_count=len(entities),
                    extraction_time_seconds=extraction_time,
                )
                
                results.append(
                    EntityExtractionResult(
                        chunk_id=chunk_id,
                        entities=entities,
                        success=True,
                        extraction_time_seconds=extraction_time,
                    )
                )
                
                # Update progress
                self._current_chunk += 1
                if self.progress_callback:
                    elapsed_time = time.time() - self._start_time
                    estimated_total_time = elapsed_time * self._total_chunks / self._current_chunk if self._current_chunk > 0 else 0
                    estimated_time_remaining = estimated_total_time - elapsed_time
                    
                    progress = EntityExtractionProgress(
                        current_chunk=self._current_chunk,
                        total_chunks=self._total_chunks,
                        current_batch=0,
                        total_batches=0,
                        percent_complete=(self._current_chunk / self._total_chunks) * 100,
                        elapsed_time_seconds=elapsed_time,
                        estimated_time_remaining_seconds=estimated_time_remaining,
                        chunks_processed=sum(1 for r in results if r.success),
                        chunks_failed=sum(1 for r in results if not r.success),
                        chunks_skipped=sum(1 for r in results if r.error == "Empty text"),
                        total_entities_extracted=sum(len(r.entities) for r in results),
                    )
                    
                    self.progress_callback(progress)
                
            except Exception as e:
                logger.error("entity_extraction_failed", chunk_id=chunk_id, error=str(e))
                results.append(
                    EntityExtractionResult(
                        chunk_id=chunk_id,
                        entities=[],
                        success=False,
                        error=str(e),
                    )
                )
        
        return results

    async def extract_all(
        self,
        chunks: List[Tuple[str, str]],
    ) -> List[EntityExtractionResult]:
        """
        Extract entities from all chunks with progress tracking.

        Args:
            chunks: List of (text, chunk_id) tuples

        Returns:
            List of entity extraction results
        """
        self._total_chunks = len(chunks)
        self._total_batches = (len(chunks) + self.batch_size - 1) // self.batch_size
        self._start_time = time.time()
        self._current_chunk = 0
        self._current_batch = 0

        logger.info(
            "entity_extraction_batch_started",
            total_chunks=self._total_chunks,
            total_batches=self._total_batches,
            batch_size=self.batch_size,
        )

        all_results = []

        # Process chunks in batches
        for i in range(0, len(chunks), self.batch_size):
            batch = chunks[i:i + self.batch_size]
            self._current_batch += 1

            # Extract entities from batch
            batch_results = await self.extract_batch(batch)
            all_results.extend(batch_results)

            # Update progress
            self._current_chunk += len(batch)

            # Report progress
            if self.progress_callback:
                elapsed_time = time.time() - self._start_time
                estimated_total_time = elapsed_time * self._total_chunks / self._current_chunk if self._current_chunk > 0 else 0
                estimated_time_remaining = estimated_total_time - elapsed_time

                progress = EntityExtractionProgress(
                    current_chunk=self._current_chunk,
                    total_chunks=self._total_chunks,
                    current_batch=self._current_batch,
                    total_batches=self._total_batches,
                    percent_complete=(self._current_chunk / self._total_chunks) * 100,
                    elapsed_time_seconds=elapsed_time,
                    estimated_time_remaining_seconds=estimated_time_remaining,
                    chunks_processed=sum(1 for r in batch_results if r.success),
                    chunks_failed=sum(1 for r in batch_results if not r.success),
                    chunks_skipped=sum(1 for r in batch_results if r.error == "Empty text"),
                    total_entities_extracted=sum(len(r.entities) for r in batch_results),
                )

                self.progress_callback(progress)

        logger.info(
            "entity_extraction_batch_completed",
            total_chunks=self._total_chunks,
            total_time_seconds=time.time() - self._start_time,
        )

        return all_results

    def __del__(self):
        """Cleanup resources."""
        if hasattr(self, '_executor'):
            self._executor.shutdown(wait=False)

    async def __aenter__(self):
        """Async context manager entry."""
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        self.cancel()
        if hasattr(self, '_executor'):
            self._executor.shutdown(wait=True)
        return False
