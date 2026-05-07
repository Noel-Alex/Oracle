"""
Comprehensive Tests for Ingestion Coordinator (Production Grade)
"""

import asyncio
import pytest
import time
from pathlib import Path
from typing import List
from unittest.mock import Mock, AsyncMock, patch, MagicMock

from oracle.ingestion.coordinator import (
    IngestionCoordinator,
    IngestionConfig,
    IngestionProgress,
    IngestionStats,
    IngestionStage,
)


class TestIngestionConfig:
    """Test IngestionConfig dataclass."""
    
    def test_config_creation(self):
        """Test creating ingestion config."""
        config = IngestionConfig(
            discovery_root="/test/path",
            discovery_patterns=["**/*.txt", "**/*.md"],
            discovery_exclude_patterns=["**/.git/**"],
            discovery_max_files=1000,
            discovery_max_depth=5,
            parsing_timeout=300,
            chunking_strategy="semantic",
            chunking_chunk_size=512,
            embedding_model="jina-embeddings-v5-text-small",
            embedding_dim=1024,
            max_workers=4,
        )
        
        assert config.discovery_root == "/test/path"
        assert len(config.discovery_patterns) == 2
        assert config.discovery_max_files == 1000
        assert config.chunking_strategy == "semantic"
        assert config.embedding_model == "jina-embeddings-v5-text-small"
        assert config.max_workers == 4


class TestIngestionProgress:
    """Test IngestionProgress dataclass."""
    
    def test_progress_creation(self):
        """Test creating ingestion progress."""
        progress = IngestionProgress(
            stage=IngestionStage.DISCOVERY,
            current_stage_progress=50.0,
            overall_progress=10.0,
            elapsed_time_seconds=10.0,
            estimated_time_remaining_seconds=90.0,
            files_discovered=100,
            files_parsed=50,
            documents_chunked=25,
            chunks_embedded=10,
            entities_extracted=5,
            vectors_stored=5,
        )
        
        assert progress.stage == IngestionStage.DISCOVERY
        assert progress.current_stage_progress == 50.0
        assert progress.overall_progress == 10.0
        assert progress.files_discovered == 100
        assert progress.files_parsed == 50
    
    def test_progress_to_dict(self):
        """Test converting progress to dictionary."""
        progress = IngestionProgress(
            stage=IngestionStage.DISCOVERY,
            current_stage_progress=50.0,
            overall_progress=10.0,
            elapsed_time_seconds=10.0,
            estimated_time_remaining_seconds=90.0,
            files_discovered=100,
            files_parsed=50,
            documents_chunked=25,
            chunks_embedded=10,
            entities_extracted=5,
            vectors_stored=5,
        )
        
        progress_dict = progress.to_dict()
        
        assert progress_dict['stage'] == "discovery"
        assert progress_dict['current_stage_progress'] == 50.0
        assert progress_dict['overall_progress'] == 10.0
        assert progress_dict['files_discovered'] == 100
        assert progress_dict['files_parsed'] == 50


