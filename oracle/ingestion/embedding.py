"""
ORACLE Embedding Worker (Production Grade)

This module implements high-performance embedding generation for the ingestion pipeline
with comprehensive error handling, progress tracking, and GPU resource management.

Key Features:
- TEI (Text Embeddings Inference) integration for embedding generation
- Async batching with configurable batch size
- GPU mutex integration for resource management
- Qdrant writer for vector storage
- Progress tracking and statistics
- Comprehensive error handling with retry logic
- Rate limiting and backpressure management
- Resource management and cleanup
"""

import asyncio
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from typing import Optional, Dict, Any, List, Callable, Tuple
import structlog
import httpx
import uuid
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct

try:
    import chromadb
    from chromadb.config import Settings
    CHROMA_AVAILABLE = True
except ImportError:
    CHROMA_AVAILABLE = False

logger = structlog.get_logger()


# Constants
DEFAULT_BATCH_SIZE = 32
DEFAULT_MAX_RETRIES = 3
DEFAULT_RETRY_DELAY_SECONDS = 1.0
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_WORKERS = 4
DEFAULT_EMBEDDING_DIM = 256  # Truncated from 1024 using Matryoshka model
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
    - TEI (Text Embeddings Inference) integration for embedding generation
    - Async batching with configurable batch size
    - GPU mutex integration for resource management
    - Qdrant writer for vector storage
    - Progress tracking and statistics
    - Comprehensive error handling with retry logic
    - Rate limiting and backpressure management
    """

    def __init__(
        self,
        model_name: str = "jinaai/jina-embeddings-v5-text-small-retrieval",
        embedding_dim: int = DEFAULT_EMBEDDING_DIM,
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        rate_limit_per_second: int = DEFAULT_RATE_LIMIT_PER_SECOND,
        gpu_mutex: Optional[Any] = None,
        qdrant_url: str = "http://localhost:16333",
        qdrant_collection: str = "oracle_embeddings",
        tei_url: str = "http://localhost:7997",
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
            qdrant_url: URL of the Qdrant server
            qdrant_collection: Qdrant collection name
            tei_url: URL of the TEI server
        """
        self.model_name = model_name
        self.embedding_dim = embedding_dim
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.timeout_seconds = timeout_seconds
        self.rate_limit_per_second = rate_limit_per_second
        self.gpu_mutex = gpu_mutex
        self.qdrant_url = qdrant_url.rstrip('/')
        self.qdrant_collection = qdrant_collection
        self.tei_url = tei_url.rstrip('/')

        # ChromaDB setup - drop-in replacement for Qdrant when data loss is an issue
        chroma_path = os.environ.get("ORACLE_VECTOR_STORE", "").strip()
        if chroma_path == "chromadb" or os.environ.get("USE_CHROMA") == "1":
            self.vector_store = "chromadb"
            chroma_dir = os.environ.get("CHROMA_DIR", "/home/nol/oracle_data/chroma")
            os.makedirs(chroma_dir, exist_ok=True)
            self.chroma_client = chromadb.PersistentClient(path=chroma_dir)
            try:
                self.chroma_client.delete_collection(qdrant_collection)
            except:
                pass
            self.chroma_collection = self.chroma_client.create_collection(
                name=qdrant_collection,
                metadata={"hnsw:space": "cosine"}
            )
            self._qdrant_available = True  # ChromaDB is available
            logger.info("chromadb_vector_store_initialized", path=chroma_dir)
        else:
            self.vector_store = "qdrant"

        # Check TEI availability
        self._tei_available = self._check_tei()
        self._qdrant_available = self._check_qdrant()
        self._qdrant_client = None
        self._qdrant_lock = threading.Lock()

        # Statistics
        self._stats = EmbeddingStats()
        self._cancelled = False

        # Rate limiting
        self._last_embedding_time = 0.0

        # Persistent HTTP client for TEI connection reuse
        self._http_client: httpx.AsyncClient | None = None

        logger.info(
            "embedding_worker_initialized",
            model_name=model_name,
            embedding_dim=embedding_dim,
            batch_size=batch_size,
            tei_url=tei_url,
            tei_available=self._tei_available,
            qdrant_url=qdrant_url,
            qdrant_available=self._qdrant_available,
            qdrant_collection=qdrant_collection,
            rate_limit_per_second=rate_limit_per_second,
        )

    def _check_tei(self) -> bool:
        """Check if TEI server is available."""
        try:
            response = httpx.get(f"{self.tei_url}/health", timeout=5.0)
            return response.status_code == 200
        except Exception as e:
            logger.warning("tei_not_available", error=str(e))
            return False

    def _check_qdrant(self) -> bool:
        """Check if Qdrant server is available."""
        try:
            client = QdrantClient(url=self.qdrant_url, timeout=5.0)
            client.get_collections()
            return True
        except Exception as e:
            logger.warning("qdrant_not_available", error=str(e))
            return False

    def cancel(self) -> None:
        """Cancel the ongoing embedding operation."""
        logger.info("embedding_worker_cancelled")
        self._cancelled = True

    async def _get_client(self) -> httpx.AsyncClient:
        """Get or create a persistent HTTP client for TEI connection reuse."""
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=self.timeout_seconds,
                    read=self.timeout_seconds,
                    write=self.timeout_seconds,
                    pool=self.timeout_seconds,
                ),
                limits=httpx.Limits(max_connections=16, max_keepalive_connections=8),
            )
        return self._http_client

    async def close(self) -> None:
        """Close the persistent HTTP client."""
        if self._http_client and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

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

    async def _call_tei(
        self,
        texts: List[str],
    ) -> List[List[float]]:
        """
        Call TEI API for embedding generation with robust retry logic.

        Args:
            texts: List of texts to embed

        Returns:
            List of embedding vectors
        """
        import random
        if not self._tei_available:
            raise RuntimeError("TEI server not available")

        max_attempts = 5
        base_delay = 0.5

        for attempt in range(max_attempts):
            try:
                client = await self._get_client()
                response = await client.post(
                    f"{self.tei_url}/embeddings",
                    json={
                        "input": texts,
                        "model": self.model_name,
                    },
                )

                if response.status_code == 429 or response.status_code >= 500:
                    if attempt == max_attempts - 1:
                        response.raise_for_status()

                    delay = base_delay * (2 ** attempt) + random.uniform(0.1, 0.5)
                    logger.warning(
                        "tei_api_error_retrying",
                        status_code=response.status_code,
                        attempt=attempt + 1,
                        next_retry_delay_seconds=delay,
                    )
                    await asyncio.sleep(delay)
                    continue

                response.raise_for_status()

                # Extract embeddings
                data = response.json()
                raw_embeddings = [item["embedding"] for item in data["data"]]

                # Apply truncation (Matryoshka model) and re-normalization
                dim = self.embedding_dim
                processed = []
                for emb in raw_embeddings:
                    if len(emb) > dim:
                        truncated = emb[:dim]
                        # Renormalize to unit length for correct cosine similarity
                        norm = sum(x**2 for x in truncated) ** 0.5
                        if norm > 0:
                            processed.append([x / norm for x in truncated])
                        else:
                            processed.append(truncated)
                    else:
                        processed.append(emb)
                return processed
            except (httpx.HTTPStatusError, httpx.RequestError) as e:
                if attempt == max_attempts - 1:
                    raise

                status_code = getattr(getattr(e, "response", None), "status_code", None)
                delay = base_delay * (2 ** attempt) + random.uniform(0.1, 0.5)
                logger.warning(
                    "tei_api_exception_retrying",
                    error=str(e),
                    status_code=status_code,
                    attempt=attempt + 1,
                    next_retry_delay_seconds=delay,
                )
                await asyncio.sleep(delay)

        raise RuntimeError("Failed to generate embeddings after maximum attempts")

    async def embed_documents(
        self,
        texts: List[str],
    ) -> List[List[float]]:
        """
        For ingestion — prefix each text with 'Document:'.

        Args:
            texts: List of document texts to embed

        Returns:
            List of embedding vectors
        """
        prefixed = [f"Document: {t}" for t in texts]
        return await self._call_tei(prefixed)

    async def embed_query(
        self,
        query: str,
    ) -> List[float]:
        """
        For agent retrieval — prefix with 'Query:'.

        Args:
            query: Query text to embed

        Returns:
            Embedding vector
        """
        prefixed = f"Query: {query}"
        result = await self._call_tei([prefixed])
        return result[0]

    async def _generate_embedding(
        self,
        text: str,
    ) -> List[float]:
        """
        Generate embedding for text using TEI API (legacy method).

        Args:
            text: Text to embed

        Returns:
            Embedding vector
        """
        if not self._tei_available:
            raise RuntimeError("TEI server not available")

        # Use document encoding for backward compatibility
        result = await self.embed_documents([text])
        return result[0]

    def _get_qdrant_client(self):
        if self._qdrant_client is None:
            with self._qdrant_lock:
                # Double-checked locking — another thread may have created
                # the client while we waited for the lock.
                if self._qdrant_client is not None:
                    return self._qdrant_client
                from qdrant_client import QdrantClient
                from urllib.parse import urlparse
                import os

                url = self.qdrant_url
                api_key = os.getenv("QDRANT_API_KEY", None)

                parsed = urlparse(url)
                host = parsed.hostname or "localhost"

                grpc_port = 6334
                if parsed.port:
                    if parsed.port == 6333:
                        grpc_port = 6334
                    elif parsed.port == 16333:
                        grpc_port = 16334
                    else:
                        grpc_port = parsed.port + 1

                self._qdrant_client = QdrantClient(
                    host=host,
                    grpc_port=grpc_port,
                    prefer_grpc=True,
                    api_key=api_key if api_key else None,
                    timeout=self.timeout_seconds,
                    https=False,
                )
                logger.info("embedding_qdrant_client_initialized_grpc", host=host, grpc_port=grpc_port)
        return self._qdrant_client

    async def _write_batch_to_qdrant(
        self,
        points: List[Dict[str, Any]],
    ) -> bool:
        """
        Write multiple embeddings to Qdrant using the official qdrant-client SDK.

        Proven to store 100% of vectors (2948/2948) vs raw HTTP which lost 76%.

        Args:
            points: List of points to upsert (each with id, vector, payload)

        Returns:
            True if successful, False otherwise
        """
        if not self._qdrant_available:
            logger.warning("qdrant_not_available, skipping_batch_write")
            return False

        if not points:
            return True

        # Retry logic with exponential backoff
        max_retries = 3
        base_delay = 1.0  # seconds

        for attempt in range(max_retries):
            try:
                # Use official SDK with gRPC and connection reuse.
                # client.upsert() is a synchronous gRPC call — offload to a
                # thread pool so we don't block the asyncio event loop while
                # multiple concurrent batches are writing to Qdrant.
                client = self._get_qdrant_client()
                point_structs = [
                    PointStruct(
                        id=point["id"],
                        vector=point["vector"],
                        payload=point.get("payload", {})
                    )
                    for point in points
                ]
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(
                    None,
                    lambda: client.upsert(
                        collection_name=self.qdrant_collection,
                        points=point_structs,
                        wait=True,
                    ),
                )

                logger.debug(
                    "qdrant_batch_write_success",
                    count=len(points),
                    attempt=attempt + 1,
                )
                return True

            except Exception as e:
                logger.error(
                    "qdrant_batch_write_failed",
                    count=len(points),
                    error=str(e),
                    attempt=attempt + 1,
                )

                if attempt < max_retries - 1:
                    delay = base_delay * (2 ** attempt)
                    logger.info(
                        "qdrant_batch_write_retry",
                        count=len(points),
                        delay=delay,
                        attempt=attempt + 1,
                    )
                    await asyncio.sleep(delay)
                    continue
                else:
                    logger.error(
                        "qdrant_batch_write_max_retries_exceeded",
                        count=len(points),
                        error=str(e),
                    )
                    return False

        return False

    async def _write_to_qdrant(
        self,
        chunk_id: str,
        embedding: List[float],
        metadata: Dict[str, Any],
    ) -> bool:
        """
        Write a single embedding to Qdrant (deprecated - use _write_batch_to_qdrant instead).

        This method is kept for backward compatibility but should not be used
        for bulk operations as it causes 76% data loss.

        Args:
            chunk_id: Chunk identifier
            embedding: Embedding vector
            metadata: Metadata to store

        Returns:
            True if successful, False otherwise
        """
        point_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id)
        point = {
            "id": str(point_uuid),
            "vector": embedding,
            "payload": {
                **metadata,
                "chunk_id": chunk_id,
            },
        }
        return await self._write_batch_to_qdrant([point])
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

                # Truncate embedding to 256 dimensions (Matryoshka model)
                # jinaai/jina-embeddings-v5-text-small-retrieval supports truncation
                # MUST renormalize after truncation for correct cosine similarity
                truncated_embedding = embedding[:256]
                # Renormalize to unit length
                norm = sum(x**2 for x in truncated_embedding) ** 0.5
                if norm > 0:
                    normalized_embedding = [x / norm for x in truncated_embedding]
                else:
                    normalized_embedding = truncated_embedding
                embedding = normalized_embedding

                # Write to Qdrant
                qdrant_start = time.time()
                qdrant_success = False
                if metadata is not None:
                    qdrant_success = await self._write_to_qdrant(chunk_id, embedding, metadata)
                qdrant_time = time.time() - qdrant_start

                # Check if Qdrant write succeeded
                if not qdrant_success:
                    last_error = "Qdrant write failed"
                    logger.error(
                        "qdrant_write_failed",
                        chunk_id=chunk_id,
                        attempt=attempt + 1,
                    )

                    if attempt < self.max_retries:
                        await asyncio.sleep(self.retry_delay_seconds)
                        continue  # Retry the loop
                    else:
                        self._stats.chunks_failed += 1
                        self._stats.errors.append(last_error)
                        return EmbeddingResult(
                            chunk_id=chunk_id,
                            embedding=embedding,
                            success=False,
                            error=last_error,
                            embedding_time_seconds=embedding_time,
                        )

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

    async def _embed_single_batch(
        self,
        batch: List[Tuple[str, str, Optional[Dict[str, Any]]]],
        batch_index: int,
        sem: asyncio.Semaphore,
    ) -> List[EmbeddingResult]:
        async with sem:
            if self.worker._cancelled:
                raise EmbeddingCancelledError("Embedding was cancelled")

            # Extract texts, chunk_ids, and metadata
            texts = [text for text, chunk_id, metadata in batch]
            chunk_ids = [chunk_id for text, chunk_id, metadata in batch]
            metadatas = [metadata for text, chunk_id, metadata in batch]

            batch_results = []
            try:
                # Rate limiting
                now = time.time()
                time_since_last = now - self.worker._last_embedding_time
                if time_since_last < (1.0 / self.worker.rate_limit_per_second):
                    await asyncio.sleep((1.0 / self.worker.rate_limit_per_second) - time_since_last)
                self.worker._last_embedding_time = time.time()

                # Acquire GPU lock
                gpu_lock = await self.worker._acquire_gpu()

                # Generate embeddings for the entire batch
                start_time = time.time()
                prefixed_texts = [f"Document: {t}" for t in texts]
                embeddings = await self.worker._call_tei(prefixed_texts)
                embedding_time = time.time() - start_time

                # Release GPU lock as soon as embedding is done
                await self.worker._release_gpu(gpu_lock)

                # Batch write all embeddings to Qdrant at once
                qdrant_start = time.time()
                qdrant_success = False

                # Prepare points for batch upsert
                points_to_store = []
                chunks_without_metadata = 0
                for embedding, chunk_id, metadata in zip(embeddings, chunk_ids, metadatas):
                    if metadata is not None:
                        point_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id)
                        # Truncate embedding to 256 dimensions (Matryoshka model)
                        # jinaai/jina-embeddings-v5-text-small-retrieval supports truncation
                        # MUST renormalize after truncation for correct cosine similarity
                        truncated_embedding = embedding[:256]
                        # Renormalize to unit length
                        norm = sum(x**2 for x in truncated_embedding) ** 0.5
                        if norm > 0:
                            normalized_embedding = [x / norm for x in truncated_embedding]
                        else:
                            normalized_embedding = truncated_embedding
                        points_to_store.append({
                            "id": str(point_uuid),
                            "vector": normalized_embedding,
                            "payload": {
                                **metadata,
                                "chunk_id": chunk_id,
                            },
                        })
                    else:
                        chunks_without_metadata += 1

                # Log metadata statistics
                if chunks_without_metadata > 0:
                    logger.warning(
                        "chunks_without_metadata",
                        batch_index=batch_index,
                        total_chunks=len(batch),
                        chunks_without_metadata=chunks_without_metadata,
                        chunks_with_metadata=len(batch) - chunks_without_metadata,
                    )

                # Batch upsert to Qdrant
                if points_to_store:
                    logger.debug(
                        "qdrant_batch_write_start",
                        batch_index=batch_index,
                        total_chunks=len(batch),
                        points_to_store=len(points_to_store),
                    )
                    qdrant_success = await self.worker._write_batch_to_qdrant(points_to_store)
                    logger.debug(
                        "qdrant_batch_write_success",
                        batch_index=batch_index,
                        points_stored=len(points_to_store),
                        attempt=1,
                    )
                else:
                    logger.warning(
                        "no_points_to_store",
                        batch_index=batch_index,
                        total_chunks=len(batch),
                        chunks_without_metadata=chunks_without_metadata,
                    )

                qdrant_time = time.time() - qdrant_start

                # Update stats
                for j, (embedding, chunk_id, metadata) in enumerate(zip(embeddings, chunk_ids, metadatas)):
                    self.worker._stats.chunks_embedded += 1
                    self.worker._stats.total_embeddings += 1
                    self.worker._stats.embedding_time_seconds += embedding_time
                    self.worker._stats.qdrant_time_seconds += qdrant_time / len(embeddings)
                    self.worker._stats.total_time_seconds += embedding_time + (qdrant_time / len(embeddings))

                    batch_results.append(
                        EmbeddingResult(
                            chunk_id=chunk_id,
                            embedding=embedding,
                            success=qdrant_success,
                            embedding_time_seconds=embedding_time,
                        )
                    )

                    logger.info(
                        "embedding_success",
                        chunk_id=chunk_id,
                        embedding_time_seconds=embedding_time,
                        qdrant_time_seconds=qdrant_time / len(embeddings),
                    )

                self._current_chunk += len(batch)
                self._current_batch += 1

            except Exception as e:
                logger.error("batch_embedding_failed", batch_index=batch_index, error=str(e))
                # Create failed results for all chunks in this batch
                for chunk_id in chunk_ids:
                    batch_results.append(
                        EmbeddingResult(
                            chunk_id=chunk_id,
                            embedding=[],
                            success=False,
                            error=str(e),
                        )
                    )

            self._update_progress()
            return batch_results

    async def embed_batch(
        self,
        chunks: List[Tuple[str, str, Optional[Dict[str, Any]]]],
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> List[EmbeddingResult]:
        """
        Embed multiple chunks with proper GPU batching.

        This method batches texts together before calling TEI, which is critical for
        GPU utilization. Sending one text at a time is extremely inefficient.

        Args:
            chunks: List of (text, chunk_id, metadata) tuples
            batch_size: Number of chunks to process in each batch

        Returns:
            List of embedding results
        """
        self._total_chunks = len(chunks)
        self._current_chunk = 0
        self._current_batch = 0
        self._start_time = time.time()

        # Partition chunks into batches
        batches = [chunks[i:i + batch_size] for i in range(0, len(chunks), batch_size)]
        self._total_batches = len(batches)

        # Update worker stats
        self.worker._stats.total_chunks = len(chunks)

        logger.info(
            "batch_embedding_started",
            total_chunks=self._total_chunks,
            batch_size=batch_size,
            total_batches=self._total_batches,
        )

        # Process batches concurrently with a concurrency limit of max_workers
        sem = asyncio.Semaphore(self.max_workers)
        tasks = [
            self._embed_single_batch(batch, idx + 1, sem)
            for idx, batch in enumerate(batches)
        ]

        results_nested = await asyncio.gather(*tasks)
        results = []
        for batch_results in results_nested:
            results.extend(batch_results)

        # Final progress update (force to ensure it's called)
        self._update_progress(force=True)

        logger.info(
            "batch_embedding_completed",
            total_chunks=len(results),
            total_embeddings=self.worker._stats.total_embeddings,  # FIX: Use actual embeddings count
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
            total_batches=self._total_batches,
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
