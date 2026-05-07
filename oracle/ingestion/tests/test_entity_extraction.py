"""
Comprehensive Tests for Entity Extraction Worker (Production Grade)
"""

import asyncio
import pytest
import time
from typing import List, Tuple
from unittest.mock import Mock, AsyncMock, patch, MagicMock

from oracle.ingestion.entity_extraction import (
    EntityExtractionWorker,
    AsyncEntityExtractionPool,
    Entity,
    EntityExtractionResult,
    EntityExtractionProgress,
    EntityExtractionStats,
    EntityExtractionError,
    EntityExtractionCancelledError,
    EntityExtractionTimeoutError,
    EntityType,
    DEFAULT_BATCH_SIZE,
    DEFAULT_MAX_RETRIES,
    DEFAULT_RETRY_DELAY_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_WORKERS,
    DEFAULT_MIN_CONFIDENCE,
)


class TestEntity:
    """Test Entity dataclass."""
    
    def test_entity_creation(self):
        """Test creating entity."""
        entity = Entity(
            text="John Doe",
            entity_type=EntityType.PERSON,
            start_position=0,
            end_position=8,
            confidence=0.95,
            chunk_id="chunk_1",
            metadata={"label": "PERSON"},
        )
        
        assert entity.text == "John Doe"
        assert entity.entity_type == EntityType.PERSON
        assert entity.start_position == 0
        assert entity.end_position == 8
        assert entity.confidence == 0.95
        assert entity.chunk_id == "chunk_1"
    
    def test_entity_to_dict(self):
        """Test converting entity to dictionary."""
        entity = Entity(
            text="John Doe",
            entity_type=EntityType.PERSON,
            start_position=0,
            end_position=8,
            confidence=0.95,
            chunk_id="chunk_1",
        )
        
        entity_dict = entity.to_dict()
        
        assert entity_dict['text'] == "John Doe"
        assert entity_dict['entity_type'] == "person"
        assert entity_dict['start_position'] == 0
        assert entity_dict['end_position'] == 8
        assert entity_dict['confidence'] == 0.95
        assert entity_dict['chunk_id'] == "chunk_1"


class TestEntityExtractionResult:
    """Test EntityExtractionResult dataclass."""
    
    def test_entity_extraction_result_creation(self):
        """Test creating entity extraction result."""
        entity = Entity(
            text="John Doe",
            entity_type=EntityType.PERSON,
            start_position=0,
            end_position=8,
            confidence=0.95,
            chunk_id="chunk_1",
        )
        
        result = EntityExtractionResult(
            chunk_id="chunk_1",
            entities=[entity],
            success=True,
            error=None,
            extraction_time_seconds=0.5,
        )
        
        assert result.chunk_id == "chunk_1"
        assert len(result.entities) == 1
        assert result.success is True
        assert result.error is None
        assert result.extraction_time_seconds == 0.5


class TestEntityExtractionProgress:
    """Test EntityExtractionProgress dataclass."""
    
    def test_entity_extraction_progress_creation(self):
        """Test creating entity extraction progress."""
        progress = EntityExtractionProgress(
            current_chunk=5,
            total_chunks=10,
            current_batch=1,
            total_batches=2,
            percent_complete=50.0,
            elapsed_time_seconds=10.0,
            estimated_time_remaining_seconds=10.0,
            chunks_processed=5,
            chunks_failed=0,
            chunks_skipped=0,
            total_entities_extracted=15,
        )
        
        assert progress.current_chunk == 5
        assert progress.total_chunks == 10
        assert progress.percent_complete == 50.0
        assert progress.chunks_processed == 5
        assert progress.total_entities_extracted == 15