class TestIngestionStats:
    """Test IngestionStats dataclass."""
    
    def test_stats_creation(self):
        """Test creating ingestion stats."""
        stats = IngestionStats(
            total_files=100,
            files_discovered=100,
            files_parsed=95,
            files_failed=5,
            documents_chunked=95,
            chunks_created=500,
            chunks_embedded=500,
            entities_extracted=1000,
            vectors_stored=500,
            discovery_time_seconds=10.0,
            parsing_time_seconds=20.0,
            chunking_time_seconds=15.0,
            embedding_time_seconds=30.0,
            entity_extraction_time_seconds=10.0,
            vector_storage_time_seconds=5.0,
            total_time_seconds=90.0,
        )
        
        assert stats.total_files == 100
        assert stats.files_discovered == 100
        assert stats.files_parsed == 95
        assert stats.files_failed == 5
        assert stats.chunks_created == 500
        assert stats.chunks_embedded == 500
    
    def test_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = IngestionStats(
            total_files=100,
            files_discovered=100,
            files_parsed=95,
            files_failed=5,
            documents_chunked=95,
            chunks_created=500,
            chunks_embedded=500,
            entities_extracted=1000,
            vectors_stored=500,
            discovery_time_seconds=10.0,
            parsing_time_seconds=20.0,
            chunking_time_seconds=15.0,
            embedding_time_seconds=30.0,
            entity_extraction_time_seconds=10.0,
            vector_storage_time_seconds=5.0,
            total_time_seconds=90.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_files'] == 100
        assert stats_dict['files_discovered'] == 100
        assert stats_dict['files_parsed'] == 95
        assert stats_dict['chunks_created'] == 500
        assert stats_dict['chunks_embedded'] == 500
        assert stats_dict['throughput_files_per_sec'] == 95 / 90.0
        assert stats_dict['throughput_chunks_per_sec'] == 500 / 90.0


class TestIngestionCoordinator:
    """Test IngestionCoordinator class."""
    
    def test_coordinator_initialization(self):
        """Test coordinator initialization."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(
                discovery_root=tmpdir,
                max_workers=2,
            )
            
            coordinator = IngestionCoordinator(config)
            
            assert coordinator.config == config
            assert coordinator._discovery_worker is not None
            assert coordinator._parser is not None
            assert coordinator._chunker is not None
            assert coordinator._embedding_worker is not None
            assert coordinator._entity_worker is not None
            assert coordinator._vector_store is not None
    
    def test_get_stats(self):
        """Test getting ingestion statistics."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            stats = coordinator.get_stats()
            
            assert isinstance(stats, IngestionStats)
            assert stats.total_files == 0
            assert stats.files_discovered == 0
            assert stats.files_parsed == 0
    
    def test_get_progress(self):
        """Test getting ingestion progress."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            progress = coordinator.get_progress()
            
            assert isinstance(progress, IngestionProgress)
            assert progress.stage == IngestionStage.DISCOVERY
            assert progress.overall_progress == 0.0
    
    def test_cancellation(self):
        """Test coordinator cancellation."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Cancel coordinator
            coordinator.cancel()
            
            assert coordinator._cancelled is True
    
    @pytest.mark.asyncio
    async def test_run_with_mock_workers(self):
        """Test running pipeline with mocked workers."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock all workers
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=[]):
                with patch.object(coordinator._parser, 'parse', return_value=None):
                    with patch.object(coordinator._chunker, 'chunk', return_value=[]):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=None):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=None):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.total_files == 0
                                    assert stats.files_discovered == 0
                                    assert stats.files_parsed == 0
    
    @pytest.mark.asyncio
    async def test_run_with_discovery(self):
        """Test running pipeline with discovery."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType

            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock discovery to return files
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
                ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )

            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=[]):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=None):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=None):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.total_files == 1
    
    @pytest.mark.asyncio
    async def test_run_with_parsing(self):
        """Test running pipeline with parsing."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock discovery and parsing
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType, DocumentMetadata, DocumentType
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=[]):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=None):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=None):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
    
    @pytest.mark.asyncio
    async def test_run_with_chunking(self):
        """Test running pipeline with chunking."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock all stages up to chunking
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType
            from oracle.ingestion.chunking import TextChunk, ChunkMetadata, ChunkingStrategy
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            mock_chunks = [
                TextChunk(
                    text="Test chunk",
                    metadata=ChunkMetadata(
                    chunk_id="chunk_1",
                    source_document="doc1",
                    chunk_index=0,
                    total_chunks=1,
                    start_position=0,
                    end_position=10,
                    chunk_size=10,
                    strategy=ChunkingStrategy.SEMANTIC,
                ),
                ),
            ]
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=mock_chunks):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=None):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=None):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
                                    assert stats.documents_chunked == 1
                                    assert stats.chunks_created == 1
    
    @pytest.mark.asyncio
    async def test_run_with_embedding(self):
        """Test running pipeline with embedding."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock all stages up to embedding
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType
            from oracle.ingestion.chunking import TextChunk, ChunkMetadata, ChunkingStrategy
            from oracle.ingestion.embedding import EmbeddingResult
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            mock_chunks = [
                TextChunk(
                    text="Test chunk",
                    metadata=ChunkMetadata(
                    chunk_id="chunk_1",
                    source_document="doc1",
                    chunk_index=0,
                    total_chunks=1,
                    start_position=0,
                    end_position=10,
                    chunk_size=10,
                    strategy=ChunkingStrategy.SEMANTIC,
                ),
                ),
            ]
            
            mock_embedding = EmbeddingResult(
                chunk_id="chunk_1",
                embedding=[0.1] * 1024,
                success=True,
            )
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=mock_chunks):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=mock_embedding):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=None):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
                                    assert stats.documents_chunked == 1
                                    assert stats.chunks_created == 1
                                    assert stats.chunks_embedded == 1
    
    @pytest.mark.asyncio
    async def test_run_with_entity_extraction(self):
        """Test running pipeline with entity extraction."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock all stages up to entity extraction
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType
            from oracle.ingestion.chunking import TextChunk, ChunkMetadata, ChunkingStrategy
            from oracle.ingestion.embedding import EmbeddingResult
            from oracle.ingestion.entity_extraction import EntityExtractionResult, Entity, EntityType
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            mock_chunks = [
                TextChunk(
                    text="Test chunk",
                    metadata=ChunkMetadata(
                    chunk_id="chunk_1",
                    source_document="doc1",
                    chunk_index=0,
                    total_chunks=1,
                    start_position=0,
                    end_position=10,
                    chunk_size=10,
                    strategy=ChunkingStrategy.SEMANTIC,
                ),
                ),
            ]
            
            mock_embedding = EmbeddingResult(
                chunk_id="chunk_1",
                embedding=[0.1] * 1024,
                success=True,
            )
            
            mock_entity_result = EntityExtractionResult(
                chunk_id="chunk_1",
                entities=[
                    Entity(
                        text="Test Entity",
                        entity_type=EntityType.PERSON,
                        start_position=0,
                        end_position=10,
                        confidence=0.95,
                        chunk_id="chunk_1",
                    ),
                ],
                success=True,
            )
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=mock_chunks):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=mock_embedding):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=mock_entity_result):
                                with patch.object(coordinator._vector_store, 'store', return_value=None):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
                                    assert stats.documents_chunked == 1
                                    assert stats.chunks_created == 1
                                    assert stats.chunks_embedded == 1
                                    assert stats.entities_extracted == 1
    
    @pytest.mark.asyncio
    async def test_run_with_vector_storage(self):
        """Test running pipeline with vector storage."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock all stages
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType
            from oracle.ingestion.chunking import TextChunk, ChunkMetadata, ChunkingStrategy
            from oracle.ingestion.embedding import EmbeddingResult
            from oracle.ingestion.entity_extraction import EntityExtractionResult, Entity, EntityType
            from oracle.ingestion.vector_store import VectorStoreResult
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            mock_chunks = [
                TextChunk(
                    text="Test chunk",
                    metadata=ChunkMetadata(
                    chunk_id="chunk_1",
                    source_document="doc1",
                    chunk_index=0,
                    total_chunks=1,
                    start_position=0,
                    end_position=10,
                    chunk_size=10,
                    strategy=ChunkingStrategy.SEMANTIC,
                ),
                ),
            ]
            
            mock_embedding = EmbeddingResult(
                chunk_id="chunk_1",
                embedding=[0.1] * 1024,
                success=True,
            )
            
            mock_entity_result = EntityExtractionResult(
                chunk_id="chunk_1",
                entities=[
                    Entity(
                        text="Test Entity",
                        entity_type=EntityType.PERSON,
                        start_position=0,
                        end_position=10,
                        confidence=0.95,
                        chunk_id="chunk_1",
                    ),
                ],
                success=True,
            )
            
            mock_vector_result = VectorStoreResult(
                point_id="chunk_1",
                success=True,
            )
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=mock_chunks):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=mock_embedding):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=mock_entity_result):
                                with patch.object(coordinator._vector_store, 'store', return_value=mock_vector_result):
                                    stats = await coordinator.run()
                                    
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
                                    assert stats.documents_chunked == 1
                                    assert stats.chunks_created == 1
                                    assert stats.chunks_embedded == 1
                                    assert stats.entities_extracted == 1
                                    assert stats.vectors_stored == 1
    
    @pytest.mark.asyncio
    async def test_run_cancellation(self):
        """Test running pipeline with cancellation."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(discovery_root=tmpdir)
            coordinator = IngestionCoordinator(config)
            
            # Mock discovery to take time and check for cancellation
            async def slow_discover():
                for i in range(10):
                    await asyncio.sleep(0.01)
                    if coordinator._cancelled:
                        raise Exception("Discovery was cancelled")
                return []
            
            with patch.object(coordinator._discovery_worker, 'discover_files', side_effect=slow_discover):
                # Cancel after a short delay
                cancel_task = asyncio.create_task(self._cancel_after_delay(coordinator, 0.05))
                
                with pytest.raises(Exception, match="cancelled"):
                    await coordinator.run()
                
                # Wait for cancel task to complete
                await cancel_task
    
    async def _cancel_after_delay(self, coordinator, delay):
        """Cancel coordinator after delay."""
        await asyncio.sleep(delay)
        coordinator.cancel()


