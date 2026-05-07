"""
Comprehensive Tests for Vector Store Worker (Production Grade)
"""

import asyncio
import pytest
import time
from typing import List
from unittest.mock import Mock, AsyncMock, patch, MagicMock

from oracle.ingestion.vector_store import (
    VectorStoreWorker,
    AsyncVectorStorePool,
    VectorPoint,
    VectorStoreResult,
    VectorStoreProgress,
    VectorStoreStats,
    VectorStoreError,
    VectorStoreCancelledError,
    VectorStoreTimeoutError,
    QdrantConnectionError,
    CollectionNotFoundError,
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WORKERS,
    DEFAULT_VECTOR_DIM,
)


class TestVectorPoint:
    """Test VectorPoint dataclass."""
    
    def test_vector_point_creation(self):
        """Test creating vector point."""
        point = VectorPoint(
            id="point_1",
            vector=[0.1, 0.2, 0.3],
            payload={"text": "Test text", "chunk_id": "chunk_1"},
        )
        
        assert point.id == "point_1"
        assert point.vector == [0.1, 0.2, 0.3]
        assert point.payload == {"text": "Test text", "chunk_id": "chunk_1"}
    
    def test_vector_point_to_dict(self):
        """Test converting vector point to dictionary."""
        point = VectorPoint(
            id="point_1",
            vector=[0.1, 0.2, 0.3],
            payload={"text": "Test text"},
        )
        
        point_dict = point.to_dict()
        
        assert point_dict['id'] == "point_1"
        assert point_dict['vector'] == [0.1, 0.2, 0.3]
        assert point_dict['payload'] == {"text": "Test text"}


class TestVectorStoreResult:
    """Test VectorStoreResult dataclass."""
    
    def test_vector_store_result_creation(self):
        """Test creating vector store result."""
        result = VectorStoreResult(
            point_id="point_1",
            success=True,
            error=None,
            operation_time_seconds=0.5,
        )
        
        assert result.point_id == "point_1"
        assert result.success is True
        assert result.error is None
        assert result.operation_time_seconds == 0.5


class TestVectorStoreProgress:
    """Test VectorStoreProgress dataclass."""
    
    def test_vector_store_progress_creation(self):
        """Test creating vector store progress."""
        progress = VectorStoreProgress(
            current_point=5,
            total_points=10,
            current_batch=1,
            total_batches=2,
            percent_complete=50.0,
            elapsed_time_seconds=10.0,
            estimated_time_remaining_seconds=10.0,
            points_stored=5,
            points_failed=0,
            points_skipped=0,
            total_points_processed=5,
        )
        
        assert progress.current_point == 5
        assert progress.total_points == 10
        assert progress.percent_complete == 50.0
        assert progress.points_stored == 5