class TestEntityExtractionStats:
    """Test EntityExtractionStats dataclass."""
    
    def test_entity_extraction_stats_creation(self):
        """Test creating entity extraction stats."""
        stats = EntityExtractionStats(
            total_chunks=10,
            chunks_processed=8,
            chunks_failed=1,
            chunks_skipped=1,
            total_entities=15,
            entities_by_type={"PERSON": 5, "ORG": 3},
            extraction_time_seconds=5.0,
            total_time_seconds=7.0,
        )
        
        assert stats.total_chunks == 10
        assert stats.chunks_processed == 8
        assert stats.chunks_failed == 1
        assert stats.chunks_skipped == 1
        assert stats.total_entities == 15
        assert stats.entities_by_type == {"PERSON": 5, "ORG": 3}
        assert stats.extraction_time_seconds == 5.0
        assert stats.total_time_seconds == 7.0
    
    def test_entity_extraction_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = EntityExtractionStats(
            total_chunks=10,
            chunks_processed=8,
            chunks_failed=1,
            chunks_skipped=1,
            total_entities=15,
            entities_by_type={"PERSON": 5, "ORG": 3},
            extraction_time_seconds=5.0,
            total_time_seconds=7.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_chunks'] == 10
        assert stats_dict['chunks_processed'] == 8
        assert stats_dict['chunks_failed'] == 1
        assert stats_dict['chunks_skipped'] == 1
        assert stats_dict['total_entities'] == 15
        assert stats_dict['entities_by_type'] == {"PERSON": 5, "ORG": 3}
        assert stats_dict['extraction_time_seconds'] == 5.0
        assert stats_dict['total_time_seconds'] == 7.0
        assert stats_dict['throughput_chunks_per_sec'] == 8 / 7.0
        assert stats_dict['throughput_entities_per_sec'] == 15 / 7.0
        assert stats_dict['avg_extraction_time_seconds'] == 5.0 / 8


class TestEntityExtractionWorker:
    """Test EntityExtractionWorker class."""
    
    def test_worker_initialization(self):
        """Test worker initialization."""
        worker = EntityExtractionWorker(
            model_name="gliner-base",
            min_confidence=0.5,
            batch_size=32,
            max_retries=3,
            retry_delay_seconds=1.0,
            timeout_seconds=300,
            entity_types=[EntityType.PERSON, EntityType.ORGANIZATION],
            enable_deduplication=True,
        )
        
        assert worker.model_name == "gliner-base"
        assert worker.min_confidence == 0.5
        assert worker.batch_size == 32
        assert worker.max_retries == 3
        assert worker.retry_delay_seconds == 1.0
        assert worker.timeout_seconds == 300
        assert worker.entity_types == [EntityType.PERSON, EntityType.ORGANIZATION]
        assert worker.enable_deduplication is True
    
    def test_get_stats(self):
        """Test getting entity extraction statistics."""
        worker = EntityExtractionWorker()
        
        stats = worker.get_stats()
        
        assert isinstance(stats, EntityExtractionStats)
        assert stats.total_chunks == 0
        assert stats.chunks_processed == 0
        assert stats.chunks_failed == 0
        assert stats.chunks_skipped == 0
    
    @pytest.mark.asyncio
    async def test_extract_empty_text(self):
        """Test extracting entities from empty text."""
        worker = EntityExtractionWorker()
        
        result = await worker.extract("", "chunk_1")
        
        assert result.success is False
        assert result.error == "Empty text"
        assert len(result.entities) == 0
    
    @pytest.mark.asyncio
    async def test_extract_whitespace_only(self):
        """Test extracting entities from whitespace-only text."""
        worker = EntityExtractionWorker()
        
        result = await worker.extract("   \n\n   ", "chunk_1")
        
        assert result.success is False
        assert result.error == "Empty text"
    
    @pytest.mark.asyncio
    async def test_extract_cancellation(self):
        """Test entity extraction cancellation."""
        worker = EntityExtractionWorker()
        
        # Cancel before extraction
        worker.cancel()
        
        with pytest.raises(EntityExtractionCancelledError):
            await worker.extract("Test text", "chunk_1")
    
    @pytest.mark.asyncio
    async def test_extract_with_mock_gliner(self):
        """Test entity extraction with mocked GLiNER2."""
        worker = EntityExtractionWorker()
        
        # Mock GLiNER2
        with patch.object(worker, '_extract_entities', return_value=[
            Entity(
                text="John Doe",
                entity_type=EntityType.PERSON,
                start_position=0,
                end_position=8,
                confidence=0.95,
                chunk_id="chunk_1",
            )
        ]):
            result = await worker.extract("Test text", "chunk_1")
            
            assert result.success is True
            assert len(result.entities) == 1
            assert result.entities[0].text == "John Doe"
            assert result.entities[0].entity_type == EntityType.PERSON
    
    @pytest.mark.asyncio
    async def test_extract_with_retry(self):
        """Test entity extraction with retry logic."""
        worker = EntityExtractionWorker(
            max_retries=2,
            retry_delay_seconds=0.01,
        )
        
        # Mock the _extract_entities method to fail first time, then succeed
        call_count = [0]
        async def mock_extract(text, chunk_id):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("First failure")
            return [
                Entity(
                    text="John Doe",
                    entity_type=EntityType.PERSON,
                    start_position=0,
                    end_position=8,
                    confidence=0.95,
                    chunk_id=chunk_id,
                )
            ]
        
        with patch.object(worker, '_extract_entities', side_effect=mock_extract):
            result = await worker.extract("Test text", "chunk_1")
            
            assert result.success is True
            assert len(result.entities) == 1
    
    @pytest.mark.asyncio
    async def test_extract_timeout(self):
        """Test entity extraction timeout."""
        worker = EntityExtractionWorker(timeout_seconds=0.1)
        
        # Mock GLiNER2 to take too long
        async def slow_extract(text, chunk_id):
            await asyncio.sleep(1.0)
            return []
        
        with patch.object(worker, '_extract_entities', side_effect=slow_extract):
            with pytest.raises(EntityExtractionTimeoutError):
                await worker.extract("Test text", "chunk_1")
    
    @pytest.mark.asyncio
    async def test_extract_updates_stats(self):
        """Test that entity extraction updates statistics."""
        worker = EntityExtractionWorker()
        
        # Mock GLiNER2
        with patch.object(worker, '_extract_entities', return_value=[
            Entity(
                text="John Doe",
                entity_type=EntityType.PERSON,
                start_position=0,
                end_position=8,
                confidence=0.95,
                chunk_id="chunk_1",
            )
        ]):
            await worker.extract("Test text", "chunk_1")
            
            stats = worker.get_stats()
            
            assert stats.total_chunks == 1
            assert stats.chunks_processed == 1
            assert stats.chunks_failed == 0
            assert stats.chunks_skipped == 0
            assert stats.total_entities == 1


class TestAsyncEntityExtractionPool:
    """Test AsyncEntityExtractionPool class."""
    
    def test_pool_initialization(self):
        """Test pool initialization."""
        pool = AsyncEntityExtractionPool(
            max_workers=2,
            worker_config={'batch_size': 16},
        )
        
        assert pool.max_workers == 2
        assert pool.worker_config == {'batch_size': 16}
        assert pool.worker is not None
    
    @pytest.mark.asyncio
    async def test_extract_single_chunk(self):
        """Test extracting entities from a single chunk."""
        pool = AsyncEntityExtractionPool(max_workers=2)
        
        # Mock GLiNER2
        with patch.object(pool.worker, '_extract_entities', return_value=[
            Entity(
                text="John Doe",
                entity_type=EntityType.PERSON,
                start_position=0,
                end_position=8,
                confidence=0.95,
                chunk_id="chunk_1",
            )
        ]):
            result = await pool.extract("Test text", "chunk_1")
            
            assert result.success is True
            assert len(result.entities) == 1
    
    @pytest.mark.asyncio
    async def test_extract_batch(self):
        """Test extracting entities from multiple chunks in batch."""
        pool = AsyncEntityExtractionPool(max_workers=2)
        
        chunks = [
            ("Test text 1", "chunk_1"),
            ("Test text 2", "chunk_2"),
            ("Test text 3", "chunk_3"),
        ]
        
        # Mock GLiNER2
        with patch.object(pool.worker, '_extract_entities', return_value=[
            Entity(
                text="John Doe",
                entity_type=EntityType.PERSON,
                start_position=0,
                end_position=8,
                confidence=0.95,
                chunk_id="chunk_1",
            )
        ]):
            results = await pool.extract_batch(chunks, batch_size=2)
            
            assert len(results) == 3
            assert all(r.success for r in results)
    
    @pytest.mark.asyncio
    async def test_extract_batch_with_progress(self):
        """Test extracting entities from batch with progress callback."""
        progress_updates = []
        
        def callback(progress: EntityExtractionProgress):
            progress_updates.append(progress)
        
        pool = AsyncEntityExtractionPool(
            max_workers=2,
            progress_callback=callback,
        )
        
        # Disable throttling for testing
        pool._last_progress_time = 0
        
        chunks = [
            ("Test text 1", "chunk_1"),
            ("Test text 2", "chunk_2"),
            ("Test text 3", "chunk_3"),
        ]
        
        # Mock GLiNER2
        with patch.object(pool.worker, '_extract_entities', return_value=[
            Entity(
                text="John Doe",
                entity_type=EntityType.PERSON,
                start_position=0,
                end_position=8,
                confidence=0.95,
                chunk_id="chunk_1",
            )
        ]):
            results = await pool.extract_batch(chunks, batch_size=2)
            
            assert len(results) == 3
            assert len(progress_updates) > 0
            
            # Check final progress
            final_progress = progress_updates[-1]
            assert final_progress.current_chunk == 3
            assert final_progress.total_chunks == 3
            assert final_progress.percent_complete == 100.0
    
    @pytest.mark.asyncio
    async def test_extract_batch_cancellation(self):
        """Test extracting entities from batch cancellation."""
        pool = AsyncEntityExtractionPool(max_workers=2)
        
        chunks = [
            ("Test text 1", "chunk_1"),
            ("Test text 2", "chunk_2"),
            ("Test text 3", "chunk_3"),
        ]
        
        # Cancel before starting
        pool.cancel()
        
        with pytest.raises(EntityExtractionCancelledError):
            await pool.extract_batch(chunks)
    
    def test_get_pool_stats(self):
        """Test getting pool statistics."""
        pool = AsyncEntityExtractionPool(max_workers=2)
        
        stats = pool.get_stats()
        
        assert isinstance(stats, EntityExtractionStats)
    
    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test using pool as context manager."""
        async with AsyncEntityExtractionPool(max_workers=2) as pool:
            # Mock GLiNER2
            with patch.object(pool.worker, '_extract_entities', return_value=[
                Entity(
                    text="John Doe",
                    entity_type=EntityType.PERSON,
                    start_position=0,
                    end_position=8,
                    confidence=0.95,
                    chunk_id="chunk_1",
                )
            ]):
                result = await pool.extract("Test text", "chunk_1")
                assert result.success is True


class TestEntityExtractionEdgeCases:
    """Test entity extraction edge cases and error conditions."""
    
    @pytest.mark.asyncio
    async def test_very_long_text(self):
        """Test extracting entities from very long text."""
        worker = EntityExtractionWorker()
        
        # Mock GLiNER2
        with patch.object(worker, '_extract_entities', return_value=[]):
            # Create very long text
            text = "This is a test. " * 10000
            
            result = await worker.extract(text, "chunk_1")
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_text_with_special_characters(self):
        """Test extracting entities from text with special characters."""
        worker = EntityExtractionWorker()
        
        # Mock GLiNER2
        with patch.object(worker, '_extract_entities', return_value=[]):
            text = "Test with émojis 🎉 and spëcial çhars & symbols @#$%"
            
            result = await worker.extract(text, "chunk_1")
            
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_entity_deduplication(self):
        """Test entity deduplication is enabled."""
        worker = EntityExtractionWorker(enable_deduplication=True)
        
        # Test that deduplication is enabled
        assert worker.enable_deduplication is True
        assert worker._entity_cache is not None
        
        # Test that deduplication cache is working
        entity_key = ("John Doe", EntityType.PERSON)
        worker._entity_cache.add(entity_key)
        assert entity_key in worker._entity_cache


class TestEntityExtractionPerformance:
    """Test entity extraction performance and resource management."""
    
    @pytest.mark.asyncio
    async def test_large_batch_performance(self):
        """Test performance with large batch of chunks."""
        pool = AsyncEntityExtractionPool(max_workers=4)
        
        # Create many test chunks
        chunks = []
        for i in range(50):
            chunks.append((f"Test text {i}", f"chunk_{i}"))
        
        # Mock GLiNER2
        with patch.object(pool.worker, '_extract_entities', return_value=[]):
            start_time = time.time()
            results = await pool.extract_batch(chunks, batch_size=10)
            elapsed_time = time.time() - start_time
            
            assert len(results) == 50
            assert all(r.success for r in results)
            assert elapsed_time < 10.0  # Should complete in reasonable time
    
    @pytest.mark.asyncio
    async def test_memory_efficiency(self):
        """Test memory efficiency with many entities."""
        worker = EntityExtractionWorker()
        
        # Mock GLiNER2 to return many entities
        entities = []
        for i in range(100):
            entities.append(
                Entity(
                    text=f"Entity {i}",
                    entity_type=EntityType.PERSON,
                    start_position=i * 10,
                    end_position=(i + 1) * 10,
                    confidence=0.95,
                    chunk_id="chunk_1",
                )
            )
        
        with patch.object(worker, '_extract_entities', return_value=entities):
            result = await worker.extract("Test text", "chunk_1")
            
            assert result.success is True
            assert len(result.entities) == 100


class TestEntityExtractionIntegration:
    """Integration tests for entity extraction components."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self):
        """Test full entity extraction pipeline."""
        pool = AsyncEntityExtractionPool(
            max_workers=2,
            worker_config={
                'batch_size': 16,
                'entity_types': [EntityType.PERSON, EntityType.ORGANIZATION],
                'enable_deduplication': False,  # Disable deduplication for this test
            },
        )
        
        # Create test chunks
        chunks = []
        for i in range(10):
            chunks.append((
                f"This is test chunk {i} with John Doe from Acme Corp.",
                f"chunk_{i}",
            ))
        
        # Mock GLiNER2 model to return 2 entities per chunk
        def mock_predict_entities(text, labels):
            return [
                {
                    'text': 'John Doe',
                    'label': 'person',
                    'score': 0.95,
                    'start': 0,
                    'end': 8,
                },
                {
                    'text': 'Acme Corp',
                    'label': 'organization',
                    'score': 0.95,
                    'start': 20,
                    'end': 29,
                },
            ]
        
        # Create a mock model object
        mock_model = MagicMock()
        mock_model.predict_entities = mock_predict_entities
        
        # Mock the model loading and predict_entities
        with patch.object(pool.worker, '_model', mock_model):
            results = await pool.extract_batch(chunks, batch_size=5)
            
            # Check results
            assert len(results) == 10
            assert all(r.success for r in results)
            
            # Check stats
            stats = pool.get_stats()
            assert stats.total_chunks == 10
            assert stats.chunks_processed == 10
            assert stats.chunks_failed == 0
            assert stats.chunks_skipped == 0
            assert stats.total_entities == 20  # 2 entities per chunk
            assert stats.total_time_seconds > 0
            assert stats.to_dict()['throughput_chunks_per_sec'] > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
