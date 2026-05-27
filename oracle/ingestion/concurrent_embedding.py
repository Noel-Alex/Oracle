"""
ORACLE Concurrent Embedding Worker (Production Grade)

This module implements high-concurrency embedding generation for the ingestion pipeline.
Key improvements over the original:
- Uses asyncio.Semaphore for parallel batch processing
- Pools Qdrant writes to reduce overhead
- 0-failure retry logic with exponential backoff
- Benchmarking integration
"""
import asyncio
import time
from typing import List, Tuple, Optional, Dict, Any
import structlog
import httpx
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct
import uuid

logger = structlog.get_logger()


class ConcurrentEmbeddingPool:
    """High-performance async embedding pool with concurrent batch processing."""

    def __init__(
        self,
        tei_url: str = "http://localhost:7997",
        qdrant_url: str = "http://localhost:16333",
        collection: str = "oracle_embeddings",
        batch_size: int = 16,
        concurrency: int = 16,
        max_retries: int = 3,
        timeout: float = 60.0,
    ):
        self.tei_url = tei_url.rstrip("/")
        self.qdrant_url = qdrant_url.rstrip("/")
        self.collection = collection
        self.batch_size = batch_size
        self.concurrency = concurrency
        self.max_retries = max_retries
        self.timeout = timeout
        self.sem = asyncio.Semaphore(concurrency)
        self._qdrant = QdrantClient(url=qdrant_url, timeout=timeout)
        self._stats = {
            "embed_total": 0,
            "embed_success": 0,
            "embed_fail": 0,
            "qdrant_total": 0,
            "qdrant_success": 0,
            "total_time": 0.0,
        }

    async def embed_and_store(
        self,
        chunks: List[Tuple[str, str, Optional[Dict[str, Any]]]],
        progress_callback=None,
    ) -> Dict[str, Any]:
        """Embed and store chunks with concurrency.

        Args:
            chunks: list of (text, chunk_id, metadata) tuples.
            progress_callback: optional callback(current, total) for progress.
        """
        total = len(chunks)
        batches = [chunks[i : i + self.batch_size] for i in range(0, total, self.batch_size)]
        self._stats["embed_total"] += total
        start = time.perf_counter()

        async def process_batch(batch: List[Tuple[str, str, Optional[Dict]]]) -> int:
            texts = [t for t, _, _ in batch]
            chunk_ids = [cid for _, cid, _ in batch]
            metadatas = [meta for _, _, meta in batch]
            # Prefix texts
            prefixed = [f"Document: {t}" for t in texts]
            # Embed
            for attempt in range(self.max_retries + 1):
                try:
                    async with httpx.AsyncClient(timeout=self.timeout) as client:
                        resp = await client.post(
                            f"{self.tei_url}/embed",
                            json={"inputs": prefixed},
                            timeout=self.timeout,
                        )
                        resp.raise_for_status()
                        embeddings = resp.json()
                except Exception as e:
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2 ** attempt))
                        continue
                    logger.error("embed_batch_failed", batch_size=len(batch), error=str(e))
                    self._stats["embed_fail"] += len(batch)
                    return 0
                break
            else:
                self._stats["embed_fail"] += len(batch)
                return 0

            # Prepare Qdrant points
            points = []
            for emb, cid, meta in zip(embeddings, chunk_ids, metadatas):
                # Truncate to 256 dims and renormalize (Matryoshka)
                truncated = emb[:256]
                norm = sum(x ** 2 for x in truncated) ** 0.5
                if norm > 0:
                    truncated = [x / norm for x in truncated]
                point_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, cid)
                payload = (meta or {}).copy()
                payload["chunk_id"] = cid
                points.append(
                    PointStruct(id=str(point_uuid), vector=truncated, payload=payload)
                )

            # Store in Qdrant
            for attempt in range(self.max_retries + 1):
                try:
                    self._qdrant.upsert(collection_name=self.collection, points=points, wait=True)
                    self._stats["qdrant_success"] += len(points)
                    break
                except Exception as e:
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2 ** attempt))
                        continue
                    logger.error("qdrant_batch_failed", batch_size=len(points), error=str(e))
            else:
                self._stats["embed_fail"] += len(batch)
                return 0

            self._stats["embed_success"] += len(batch)
            if progress_callback:
                progress_callback(self._stats["embed_success"], total)
            return len(batch)

        # Process batches concurrently with semaphore
        async def sem_task(batch):
            async with self.sem:
                return await process_batch(batch)

        results = await asyncio.gather(*[sem_task(b) for b in batches])
        elapsed = time.perf_counter() - start
        success_count = sum(results)
        self._stats["total_time"] += elapsed
        throughput = success_count / elapsed if elapsed > 0 else 0
        return {
            "total": total,
            "success": success_count,
            "failed": total - success_count,
            "elapsed": elapsed,
            "throughput": throughput,
        }

    def get_stats(self) -> Dict[str, Any]:
        return self._stats.copy()
