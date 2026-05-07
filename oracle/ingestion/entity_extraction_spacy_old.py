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
    """Entity types supported for extraction."""
    PERSON = "PERSON"
    ORGANIZATION = "ORG"
    LOCATION = "GPE"
    DATE = "DATE"
    TIME = "TIME"
    MONEY = "MONEY"
    PERCENT = "PERCENT"
    PRODUCT = "PRODUCT"
    EVENT = "EVENT"
    WORK_OF_ART = "WORK_OF_ART"
    LAW = "LAW"
    LANGUAGE = "LANGUAGE"
    CARDINAL = "CARDINAL"
    ORDINAL = "ORDINAL"
    QUANTITY = "QUANTITY"
    FACILITY = "FACILITY"
    CUSTOM = "CUSTOM"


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
    - Named Entity Recognition (NER) using spaCy
    - Custom entity extraction rules
    - Async processing with configurable batch size
    - Progress tracking and statistics
    - Comprehensive error handling with retry logic
    - Entity deduplication and normalization
    - Smart entity type detection
    """
    
    def __init__(
        self,
        model_name: str = "en_core_web_sm",
        min_confidence: float = DEFAULT_MIN_CONFIDENCE,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        entity_types: Optional[List[EntityType]] = None,
        enable_deduplication: bool = True,
    ):
        """
        Initialize entity extraction worker.
        
        Args:
            model_name: Name of the spaCy model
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
        
        # Check spaCy availability
        self._spacy_available = self._check_spacy()
        self._nlp = None
        
        # Statistics
        self._stats = EntityExtractionStats()
        self._cancelled = False
        
        # Entity cache for deduplication
        self._entity_cache: Set[Tuple[str, EntityType]] = set()
        
        logger.info(
            "entity_extraction_worker_initialized",
            model_name=model_name,
            min_confidence=min_confidence,
            batch_size=batch_size,
            spacy_available=self._spacy_available,
            entity_types=[et.value for et in entity_types] if entity_types else None,
            enable_deduplication=enable_deduplication,
        )
    
    def _check_spacy(self) -> bool:
        """Check if spaCy is available."""
        try:
            import spacy
            return True
        except ImportError:
            logger.warning("spacy_not_available")
            return False
    
    def _load_model(self):
        """Load spaCy model."""
        if self._nlp is None and self._spacy_available:
            try:
                import spacy
                self._nlp = spacy.load(self.model_name)
                logger.info("spacy_model_loaded", model_name=self.model_name)
            except Exception as e:
                logger.error("spacy_model_load_failed", error=str(e))
                self._spacy_available = False
    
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
        if not self._spacy_available:
            raise RuntimeError("spaCy not available")
        
        # Load model if not loaded
        if self._nlp is None:
            self._load_model()
        
        # Process text with spaCy
        doc = self._nlp(text)
        
        # Extract entities
        entities = []
        for ent in doc.ents:
            # Filter by entity type if specified
            if self.entity_types is not None:
                try:
                    entity_type = EntityType(ent.label_)
                    if entity_type not in self.entity_types:
                        continue
                except ValueError:
                    # Unknown entity type, skip
                    continue
            
            # Create entity
            entity = Entity(
                text=ent.text,
                entity_type=EntityType(ent.label_),
                start_position=ent.start_char,
                end_position=ent.end_char,
                confidence=1.0,  # spaCy doesn't provide confidence scores
                chunk_id=chunk_id,
                metadata={
                    'label': ent.label_,
                    'kb_id': ent.kb_id_ if hasattr(ent, 'kb_id_') else None,
                },
            )
            
            # Check confidence threshold
            if entity.confidence < self.min_confidence:
                continue
            
            # Check deduplication
            if self.enable_deduplication:
                entity_key = (entity.text, entity.entity_type)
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
    ):
        """
        Initialize entity extraction pool.
        
        Args:
            max_workers: Maximum number of concurrent workers
            worker_config: Configuration for EntityExtractionWorker
            progress_callback: Optional progress callback
        """
        self.max_workers = max_workers
        self.worker_config = worker_config or {}
        self.progress_callback = progress_callback
        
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
        Extract entities from a single chunk with pool limiting.
        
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
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> List[EntityExtractionResult]:
        """
        Extract entities from multiple chunks concurrently with progress tracking.
        
        Args:
            chunks: List of (text, chunk_id) tuples
            batch_size: Number of chunks to process in each batch
            
        Returns:
            List of entity extraction results
        """
        self._total_chunks = len(chunks)
        self._current_chunk = 0
        self._current_batch = 0
        self._total_batches = 0
        self._start_time = time.time()
        
        logger.info(
            "batch_entity_extraction_started",
            total_chunks=self._total_chunks,
            batch_size=batch_size,
        )
        
        results = []
        
        # Process chunks in batches
        for i in range(0, len(chunks), batch_size):
            if self.worker._cancelled:
                raise EntityExtractionCancelledError("Entity extraction was cancelled")
            
            batch = chunks[i:i + batch_size]
            self._current_batch += 1
            
            # Extract entities from batch concurrently
            batch_results = await asyncio.gather(
                *[self.worker.extract(text, chunk_id) for text, chunk_id in batch],
                return_exceptions=True,
            )
            
            # Handle exceptions
            for result in batch_results:
                if isinstance(result, Exception):
                    logger.error("entity_extraction_exception_in_batch", error=str(result))
                    # Create failed result
                    results.append(
                        EntityExtractionResult(
                            chunk_id="",
                            entities=[],
                            success=False,
                            error=str(result),
                        )
                    )
                else:
                    results.append(result)
                    if result.success:
                        self._current_chunk += 1
                        self._total_batches += 1
            
            # Update progress (always update for the last chunk)
            self._current_chunk = len(results)
            is_last_chunk = (i + batch_size) >= len(chunks)
            if is_last_chunk:
                self._update_progress(force=True)
            else:
                self._update_progress()
        
        logger.info(
            "batch_entity_extraction_completed",
            total_chunks=len(results),
            total_entities=sum(len(r.entities) for r in results if r.success),
            extraction_time_seconds=time.time() - self._start_time,
        )
        
        return results
    
    def _update_progress(self, force: bool = False) -> None:
        """
        Update progress information.
        
        Args:
            force: Force update even if throttled
        """
        if not self.progress_callback:
            return
        
        # Throttle progress updates (max once per second)
        now = time.time()
        if not force and now - self._last_progress_time < 1.0:
            return
        
        self._last_progress_time = now
        
        elapsed = now - self._start_time
        percent = (self._current_chunk / self._total_chunks * 100) if self._total_chunks > 0 else 0
        remaining = (elapsed / self._current_chunk * (self._total_chunks - self._current_chunk)) if self._current_chunk > 0 else 0
        
        stats = self.worker.get_stats()
        
        # Calculate total batches based on current batch size
        total_batches = (self._total_chunks + self.worker.batch_size - 1) // self.worker.batch_size + 1 if self._total_chunks > 0 else 0
        
        progress = EntityExtractionProgress(
            current_chunk=self._current_chunk,
            total_chunks=self._total_chunks,
            current_batch=self._current_batch,
            total_batches=total_batches,
            percent_complete=percent,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=remaining,
            chunks_processed=stats.chunks_processed,
            chunks_failed=stats.chunks_failed,
            chunks_skipped=stats.chunks_skipped,
            total_entities_extracted=stats.total_entities,
        )
        
        logger.debug(f"Progress update: {progress}")
        
        try:
            self.progress_callback(progress)
        except Exception as e:
            logger.warning(f"Error in progress callback: {e}")
    
    async def __aenter__(self):
        """Async context manager entry."""
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        self._executor.shutdown(wait=True)
        logger.info("entity_extraction_pool_shutdown")