class TestVectorStoreStats:
    """Test VectorStoreStats dataclass."""
    
    def test_vector_store_stats_creation(self):
        """Test creating vector store stats."""
        stats = VectorStoreStats(
            total_points=10,
            points_stored=8,
            points_failed=1,
            points_skipped=1,
            storage_time_seconds=5.0,
            total_time_seconds=7.0,
        )
        
        assert stats.total_points == 10
        assert stats.points_stored == 8
        assert stats.points_failed == 1
        assert stats.points_skipped == 1
        assert stats.storage_time_seconds == 5.0
        assert stats.total_time_seconds == 7.0
    
    def test_vector_store_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = VectorStoreStats(
            total_points=10,
            points_stored=8,
            points_failed=1,
            points_skipped=1,
            storage_time_seconds=5.0,
            total_time_seconds=7.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_points'] == 10
        assert stats_dict['points_stored'] == 8
        assert stats_dict['points_failed'] == 1
        assert stats_dict['points_skipped'] == 1
        assert stats_dict['storage_time_seconds'] == 5.0
        assert stats_dict['total_time_seconds'] == 7.0
        assert stats_dict['throughput_points_per_sec'] == 8 / 7.0
        assert stats_dict['avg_storage_time_seconds'] == 5.0 / 8


class TestVectorStoreWorker:
    """Test VectorStoreWorker class."""
    
    def test_worker_initialization(self):
        """Test worker initialization."""
        worker = VectorStoreWorker(
            qdrant_url="http://localhost:6333",
            collection_name="oracle_vectors",
            vector_dim=1024,
            batch_size=100,
            max_retries=3,
            retry_delay_seconds=1.0,
            timeout_seconds=300,
            create_collection=True,
        )
        
        assert worker.qdrant_url == "http://localhost:6333"
        assert worker.collection_name == "oracle_vectors"
        assert worker.vector_dim == 1024
        assert worker.batch_size == 100
        assert worker.max_retries == 3
        assert worker.retry_delay_seconds == 1.0
        assert worker.timeout_seconds == 300
        assert worker.create_collection is True
    
    def test_get_stats(self):
        """Test getting vector store statistics."""
        worker = VectorStoreWorker()
        
        stats = worker.get_stats()
        
        assert isinstance(stats, VectorStoreStats)
        assert stats.total_points == 0
        assert stats.points_stored == 0
        assert stats.points_failed == 0
        assert stats.points_skipped == 0
    
    @pytest.mark.asyncio
    async def test_store_invalid_vector(self):
        """Test storing point with invalid vector."""
        worker = VectorStoreWorker(vector_dim=1024)
        
        point = VectorPoint(
            id="point_1",
            vector=[0.1, 0.2],  # Wrong dimension
            payload={"text": "Test text"},
        )
        
        result = await worker.store(point)
        
        assert result.success is False
        assert result.error == "Invalid vector dimension"
    
    @pytest.mark.asyncio
    async def test_store_cancellation(self):
        """Test vector store cancellation."""
        worker = VectorStoreWorker()
        
        # Cancel before storing
        worker.cancel()
        
        point = VectorPoint(
            id="point_1",
            vector=[0.1] * 1024,
            payload={"text": "Test text"},
        )
        
        with pytest.raises(VectorStoreCancelledError):
            await worker.store(point)
    
    @pytest.mark.asyncio
    async def test_store_with_mock_qdrant(self):
        """Test storing point with mocked Qdrant."""
        worker = VectorStoreWorker()
        
        # Mock the _store_point method
        with patch.object(worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test text"},
            )
            
            result = await worker.store(point)
            
            assert result.success is True
            assert result.point_id == "point_1"
    
    @pytest.mark.asyncio
    async def test_store_with_retry(self):
        """Test storing point with retry logic."""
        worker = VectorStoreWorker(
            max_retries=2,
            retry_delay_seconds=0.01,
        )
        
        # Mock the _store_point method to fail first time, then succeed
        call_count = [0]
        async def mock_store(point):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("First failure")
            return True
        
        with patch.object(worker, '_store_point', side_effect=mock_store):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test text"},
            )
            
            result = await worker.store(point)
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_store_timeout(self):
        """Test storing point timeout."""
        worker = VectorStoreWorker(timeout_seconds=0.1)
        
        # Mock Qdrant to take too long
        async def slow_store(point):
            await asyncio.sleep(1.0)
            return True
        
        with patch.object(worker, '_store_point', side_effect=slow_store):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test text"},
            )
            
            with pytest.raises(VectorStoreTimeoutError):
                await worker.store(point)
    
    @pytest.mark.asyncio
    async def test_store_updates_stats(self):
        """Test that storing point updates statistics."""
        worker = VectorStoreWorker()
        
        # Mock Qdrant
        with patch.object(worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test text"},
            )
            
            await worker.store(point)
            
            stats = worker.get_stats()
            
            assert stats.total_points == 1
            assert stats.points_stored == 1
            assert stats.points_failed == 0
            assert stats.points_skipped == 0


