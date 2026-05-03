"""
ORACLE Embedding Worker (Production Grade)

This module implements high-performance embedding generation for the ingestion pipeline
with comprehensive error handling, progress tracking, and GPU resource management.

Key Features:
- infinity-emb integration for embedding generation
- Async batching with configurable batch size
- GPU mutex integration for resource management
- Qdrant writer for vector storage
- Progress tracking and statistics
- Comprehensive error handling with retry logic
- Rate limiting and backpressure management
- Resource management and cleanup
"""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import Optional, Dict, Any, List, Callable, Tuple
import structlog

logger = structlog.get_logger()


# Constants
DEFAULT_BATCH_SIZE = 32
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_DELAY_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_WORKERS = 4
DEFAULT_EMBEDDING_DIM = 1024
DEFAULT_RATE_LIMIT_PER_SECOND = 100


class EmbeddingError(Exception):
    """Base exception for embedding errors."""
    pass


class EmbeddingCancelledError(EmbeddingError):
    """Exception raised when embedding is cancelled."""
    pass


class EmbeddingTimeoutError(EmbeddingError):
    """Exception raised when embedding times out."""
    pass


class EmbeddingLimitExceededError(EmbeddingError):
    """Exception raised when embedding limits are exceeded."""
    pass


class QdrantError(EmbeddingError):
    """Exception raised when Qdrant operations fail."""
    pass


@dataclass
class EmbeddingResult:
    """Result of embedding generation."""
    chunk_id: str
    embedding: List[float]
    success: bool
    error: Optional[str] = None
    embedding_time_seconds: float = 0.0


@dataclass
class EmbeddingProgress:
    """Progress information for embedding operations."""
    current_chunk: int
    total_chunks: int
    current_batch: int
    total_batches: int
    percent_complete: float
    elapsed_time_seconds: float
    estimated_time_remaining_seconds: float
    chunks_embedded: int
    chunks_failed: int
    chunks_skipped: int
    total_embeddings_created: int


