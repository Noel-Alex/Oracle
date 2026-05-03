"""
Comprehensive Tests for Embedding Worker (Production Grade)
"""

import asyncio
import pytest
import time
from typing import List, Tuple, Dict, Any
from unittest.mock import Mock, AsyncMock, patch, MagicMock

from oracle.ingestion.embedding import (
    EmbeddingWorker,
    AsyncEmbeddingPool,
    EmbeddingResult,
    EmbeddingProgress,
    EmbeddingStats,
    EmbeddingError,
    EmbeddingCancelledError,
    EmbeddingTimeoutError,
    EmbeddingLimitExceededError,
    QdrantError,
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WORKERS,
    DEFAULT_EMBEDDING_DIM,
    DEFAULT_RATE_LIMIT_PER_SECOND,
)


class TestEmbeddingResult:
    """Test EmbeddingResult dataclass."""
    
    def test_embedding_result_creation(self):
        """Test creating embedding result."""
        result = EmbeddingResult(
            chunk_id="chunk_1",
            embedding=[0.1, 0.2, 0.3],
            success=True,
            error=None,
            embedding_time_seconds=0.5,
        )
        
        assert result.chunk_id == "chunk_1"
        assert result.embedding == [0.1, 0.2, 0.3]
        assert result.success is True
        assert result.error is None
        assert result.embedding_time_seconds == 0.5


class TestEmbeddingProgress:
    """Test EmbeddingProgress dataclass."""
    
    def test_embedding_progress_creation(self):
        """Test creating embedding progress."""
        progress = EmbeddingProgress(
            current_chunk=5,
            total_chunks=10,
            current_batch=1,
            total_batches=2,
            percent_complete=50.0,
            elapsed_time_seconds=10.0,
            estimated_time_remaining_seconds=10.0,
            chunks_embedded=5,
            chunks_failed=0,
            chunks_skipped=0,
            total_embeddings_created=5,
        )
        
        assert progress.current_chunk == 5
        assert progress.total_chunks == 10
        assert progress.percent_complete == 50.0
        assert progress.chunks_embedded == 5


