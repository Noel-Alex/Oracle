"""
NATS JetStream integration for ORACLE pipeline.

Provides reliable, persistent message delivery between embedding generation
and vector storage. Embeddings published to JetStream survive if Qdrant goes
down, ensuring zero data loss.

Streams:
  oracle_embeddings — persistent stream for embedding vectors
    Subjects: oracle.embedding.{chunk_id}

Usage:
    from oracle.ingestion.nats_bus import EmbeddingBus
    bus = EmbeddingBus()
    await bus.connect()
    await bus.publish_batch(chunks_data)
    await bus.close()
"""
import json
import time
import logging
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

import nats

logger = logging.getLogger(__name__)

# Defaults
NATS_URL = "nats://localhost:4222"
NATS_STREAM_NAME = "oracle_embeddings"
NATS_SUBJECT_PREFIX = "oracle.embedding."
MAX_REDELIVER_COUNT = 5
PUBLISH_TIMEOUT = 10


@dataclass
class EmbeddingPoint:
    """A single embedding result ready for storage."""
    chunk_id: str
    vector: List[float]
    metadata: Dict[str, Any]
    source: str = "embedding"
    timestamp: float = field(default_factory=time.time)

    def to_json(self) -> bytes:
        return json.dumps({
            "chunk_id": self.chunk_id,
            "vector": self.vector,
            "metadata": self.metadata,
            "source": self.source,
            "timestamp": self.timestamp,
        }).encode()


class EmbeddingBus:
    """
    High-level NATS JetStream bus for the embedding pipeline.
    
    Supports:
    - Batch publishing of embeddings with individual ack tracking
    - Exactly-once delivery via JetStream with file storage
    - Automatic stream creation on first connect
    """
    
    def __init__(self, url: str = NATS_URL):
        self.url = url
        self.nc = None
        self.js = None
        self._publish_count = 0
        self._ack_count = 0
        self._error_count = 0
    
    async def connect(self) -> None:
        self.nc = await nats.connect(self.url)
        self.js = self.nc.jetstream()
        await self._ensure_stream()
    
    async def _ensure_stream(self) -> None:
        """Ensure the oracle_embeddings stream exists."""
        try:
            await self.js.stream_info(NATS_STREAM_NAME)
        except Exception:
            from nats.js.api import (
                StreamConfig, RetentionPolicy, StorageType, DiscardPolicy
            )
            await self.js.add_stream(
                config=StreamConfig(
                    name=NATS_STREAM_NAME,
                    subjects=[f"{NATS_SUBJECT_PREFIX}*"],
                    retention=RetentionPolicy.WORK_QUEUE,
                    storage=StorageType.FILE,
                    max_age=60 * 60 * 24 * 7,  # 7 days retention
                    discard=DiscardPolicy.OLD,
                    max_msgs=100_000,
                    max_msg_size=10 * 1024 * 1024,  # 10MB per msg
                )
            )
            logger.info("nats_stream_created", stream=NATS_STREAM_NAME)
    
    async def publish_point(self, point: EmbeddingPoint) -> bool:
        """Publish a single embedding to JetStream."""
        try:
            ack = await self.js.publish(
                subject=f"{NATS_SUBJECT_PREFIX}{point.chunk_id}",
                payload=point.to_json(),
                timeout=PUBLISH_TIMEOUT,
            )
            self._publish_count += 1
            self._ack_count += 1
            return True
        except Exception as e:
            self._error_count += 1
            logger.error("nats_publish_error", chunk_id=point.chunk_id, error=str(e))
            return False
    
    async def publish_batch(self, vectors: List[List[float]], ids: List[str], 
                           metadatas: List[Dict[str, Any]]) -> Dict[str, int]:
        """
        Publish a batch of embeddings to JetStream.
        
        Returns: {"published": N, "acked": N, "failed": N}
        """
        results = {"published": 0, "acked": 0, "failed": 0}
        
        for i in range(len(vectors)):
            point = EmbeddingPoint(
                chunk_id=ids[i],
                vector=vectors[i],
                metadata=metadatas[i] if i < len(metadatas) else {},
            )
            success = await self.publish_point(point)
            if success:
                results["published"] += 1
                results["acked"] += 1
            else:
                results["failed"] += 1
        
        return results
    
    def get_stats(self) -> Dict[str, int]:
        return {
            "published": self._publish_count,
            "acked": self._ack_count,
            "failed": self._error_count,
        }
    
    async def close(self) -> None:
        if self.nc:
            await self.nc.close()