@dataclass
class EmbeddingStats:
    """Statistics for embedding operations."""
    total_chunks: int = 0
    chunks_embedded: int = 0
    chunks_failed: int = 0
    chunks_skipped: int = 0
    total_embeddings: int = 0
    embedding_time_seconds: float = 0.0
    qdrant_time_seconds: float = 0.0
    total_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert stats to dictionary."""
        return {
            'total_chunks': self.total_chunks,
            'chunks_embedded': self.chunks_embedded,
            'chunks_failed': self.chunks_failed,
            'chunks_skipped': self.chunks_skipped,
            'total_embeddings': self.total_embeddings,
            'embedding_time_seconds': self.embedding_time_seconds,
            'qdrant_time_seconds': self.qdrant_time_seconds,
            'total_time_seconds': self.total_time_seconds,
            'throughput_chunks_per_sec': self.chunks_embedded / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'throughput_embeddings_per_sec': self.total_embeddings / self.total_time_seconds if self.total_time_seconds > 0 else 0,
            'avg_embedding_time_seconds': self.embedding_time_seconds / self.chunks_embedded if self.chunks_embedded > 0 else 0,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


class EmbeddingWorker:
    """
    High-performance embedding worker with GPU resource management.
    
    Features:
    - infinity-emb integration for embedding generation
    - Async batching with configurable batch size
    - GPU mutex integration for resource management
    - Qdrant writer for vector storage
    - Progress tracking and statistics
    - Comprehensive error handling with retry logic
    - Rate limiting and backpressure management
    """
    
    def __init__(
        self,
        model_name: str = "jina-embeddings-v5-text-small",
        embedding_dim: int = DEFAULT_EMBEDDING_DIM,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        rate_limit_per_second: int = DEFAULT_RATE_LIMIT_PER_SECOND,
        gpu_mutex: Optional[Any] = None,
        qdrant_client: Optional[Any] = None,
        qdrant_collection: str = "oracle_embeddings",
    ):
        """
        Initialize embedding worker.
        
        Args:
            model_name: Name of the embedding model
            embedding_dim: Dimension of embeddings
            batch_size: Batch size for embedding generation
            max_retries: Maximum number of retry attempts
            retry_delay_seconds: Delay between retry attempts
            timeout_seconds: Timeout for embedding operations
            rate_limit_per_second: Rate limit for embedding generation
            gpu_mutex: GPU mutex for resource management
            qdrant_client: Qdrant client for vector storage
            qdrant_collection: Qdrant collection name
        """
        self.model_name = model_name
        self.embedding_dim = embedding_dim
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.timeout_seconds = timeout_seconds
        self.rate_limit_per_second = rate_limit_per_second
        self.gpu_mutex = gpu_mutex
        self.qdrant_client = qdrant_client
        self.qdrant_collection = qdrant_collection
        
        # Check infinity-emb availability
        self._infinity_available = self._check_infinity()
        self._qdrant_available = self._check_qdrant()
        
        # Statistics
        self._stats = EmbeddingStats()
        self._cancelled = False
        
        # Rate limiting
        self._last_embedding_time = 0.0
        
        logger.info(
            "embedding_worker_initialized",
            model_name=model_name,
            embedding_dim=embedding_dim,
            batch_size=batch_size,
            infinity_available=self._infinity_available,
            qdrant_available=self._qdrant_available,
            rate_limit_per_second=rate_limit_per_second,
        )
    
    def _check_infinity(self) -> bool:
        """Check if infinity-emb is available."""
        try:
            from infinity_emb import InfinityEmb
            return True
        except ImportError:
            logger.warning("infinity_emb_not_available")
            return False
    
    def _check_qdrant(self) -> bool:
        """Check if Qdrant is available."""
        try:
            if self.qdrant_client is None:
                logger.warning("qdrant_client_not_provided")
                return False
            return True
        except Exception as e:
            logger.warning("qdrant_check_failed", error=str(e))
            return False
    
    def cancel(self) -> None:
        """Cancel the ongoing embedding operation."""
        logger.info("embedding_worker_cancelled")
        self._cancelled = True
    
    def get_stats(self) -> EmbeddingStats:
        """Get embedding statistics."""
        return self._stats
    
    async def _acquire_gpu(self) -> Optional[Any]:
        """
        Acquire GPU resource.
        
        Returns:
            GPU lock or None if no GPU mutex is configured
        """
        if self.gpu_mutex is None:
            return None
        
        try:
            lock = await self.gpu_mutex.acquire("INGESTION_EMBEDDING")
            logger.debug("gpu_acquired", priority="INGESTION_EMBEDDING")
            return lock
        except Exception as e:
            logger.error("gpu_acquire_failed", error=str(e))
            return None
    
    async def _release_gpu(self, lock: Optional[Any]) -> None:
        """
        Release GPU resource.
        
        Args:
            lock: GPU lock to release
        """
        if lock is not None and self.gpu_mutex is not None:
            try:
                await self.gpu_mutex.release(lock)
                logger.debug("gpu_released")
            except Exception as e:
                logger.error("gpu_release_failed", error=str(e))
    
    async def _generate_embedding(
        self,
        text: str,
    ) -> List[float]:
        """
        Generate embedding for text.
        
        Args:
            text: Text to embed
            
        Returns:
            Embedding vector
        """
        if not self._infinity_available:
            raise RuntimeError("infinity-emb not available")
        
        # Import here to allow mocking in tests
        from infinity_emb import InfinityEmb
        
        # Create infinity-emb instance
        emb = InfinityEmb(
            model_name_or_path=self.model_name,
            embedding_dim=self.embedding_dim,
        )
        
        # Generate embedding
        embedding = emb.encode([text])[0].tolist()
        
        return embedding
    
    async def _write_to_qdrant(
        self,
        chunk_id: str,
        embedding: List[float],
        metadata: Dict[str, Any],
    ) -> bool:
        """
        Write embedding to Qdrant.
        
        Args:
            chunk_id: Chunk identifier
            embedding: Embedding vector
            metadata: Metadata to store
            
        Returns:
            True if successful, False otherwise
        """
        if not self._qdrant_available:
            logger.warning("qdrant_not_available, skipping_write")
            return False
        
        try:
            # Create point
            point = {
                "id": chunk_id,
                "vector": embedding,
                "payload": metadata,
            }
            
            # Upsert to Qdrant
            self.qdrant_client.upsert(
                collection_name=self.qdrant_collection,
                points=[point],
            )
            
            logger.debug("qdrant_write_success", chunk_id=chunk_id)
            return True
            
        except Exception as e:
            logger.error("qdrant_write_failed", chunk_id=chunk_id, error=str(e))
            return False
    
    async def embed(
        self,
        text: str,
        chunk_id: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> EmbeddingResult:
        """
        Generate embedding for a single chunk.
        
        Args:
            text: Text to embed
            chunk_id: Chunk identifier
            metadata: Optional metadata to store with embedding
            
        Returns:
            Embedding result
        """
        # Check cancellation
        if self._cancelled:
            raise EmbeddingCancelledError("Embedding was cancelled")
        
        # Validate input
        if not text or not text.strip():
            logger.warning("empty_text_skipped", chunk_id=chunk_id)
            self._stats.chunks_skipped += 1
            return EmbeddingResult(
                chunk_id=chunk_id,
                embedding=[],
                success=False,
                error="Empty text",
            )
        
        # Update stats
        self._stats.total_chunks += 1
        
        logger.info(
            "embedding_chunk",
            chunk_id=chunk_id,
            text_length=len(text),
        )
        
        # Rate limiting
        now = time.time()
        time_since_last = now - self._last_embedding_time
        if time_since_last < (1.0 / self.rate_limit_per_second):
            await asyncio.sleep((1.0 / self.rate_limit_per_second) - time_since_last)
        self._last_embedding_time = time.time()
        
        # Acquire GPU
        gpu_lock = await self._acquire_gpu()
        
        # Generate embedding with retry logic
        start_time = time.time()
        last_error = None
        
        for attempt in range(self.max_retries + 1):
            try:
                # Generate embedding with timeout
                embedding = await asyncio.wait_for(
                    self._generate_embedding(text),
                    timeout=self.timeout_seconds,
                )
                
                embedding_time = time.time() - start_time
                
                # Write to Qdrant
                qdrant_start = time.time()
                qdrant_success = False
                if metadata is not None:
                    qdrant_success = await self._write_to_qdrant(chunk_id, embedding, metadata)
                qdrant_time = time.time() - qdrant_start
                
                # Update stats
                self._stats.chunks_embedded += 1
                self._stats.total_embeddings += 1
                self._stats.embedding_time_seconds += embedding_time
                self._stats.qdrant_time_seconds += qdrant_time
                self._stats.total_time_seconds += embedding_time + qdrant_time
                
                logger.info(
                    "embedding_success",
                    chunk_id=chunk_id,
                    embedding_time_seconds=embedding_time,
                    qdrant_time_seconds=qdrant_time,
                    attempt=attempt + 1,
                )
                
                return EmbeddingResult(
                    chunk_id=chunk_id,
                    embedding=embedding,
                    success=True,
                    embedding_time_seconds=embedding_time,
                )
                
            except asyncio.TimeoutError:
                last_error = f"Embedding timeout after {self.timeout_seconds}s"
                logger.warning(
                    "embedding_timeout",
                    chunk_id=chunk_id,
                    timeout_seconds=self.timeout_seconds,
                    attempt=attempt + 1,
                )
                
                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.chunks_failed += 1
                    self._stats.errors.append(last_error)
                    raise EmbeddingTimeoutError(last_error)
                    
            except Exception as e:
                last_error = str(e)
                logger.error(
                    "embedding_exception",
                    chunk_id=chunk_id,
                    error=str(e),
                    attempt=attempt + 1,
                )
                
                if attempt < self.max_retries:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.chunks_failed += 1
                    self._stats.errors.append(last_error)
                    
                    return EmbeddingResult(
                        chunk_id=chunk_id,
                        embedding=[],
                        success=False,
                        error=last_error,
                    )
            
            finally:
                # Release GPU
                await self._release_gpu(gpu_lock)
        
        # Should never reach here
        raise EmbeddingError(f"Failed to embed chunk: {last_error}")


class AsyncEmbeddingPool:
    """
    High-performance async embedding pool for concurrent chunk embedding.
    
    Features:
    - Configurable worker pool with thread pool executor
    - Progress tracking and statistics
    - Cancellation support
    - Resource management and cleanup
    - Batch processing with rate limiting
    """
    
    def __init__(
        self,
        max_workers: int = DEFAULT_WORKERS,
        worker_config: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Callable[[EmbeddingProgress], None]] = None,
    ):
        """
        Initialize embedding pool.
        
        Args:
            max_workers: Maximum number of concurrent workers
            worker_config: Configuration for EmbeddingWorker
            progress_callback: Optional progress callback
        """
        self.max_workers = max_workers
        self.worker_config = worker_config or {}
        self.progress_callback = progress_callback
        
        # Create thread pool executor for CPU-bound operations
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        
        # Create worker
        self.worker = EmbeddingWorker(**self.worker_config)
        
        # Progress tracking
        self._current_chunk = 0
        self._total_chunks = 0
        self._current_batch = 0
        self._total_batches = 0
        self._start_time = 0.0
        self._last_progress_time = 0.0
        
        logger.info(
            "embedding_pool_initialized",
            max_workers=max_workers,
            worker_config=worker_config,
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing embedding operation."""
        logger.info("embedding_pool_cancelled")
        self.worker.cancel()
    
    def get_stats(self) -> EmbeddingStats:
        """Get embedding statistics."""
        return self.worker.get_stats()
    
    async def embed(
        self,
        text: str,
        chunk_id: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> EmbeddingResult:
        """
        Embed a single chunk with pool limiting.
        
        Args:
            text: Text to embed
            chunk_id: Chunk identifier
            metadata: Optional metadata to store
            
        Returns:
            Embedding result
        """
        return await self.worker.embed(text, chunk_id, metadata)
    
    async def embed_batch(
        self,
        chunks: List[Tuple[str, str, Optional[Dict[str, Any]]]],
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> List[EmbeddingResult]:
        """
        Embed multiple chunks concurrently with progress tracking.
        
        Args:
            chunks: List of (text, chunk_id, metadata) tuples
            batch_size: Number of chunks to process in each batch
            
        Returns:
            List of embedding results
        """
        self._total_chunks = len(chunks)
        self._current_chunk = 0
        self._current_batch = 0
        self._total_batches = 0
        self._start_time = time.time()
        
        logger.info(
            "batch_embedding_started",
            total_chunks=self._total_chunks,
            batch_size=batch_size,
        )
        
        results = []
        
        # Process chunks in batches
        for i in range(0, len(chunks), batch_size):
            if self.worker._cancelled:
                raise EmbeddingCancelledError("Embedding was cancelled")
            
            batch = chunks[i:i + batch_size]
            self._current_batch += 1
            
            # Embed batch concurrently
            batch_results = await asyncio.gather(
                *[self.worker.embed(text, chunk_id, metadata) for text, chunk_id, metadata in batch],
                return_exceptions=True,
            )
            
            # Handle exceptions
            for result in batch_results:
                if isinstance(result, Exception):
                    logger.error("embedding_exception_in_batch", error=str(result))
                    # Create failed result
                    results.append(
                        EmbeddingResult(
                            chunk_id="",
                            embedding=[],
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
            "batch_embedding_completed",
            total_chunks=len(results),
            total_embeddings=self._total_batches,
            embedding_time_seconds=time.time() - self._start_time,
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
        
        progress = EmbeddingProgress(
            current_chunk=self._current_chunk,
            total_chunks=self._total_chunks,
            current_batch=self._current_batch,
            total_batches=(len(self.worker_config.get('chunks', [])) + batch_size - 1) // batch_size + 1 if self.worker_config.get('chunks') else 0,
            percent_complete=percent,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=remaining,
            chunks_embedded=stats.chunks_embedded,
            chunks_failed=stats.chunks_failed,
            chunks_skipped=stats.chunks_skipped,
            total_embeddings_created=stats.total_embeddings,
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
        logger.info("embedding_pool_shutdown")