class TestEmbeddingStats:
    """Test EmbeddingStats dataclass."""
    
    def test_embedding_stats_creation(self):
        """Test creating embedding stats."""
        stats = EmbeddingStats(
            total_chunks=10,
            chunks_embedded=8,
            chunks_failed=1,
            chunks_skipped=1,
            total_embeddings=8,
            embedding_time_seconds=5.0,
            qdrant_time_seconds=2.0,
            total_time_seconds=7.0,
        )
        
        assert stats.total_chunks == 10
        assert stats.chunks_embedded == 8
        assert stats.chunks_failed == 1
        assert stats.chunks_skipped == 1
        assert stats.total_embeddings == 8
        assert stats.embedding_time_seconds == 5.0
        assert stats.qdrant_time_seconds == 2.0
        assert stats.total_time_seconds == 7.0
    
    def test_embedding_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = EmbeddingStats(
            total_chunks=10,
            chunks_embedded=8,
            chunks_failed=1,
            chunks_skipped=1,
            total_embeddings=8,
            embedding_time_seconds=5.0,
            qdrant_time_seconds=2.0,
            total_time_seconds=7.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_chunks'] == 10
        assert stats_dict['chunks_embedded'] == 8
        assert stats_dict['chunks_failed'] == 1
        assert stats_dict['chunks_skipped'] == 1
        assert stats_dict['total_embeddings'] == 8
        assert stats_dict['embedding_time_seconds'] == 5.0
        assert stats_dict['qdrant_time_seconds'] == 2.0
        assert stats_dict['total_time_seconds'] == 7.0
        assert stats_dict['throughput_chunks_per_sec'] == 8 / 7.0
        assert stats_dict['throughput_embeddings_per_sec'] == 8 / 7.0
        assert stats_dict['avg_embedding_time_seconds'] == 5.0 / 8


class TestEmbeddingWorker:
    """Test EmbeddingWorker class."""
    
    def test_worker_initialization(self):
        """Test worker initialization."""
        worker = EmbeddingWorker(
            model_name="jina-embeddings-v5-text-small",
            embedding_dim=1024,
            batch_size=32,
            max_retries=3,
            retry_delay_seconds=1.0,
            timeout_seconds=300,
            rate_limit_per_second=100,
        )
        
        assert worker.model_name == "jina-embeddings-v5-text-small"
        assert worker.embedding_dim == 1024
        assert worker.batch_size == 32
        assert worker.max_retries == 3
        assert worker.retry_delay_seconds == 1.0
        assert worker.timeout_seconds == 300
        assert worker.rate_limit_per_second == 100
    
    def test_get_stats(self):
        """Test getting embedding statistics."""
        worker = EmbeddingWorker()
        
        stats = worker.get_stats()
        
        assert isinstance(stats, EmbeddingStats)
        assert stats.total_chunks == 0
        assert stats.chunks_embedded == 0
        assert stats.chunks_failed == 0
        assert stats.chunks_skipped == 0
    
    @pytest.mark.asyncio
    async def test_embed_empty_text(self):
        """Test embedding empty text."""
        worker = EmbeddingWorker()
        
        result = await worker.embed("", "chunk_1")
        
        assert result.success is False
        assert result.error == "Empty text"
        assert result.embedding == []
    
    @pytest.mark.asyncio
    async def test_embed_whitespace_only(self):
        """Test embedding whitespace-only text."""
        worker = EmbeddingWorker()
        
        result = await worker.embed("   \n\n   ", "chunk_1")
        
        assert result.success is False
        assert result.error == "Empty text"
    
    @pytest.mark.asyncio
    async def test_embed_cancellation(self):
        """Test embedding cancellation."""
        worker = EmbeddingWorker()
        
        # Cancel before embedding
        worker.cancel()
        
        with pytest.raises(EmbeddingCancelledError):
            await worker.embed("Test text", "chunk_1")
    
    @pytest.mark.asyncio
    async def test_embed_with_mock_infinity(self):
        """Test embedding with mocked infinity-emb."""
        worker = EmbeddingWorker()
        
        # Mock the _generate_embedding method
        with patch.object(worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            result = await worker.embed("Test text", "chunk_1")
            
            assert result.success is True
            assert result.embedding == [0.1, 0.2, 0.3]
            assert result.chunk_id == "chunk_1"
    
    @pytest.mark.asyncio
    async def test_embed_with_retry(self):
        """Test embedding with retry logic."""
        worker = EmbeddingWorker(
            max_retries=2,
            retry_delay_seconds=0.01,
        )
        
        # Mock the _generate_embedding method to fail first time, then succeed
        call_count = [0]
        async def mock_generate(text):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("First failure")
            return [0.1, 0.2, 0.3]
        
        with patch.object(worker, '_generate_embedding', side_effect=mock_generate):
            result = await worker.embed("Test text", "chunk_1")
            
            assert result.success is True
            assert result.embedding == [0.1, 0.2, 0.3]
    
    @pytest.mark.asyncio
    async def test_embed_timeout(self):
        """Test embedding timeout."""
        worker = EmbeddingWorker(timeout_seconds=0.1)
        
        # Mock infinity-emb to take too long
        async def slow_generate(text):
            await asyncio.sleep(1.0)
            return [0.1, 0.2, 0.3]
        
        with patch.object(worker, '_generate_embedding', side_effect=slow_generate):
            with pytest.raises(EmbeddingTimeoutError):
                await worker.embed("Test text", "chunk_1")
    
    @pytest.mark.asyncio
    async def test_embed_updates_stats(self):
        """Test that embedding updates statistics."""
        worker = EmbeddingWorker()
        
        # Mock infinity-emb
        with patch.object(worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            await worker.embed("Test text", "chunk_1")
            
            stats = worker.get_stats()
            
            assert stats.total_chunks == 1
            assert stats.chunks_embedded == 1
            assert stats.chunks_failed == 0
            assert stats.chunks_skipped == 0
            assert stats.total_embeddings == 1


class TestAsyncEmbeddingPool:
    """Test AsyncEmbeddingPool class."""
    
    def test_pool_initialization(self):
        """Test pool initialization."""
        pool = AsyncEmbeddingPool(
            max_workers=2,
            worker_config={'batch_size': 16},
        )
        
        assert pool.max_workers == 2
        assert pool.worker_config == {'batch_size': 16}
        assert pool.worker is not None
    
    @pytest.mark.asyncio
    async def test_embed_single_chunk(self):
        """Test embedding a single chunk."""
        pool = AsyncEmbeddingPool(max_workers=2)
        
        # Mock infinity-emb
        with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            result = await pool.embed("Test text", "chunk_1")
            
            assert result.success is True
            assert result.embedding == [0.1, 0.2, 0.3]
    
    @pytest.mark.asyncio
    async def test_embed_batch(self):
        """Test embedding multiple chunks in batch."""
        pool = AsyncEmbeddingPool(max_workers=2)
        
        chunks = [
            ("Test text 1", "chunk_1", {"doc_id": "doc1"}),
            ("Test text 2", "chunk_2", {"doc_id": "doc1"}),
            ("Test text 3", "chunk_3", {"doc_id": "doc1"}),
        ]
        
        # Mock infinity-emb
        with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            results = await pool.embed_batch(chunks, batch_size=2)
            
            assert len(results) == 3
            assert all(r.success for r in results)
    
    @pytest.mark.asyncio
    async def test_embed_batch_with_progress(self):
        """Test embedding batch with progress callback."""
        progress_updates = []
        
        def callback(progress: EmbeddingProgress):
            progress_updates.append(progress)
        
        pool = AsyncEmbeddingPool(
            max_workers=2,
            progress_callback=callback,
        )
        
        # Disable throttling for testing
        pool._last_progress_time = 0
        
        chunks = [
            ("Test text 1", "chunk_1", {"doc_id": "doc1"}),
            ("Test text 2", "chunk_2", {"doc_id": "doc1"}),
            ("Test text 3", "chunk_3", {"doc_id": "doc1"}),
        ]
        
        # Mock infinity-emb
        with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            results = await pool.embed_batch(chunks, batch_size=2)
            
            assert len(results) == 3
            assert len(progress_updates) > 0
            
            # Check final progress
            final_progress = progress_updates[-1]
            assert final_progress.current_chunk == 3
            assert final_progress.total_chunks == 3
            assert final_progress.percent_complete == 100.0
    
    @pytest.mark.asyncio
    async def test_embed_batch_cancellation(self):
        """Test embedding batch cancellation."""
        pool = AsyncEmbeddingPool(max_workers=2)
        
        chunks = [
            ("Test text 1", "chunk_1", {"doc_id": "doc1"}),
            ("Test text 2", "chunk_2", {"doc_id": "doc1"}),
            ("Test text 3", "chunk_3", {"doc_id": "doc1"}),
        ]
        
        # Cancel before starting
        pool.cancel()
        
        with pytest.raises(EmbeddingCancelledError):
            await pool.embed_batch(chunks)
    
    def test_get_pool_stats(self):
        """Test getting pool statistics."""
        pool = AsyncEmbeddingPool(max_workers=2)
        
        stats = pool.get_stats()
        
        assert isinstance(stats, EmbeddingStats)
    
    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test using pool as context manager."""
        async with AsyncEmbeddingPool(max_workers=2) as pool:
            # Mock infinity-emb
            with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
                result = await pool.embed("Test text", "chunk_1")
                assert result.success is True


class TestEmbeddingEdgeCases:
    """Test embedding edge cases and error conditions."""
    
    @pytest.mark.asyncio
    async def test_very_long_text(self):
        """Test embedding very long text."""
        worker = EmbeddingWorker()
        
        # Mock infinity-emb
        with patch.object(worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            # Create very long text
            text = "This is a test. " * 10000
            
            result = await worker.embed(text, "chunk_1")
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_text_with_special_characters(self):
        """Test embedding text with special characters."""
        worker = EmbeddingWorker()
        
        # Mock infinity-emb
        with patch.object(worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            text = "Test with émojis 🎉 and spëcial çhars & symbols @#$%"
            
            result = await worker.embed(text, "chunk_1")
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_rate_limiting(self):
        """Test rate limiting."""
        worker = EmbeddingWorker(
            rate_limit_per_second=10,
        )
        
        # Mock infinity-emb
        with patch.object(worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            # Embed multiple chunks quickly
            start_time = time.time()
            for i in range(5):
                await worker.embed(f"Test text {i}", f"chunk_{i}")
            elapsed_time = time.time() - start_time
            
            # Should take at least 0.5 seconds due to rate limiting
            assert elapsed_time >= 0.4


class TestEmbeddingPerformance:
    """Test embedding performance and resource management."""
    
    @pytest.mark.asyncio
    async def test_large_batch_performance(self):
        """Test performance with large batch of chunks."""
        pool = AsyncEmbeddingPool(max_workers=4)
        
        # Create many test chunks
        chunks = []
        for i in range(50):
            chunks.append((f"Test text {i}", f"chunk_{i}", {"doc_id": "doc1"}))
        
        # Mock infinity-emb
        with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            start_time = time.time()
            results = await pool.embed_batch(chunks, batch_size=10)
            elapsed_time = time.time() - start_time
            
            assert len(results) == 50
            assert all(r.success for r in results)
            assert elapsed_time < 10.0  # Should complete in reasonable time
    
    @pytest.mark.asyncio
    async def test_memory_efficiency(self):
        """Test memory efficiency with large embeddings."""
        worker = EmbeddingWorker(embedding_dim=1024)
        
        # Mock infinity-emb
        with patch.object(worker, '_generate_embedding', return_value=[0.1] * 1024):
            result = await worker.embed("Test text", "chunk_1")
            
            assert result.success is True
            assert len(result.embedding) == 1024


class TestEmbeddingIntegration:
    """Integration tests for embedding components."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self):
        """Test full embedding pipeline."""
        pool = AsyncEmbeddingPool(
            max_workers=2,
            worker_config={
                'batch_size': 16,
                'rate_limit_per_second': 50,
            },
        )
        
        # Create test chunks
        chunks = []
        for i in range(10):
            chunks.append((
                f"This is test chunk {i} with some content.",
                f"chunk_{i}",
                {"doc_id": "doc1", "section": f"section_{i}"},
            ))
        
        # Mock infinity-emb
        with patch.object(pool.worker, '_generate_embedding', return_value=[0.1, 0.2, 0.3]):
            results = await pool.embed_batch(chunks, batch_size=5)
            
            # Check results
            assert len(results) == 10
            assert all(r.success for r in results)
            
            # Check stats
            stats = pool.get_stats()
            assert stats.total_chunks == 10
            assert stats.chunks_embedded == 10
            assert stats.chunks_failed == 0
            assert stats.chunks_skipped == 0
            assert stats.total_embeddings == 10
            assert stats.total_time_seconds > 0
            assert stats.to_dict()['throughput_chunks_per_sec'] > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