class TestIngestionCoordinatorIntegration:
    """Integration tests for ingestion coordinator."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self):
        """Test full ingestion pipeline."""
        import tempfile
        
        with tempfile.TemporaryDirectory() as tmpdir:
            config = IngestionConfig(
                discovery_root=tmpdir,
                max_workers=2,
            )
            coordinator = IngestionCoordinator(config)
            
            # Mock all workers
            from oracle.ingestion.file_discovery_v2 import DiscoveredFile
            from oracle.ingestion.parser_v2 import ParsedDocument, DocumentMetadata, DocumentType
            from oracle.ingestion.chunking import TextChunk, ChunkMetadata, ChunkingStrategy
            from oracle.ingestion.embedding import EmbeddingResult
            from oracle.ingestion.entity_extraction import EntityExtractionResult, Entity, EntityType
            from oracle.ingestion.vector_store import VectorStoreResult
            
            mock_files = [
                DiscoveredFile(
                    path=Path(tmpdir) / "file1.txt",
                    file_type="text",
                    size=1000,
                    modified_time=time.time(),
                ),
            ]
            
            mock_document = ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=str(Path(tmpdir) / "file1.txt"),
                    file_type=DocumentType.TEXT,
                    file_size=1000,
                ),
                content="Test content",
                pages=[],
                images=[],
                tables=[],
                success=True,
            )
            
            mock_chunks = [
                TextChunk(
                    text="Test chunk",
                    metadata=ChunkMetadata(
                    chunk_id="chunk_1",
                    source_document="doc1",
                    chunk_index=0,
                    total_chunks=1,
                    start_position=0,
                    end_position=10,
                    chunk_size=10,
                    strategy=ChunkingStrategy.SEMANTIC,
                ),
                ),
            ]
            
            mock_embedding = EmbeddingResult(
                chunk_id="chunk_1",
                embedding=[0.1] * 1024,
                success=True,
            )
            
            mock_entity_result = EntityExtractionResult(
                chunk_id="chunk_1",
                entities=[
                    Entity(
                        text="Test Entity",
                        entity_type=EntityType.PERSON,
                        start_position=0,
                        end_position=10,
                        confidence=0.95,
                        chunk_id="chunk_1",
                    ),
                ],
                success=True,
            )
            
            mock_vector_result = VectorStoreResult(
                point_id="chunk_1",
                success=True,
            )
            
            with patch.object(coordinator._discovery_worker, 'discover_files', return_value=mock_files):
                with patch.object(coordinator._parser, 'parse', return_value=mock_document):
                    with patch.object(coordinator._chunker, 'chunk', return_value=mock_chunks):
                        with patch.object(coordinator._embedding_worker, 'embed', return_value=mock_embedding):
                            with patch.object(coordinator._entity_worker, 'extract', return_value=mock_entity_result):
                                with patch.object(coordinator._vector_store, 'store', return_value=mock_vector_result):
                                    stats = await coordinator.run()
                                    
                                    # Check all stages completed
                                    assert stats.files_discovered == 1
                                    assert stats.files_parsed == 1
                                    assert stats.documents_chunked == 1
                                    assert stats.chunks_created == 1
                                    assert stats.chunks_embedded == 1
                                    assert stats.entities_extracted == 1
                                    assert stats.vectors_stored == 1
                                    assert stats.total_time_seconds > 0
                                    
                                    # Check stage progression
                                    assert coordinator._stage == IngestionStage.COMPLETED


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