class TestAsyncVectorStorePool:
    """Test AsyncVectorStorePool class."""
    
    def test_pool_initialization(self):
        """Test pool initialization."""
        pool = AsyncVectorStorePool(
            max_workers=2,
            worker_config={'batch_size': 50},
        )
        
        assert pool.max_workers == 2
        assert pool.worker_config == {'batch_size': 50}
        assert pool.worker is not None
    
    @pytest.mark.asyncio
    async def test_store_single_point(self):
        """Test storing a single point."""
        pool = AsyncVectorStorePool(max_workers=2)
        
        # Mock Qdrant
        with patch.object(pool.worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test text"},
            )
            
            result = await pool.store(point)
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_store_batch(self):
        """Test storing multiple points in batch."""
        pool = AsyncVectorStorePool(max_workers=2)
        
        points = [
            VectorPoint(id=f"point_{i}", vector=[0.1] * 1024, payload={"text": f"Test text {i}"})
            for i in range(3)
        ]
        
        # Mock Qdrant
        with patch.object(pool.worker, '_store_point', return_value=True):
            results = await pool.store_batch(points, batch_size=2)
            
            assert len(results) == 3
            assert all(r.success for r in results)
    
    @pytest.mark.asyncio
    async def test_store_batch_with_progress(self):
        """Test storing batch with progress callback."""
        progress_updates = []
        
        def callback(progress: VectorStoreProgress):
            progress_updates.append(progress)
        
        pool = AsyncVectorStorePool(
            max_workers=2,
            progress_callback=callback,
        )
        
        # Disable throttling for testing
        pool._last_progress_time = 0
        
        points = [
            VectorPoint(id=f"point_{i}", vector=[0.1] * 1024, payload={"text": f"Test text {i}"})
            for i in range(3)
        ]
        
        # Mock Qdrant
        with patch.object(pool.worker, '_store_point', return_value=True):
            results = await pool.store_batch(points, batch_size=2)
            
            assert len(results) == 3
            assert len(progress_updates) > 0
            
            # Check final progress
            final_progress = progress_updates[-1]
            assert final_progress.current_point == 3
            assert final_progress.total_points == 3
            assert final_progress.percent_complete == 100.0
    
    @pytest.mark.asyncio
    async def test_store_batch_cancellation(self):
        """Test storing batch cancellation."""
        pool = AsyncVectorStorePool(max_workers=2)
        
        points = [
            VectorPoint(id=f"point_{i}", vector=[0.1] * 1024, payload={"text": f"Test text {i}"})
            for i in range(3)
        ]
        
        # Cancel before starting
        pool.cancel()
        
        with pytest.raises(VectorStoreCancelledError):
            await pool.store_batch(points)
    
    def test_get_pool_stats(self):
        """Test getting pool statistics."""
        pool = AsyncVectorStorePool(max_workers=2)
        
        stats = pool.get_stats()
        
        assert isinstance(stats, VectorStoreStats)
    
    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test using pool as context manager."""
        async with AsyncVectorStorePool(max_workers=2) as pool:
            # Mock Qdrant
            with patch.object(pool.worker, '_store_point', return_value=True):
                point = VectorPoint(
                    id="point_1",
                    vector=[0.1] * 1024,
                    payload={"text": "Test text"},
                )
                
                result = await pool.store(point)
                assert result.success is True


class TestVectorStoreEdgeCases:
    """Test vector store edge cases and error conditions."""
    
    @pytest.mark.asyncio
    async def test_very_large_vector(self):
        """Test storing point with very large vector."""
        worker = VectorStoreWorker(vector_dim=4096)
        
        # Mock Qdrant
        with patch.object(worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 4096,
                payload={"text": "Test text"},
            )
            
            result = await worker.store(point)
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_empty_payload(self):
        """Test storing point with empty payload."""
        worker = VectorStoreWorker()
        
        # Mock Qdrant
        with patch.object(worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={},
            )
            
            result = await worker.store(point)
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_special_characters_in_payload(self):
        """Test storing point with special characters in payload."""
        worker = VectorStoreWorker()
        
        # Mock Qdrant
        with patch.object(worker, '_store_point', return_value=True):
            point = VectorPoint(
                id="point_1",
                vector=[0.1] * 1024,
                payload={"text": "Test with émojis 🎉 and spëcial çhars"},
            )
            
            result = await worker.store(point)
            
            assert result.success is True


class TestVectorStorePerformance:
    """Test vector store performance and resource management."""
    
    @pytest.mark.asyncio
    async def test_large_batch_performance(self):
        """Test performance with large batch of points."""
        pool = AsyncVectorStorePool(max_workers=4)
        
        # Create many test points
        points = []
        for i in range(50):
            points.append(
                VectorPoint(
                    id=f"point_{i}",
                    vector=[0.1] * 1024,
                    payload={"text": f"Test text {i}"},
                )
            )
        
        # Mock Qdrant
        with patch.object(pool.worker, '_store_point', return_value=True):
            start_time = time.time()
            results = await pool.store_batch(points, batch_size=10)
            elapsed_time = time.time() - start_time
            
            assert len(results) == 50
            assert all(r.success for r in results)
            assert elapsed_time < 10.0  # Should complete in reasonable time
    
    @pytest.mark.asyncio
    async def test_memory_efficiency(self):
        """Test memory efficiency with many points."""
        worker = VectorStoreWorker(vector_dim=1024)
        
        # Mock Qdrant
        with patch.object(worker, '_store_point', return_value=True):
            # Store many points
            for i in range(100):
                point = VectorPoint(
                    id=f"point_{i}",
                    vector=[0.1] * 1024,
                    payload={"text": f"Test text {i}"},
                )
                
                result = await worker.store(point)
                assert result.success is True
            
            stats = worker.get_stats()
            assert stats.points_stored == 100


class TestVectorStoreIntegration:
    """Integration tests for vector store components."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self):
        """Test full vector store pipeline."""
        pool = AsyncVectorStorePool(
            max_workers=2,
            worker_config={
                'batch_size': 50,
                'vector_dim': 1024,
            },
        )
        
        # Create test points
        points = []
        for i in range(10):
            points.append(
                VectorPoint(
                    id=f"point_{i}",
                    vector=[0.1] * 1024,
                    payload={
                        "text": f"This is test chunk {i} with some content.",
                        "chunk_id": f"chunk_{i}",
                        "doc_id": "doc1",
                    },
                )
            )
        
        # Mock Qdrant
        with patch.object(pool.worker, '_store_point', return_value=True):
            results = await pool.store_batch(points, batch_size=5)
            
            # Check results
            assert len(results) == 10
            assert all(r.success for r in results)
            
            # Check stats
            stats = pool.get_stats()
            assert stats.total_points == 10
            assert stats.points_stored == 10
            assert stats.points_failed == 0
            assert stats.points_skipped == 0
            assert stats.total_time_seconds > 0
            assert stats.to_dict()['throughput_points_per_sec'] > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
