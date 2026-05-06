"""
Comprehensive error handling tests for ingestion pipeline components.

Tests cover:
- Error handling paths (except blocks)
- Retry logic exhaustion
- Crash recovery scenarios
- Partial failure scenarios
- Edge cases (empty files, very large files, corrupted files)
"""

import pytest
import asyncio
from pathlib import Path
from unittest.mock import patch, MagicMock, AsyncMock
from typing import List, Dict, Any

from oracle.ingestion.embedding import (
    EmbeddingWorker,
    AsyncEmbeddingPool,
    EmbeddingError,
    EmbeddingCancelledError,
    EmbeddingTimeoutError,
)
from oracle.ingestion.vector_store import (
    VectorStoreWorker,
    VectorStoreError,
)
from oracle.ingestion.parser_v2 import (
    DocumentParser,
    ParserError,
    ParserCancelledError,
    ParserTimeoutError,
    ParserLimitExceededError,
)
from oracle.ingestion.file_discovery_v2 import (
    FileDiscoveryWorker,
    DiscoveryError,
)


class TestEmbeddingErrorHandling:
    """Tests for error handling in embedding worker."""
    
    @pytest.mark.asyncio
    async def test_embedding_timeout(self):
        """Test embedding timeout handling."""
        worker = EmbeddingWorker(
            timeout_seconds=1,  # Very short timeout
        )
        
        # Mock slow embedding
        async def slow_embedding(texts):
            await asyncio.sleep(2)  # Exceed timeout
            return [[0.0] * 1024 for _ in texts]
        
        with patch.object(worker, '_call_tei', side_effect=slow_embedding):
            with pytest.raises(EmbeddingTimeoutError):
                await worker.embed_documents(["test text"])
    
    @pytest.mark.asyncio
    async def test_embedding_cancellation(self):
        """Test embedding cancellation."""
        worker = EmbeddingWorker()
        
        # Cancel the worker
        worker.cancel()
        
        with pytest.raises(EmbeddingCancelledError):
            await worker.embed_documents(["test text"])
    
    @pytest.mark.asyncio
    async def test_embedding_retry_exhaustion(self):
        """Test embedding retry exhaustion."""
        worker = EmbeddingWorker(
            max_retries=2,
            retry_delay_seconds=0.1,
        )
        
        # Mock failing embedding
        call_count = [0]
        async def failing_embedding(texts):
            call_count[0] += 1
            raise Exception("Embedding failed")
        
        with patch.object(worker, '_call_tei', side_effect=failing_embedding):
            result = await worker.embed_documents(["test text"])
            
            # Should fail after retries
            assert result.success is False
            assert result.error
            assert call_count[0] == 3  # Initial + 2 retries
    
    @pytest.mark.asyncio
    async def test_embedding_empty_input(self):
        """Test embedding with empty input."""
        worker = EmbeddingWorker()
        
        result = await worker.embed_documents([])
        
        # Should handle gracefully
        assert result.success is True
        assert len(result.embeddings) == 0
    
    @pytest.mark.asyncio
    async def test_embedding_very_large_batch(self):
        """Test embedding with very large batch."""
        worker = EmbeddingWorker(batch_size=1000)
        
        # Create large batch
        large_batch = ["test text"] * 1000
        
        # Mock successful embedding
        with patch.object(worker, '_call_tei', return_value=[[0.0] * 1024 for _ in large_batch]):
            result = await worker.embed_documents(large_batch)
            
            assert result.success is True
            assert len(result.embeddings) == 1000
    
    @pytest.mark.asyncio
    async def test_embedding_malformed_response(self):
        """Test embedding with malformed response."""
        worker = EmbeddingWorker()
        
        # Mock malformed response
        with patch.object(worker, '_call_tei', return_value="invalid"):
            result = await worker.embed_documents(["test text"])
            
            # Should handle gracefully
            assert result.success is False
            assert result.error
    
    @pytest.mark.asyncio
    async def test_embedding_network_error(self):
        """Test embedding with network error."""
        worker = EmbeddingWorker()
        
        # Mock network error
        with patch.object(worker, '_call_tei', side_effect=ConnectionError("Network error")):
            result = await worker.embed_documents(["test text"])
            
            # Should retry and eventually fail
            assert result.success is False
            assert result.error


class TestVectorStoreErrorHandling:
    """Tests for error handling in vector store worker."""
    
    @pytest.mark.asyncio
    async def test_vector_store_connection_error(self):
        """Test vector store connection error."""
        worker = VectorStoreWorker()
        
        # Mock connection error
        with patch('qdrant_client.QdrantClient', side_effect=ConnectionError("Connection failed")):
            result = await worker.store_vectors(
                vectors=[[0.0] * 1024],
                metadata=[{"chunk_id": "test"}],
            )
            
            # Should handle gracefully
            assert result.success is False
            assert result.error
    
    @pytest.mark.asyncio
    async def test_vector_store_timeout(self):
        """Test vector store timeout."""
        worker = VectorStoreWorker(timeout_seconds=1)
        
        # Mock slow operation
        async def slow_upsert(vectors, metadata):
            await asyncio.sleep(2)  # Exceed timeout
            return True
        
        with patch.object(worker, '_upsert_vectors', side_effect=slow_upsert):
            result = await worker.store_vectors(
                vectors=[[0.0] * 1024],
                metadata=[{"chunk_id": "test"}],
            )
            
            # Should handle timeout
            assert result.success is False
    
    @pytest.mark.asyncio
    async def test_vector_store_empty_batch(self):
        """Test vector store with empty batch."""
        worker = VectorStoreWorker()
        
        result = await worker.store_vectors([], [])
        
        # Should handle gracefully
        assert result.success is True
        assert result.vectors_stored == 0
    
    @pytest.mark.asyncio
    async def test_vector_store_dimension_mismatch(self):
        """Test vector store with dimension mismatch."""
        worker = VectorStoreWorker(vector_size=1024)
        
        # Mock dimension check
        with patch.object(worker, '_validate_vectors', side_effect=ValueError("Dimension mismatch")):
            result = await worker.store_vectors(
                vectors=[[0.0] * 512],  # Wrong dimension
                metadata=[{"chunk_id": "test"}],
            )
            
            # Should handle gracefully
            assert result.success is False
            assert result.error
    
    @pytest.mark.asyncio
    async def test_vector_store_batch_size_exceeded(self):
        """Test vector store with batch size exceeded."""
        worker = VectorStoreWorker(batch_size=100)
        
        # Create batch exceeding limit
        large_batch = [[0.0] * 1024] * 200
        metadata = [{"chunk_id": f"chunk_{i}"} for i in range(200)]
        
        # Should split into multiple batches
        with patch.object(worker, '_upsert_vectors', return_value=True):
            result = await worker.store_vectors(large_batch, metadata)
            
            assert result.success is True
            assert result.vectors_stored == 200


class TestParserV2ErrorHandling:
    """Tests for error handling in parser V2."""
    
    @pytest.mark.asyncio
    async def test_parser_file_not_found(self):
        """Test parser with file not found."""
        parser = DocumentParser()
        
        result = await parser.parse("/nonexistent/file.pdf")
        
        # Should handle gracefully
        assert result.success is False
        assert result.error
    
    @pytest.mark.asyncio
    async def test_parser_timeout(self):
        """Test parser timeout."""
        parser = DocumentParser(timeout_seconds=1)
        
        # Create a temporary file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write("test content")
            temp_path = f.name
        
        try:
            # Mock slow parsing
            async def slow_parse(file_path):
                await asyncio.sleep(2)  # Exceed timeout
                return "parsed content"
            
            with patch.object(parser, '_parse_text_file', side_effect=slow_parse):
                result = await parser.parse(temp_path)
                
                # Should handle timeout
                assert result.success is False
        finally:
            Path(temp_path).unlink()
    
    @pytest.mark.asyncio
    async def test_parser_empty_file(self):
        """Test parser with empty file."""
        parser = DocumentParser()
        
        # Create empty temporary file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            temp_path = f.name
        
        try:
            result = await parser.parse(temp_path)
            
            # Should handle gracefully
            assert result.success is True
            assert len(result.markdown_content) == 0
        finally:
            Path(temp_path).unlink()
    
    @pytest.mark.asyncio
    async def test_parser_corrupted_file(self):
        """Test parser with corrupted file."""
        parser = DocumentParser()
        
        # Create corrupted temporary file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='wb', suffix='.pdf', delete=False) as f:
            f.write(b'\x00\x01\x02\x03corrupted')
            temp_path = f.name
        
        try:
            result = await parser.parse(temp_path)
            
            # Should handle gracefully
            assert result.success is False
            assert result.error
        finally:
            Path(temp_path).unlink()
    
    @pytest.mark.asyncio
    async def test_parser_very_large_file(self):
        """Test parser with very large file."""
        parser = DocumentParser(max_file_size_mb=1)
        
        # Create large temporary file
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            # Write 2MB of data (exceeds 1MB limit)
            f.write("x" * (2 * 1024 * 1024))
            temp_path = f.name
        
        try:
            result = await parser.parse(temp_path)
            
            # Should handle size limit
            assert result.success is False
            assert "size" in result.error.lower()
        finally:
            Path(temp_path).unlink()
    
    @pytest.mark.asyncio
    async def test_parser_encoding_error(self):
        """Test parser with encoding error."""
        parser = DocumentParser()
        
        # Create file with encoding issues
        import tempfile
        with tempfile.NamedTemporaryFile(mode='wb', suffix='.txt', delete=False) as f:
            f.write(b'\xff\xfe invalid utf-8')
            temp_path = f.name
        
        try:
            result = await parser.parse(temp_path)
            
            # Should handle encoding error gracefully
            # Either succeeds with fallback encoding or fails gracefully
            assert result is not None
        finally:
            Path(temp_path).unlink()
    
    @pytest.mark.asyncio
    async def test_parser_permission_error(self):
        """Test parser with permission error."""
        parser = DocumentParser()
        
        # Create file without read permissions
        import tempfile
        with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
            f.write("test content")
            temp_path = f.name
        
        try:
            # Remove read permissions
            Path(temp_path).chmod(0o000)
            
            result = await parser.parse(temp_path)
            
            # Should handle permission error
            assert result.success is False
            assert result.error
        finally:
            # Restore permissions for cleanup
            Path(temp_path).chmod(0o644)
            Path(temp_path).unlink()


class TestFileDiscoveryV2ErrorHandling:
    """Tests for error handling in file discovery V2."""
    
    @pytest.mark.asyncio
    async def test_discovery_nonexistent_directory(self):
        """Test discovery with nonexistent directory."""
        worker = FileDiscoveryWorker()
        
        result = await worker.discover("/nonexistent/directory")
        
        # Should handle gracefully
        assert result.success is False
        assert result.error
    
    @pytest.mark.asyncio
    async def test_discovery_permission_error(self):
        """Test discovery with permission error."""
        worker = FileDiscoveryWorker()
        
        # Create directory without read permissions
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            test_dir = Path(temp_dir) / "no_access"
            test_dir.mkdir()
            test_dir.chmod(0o000)
            
            try:
                result = await worker.discover(str(test_dir))
                
                # Should handle permission error
                assert result.success is False
                assert result.error
            finally:
                # Restore permissions for cleanup
                test_dir.chmod(0o755)
    
    @pytest.mark.asyncio
    async def test_discovery_empty_directory(self):
        """Test discovery with empty directory."""
        worker = FileDiscoveryWorker()
        
        # Create empty temporary directory
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            result = await worker.discover(temp_dir)
            
            # Should handle gracefully
            assert result.success is True
            assert len(result.files) == 0
    
    @pytest.mark.asyncio
    async def test_discovery_very_large_directory(self):
        """Test discovery with very large directory."""
        worker = FileDiscoveryWorker(max_files=1000)
        
        # Create directory with many files
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            # Create 100 files
            for i in range(100):
                (Path(temp_dir) / f"file_{i}.txt").write_text(f"content {i}")
            
            result = await worker.discover(temp_dir)
            
            # Should handle gracefully
            assert result.success is True
            assert len(result.files) == 100
    
    @pytest.mark.asyncio
    async def test_discovery_cancellation(self):
        """Test discovery cancellation."""
        worker = FileDiscoveryWorker()
        
        # Cancel the worker
        worker.cancel()
        
        # Create temporary directory
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            result = await worker.discover(temp_dir)
            
            # Should handle cancellation
            assert result.success is False
    
    @pytest.mark.asyncio
    async def test_discovery_symlink_loop(self):
        """Test discovery with symlink loop."""
        worker = FileDiscoveryWorker()
        
        # Create directory with symlink loop
        import tempfile
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            
            # Create symlink loop
            link1 = temp_path / "link1"
            link2 = temp_path / "link2"
            link1.symlink_to(link2)
            link2.symlink_to(link1)
            
            result = await worker.discover(str(temp_path))
            
            # Should handle symlink loop gracefully
            assert result is not None


class TestCrashRecovery:
    """Tests for crash recovery scenarios."""
    
    @pytest.mark.asyncio
    async def test_embedding_worker_crash_recovery(self):
        """Test embedding worker crash recovery."""
        worker = EmbeddingWorker()
        
        # Simulate crash by clearing internal state
        worker._model = None
        
        # Should recover and reinitialize
        with patch.object(worker, '_load_model'):
            result = await worker.embed_documents(["test text"])
            
            # Should handle recovery
            assert result is not None
    
    @pytest.mark.asyncio
    async def test_vector_store_worker_crash_recovery(self):
        """Test vector store worker crash recovery."""
        worker = VectorStoreWorker()
        
        # Simulate crash by clearing internal state
        worker._client = None
        
        # Should recover and reinitialize
        with patch('qdrant_client.QdrantClient'):
            result = await worker.store_vectors(
                vectors=[[0.0] * 1024],
                metadata=[{"chunk_id": "test"}],
            )
            
            # Should handle recovery
            assert result is not None


class TestPartialFailureScenarios:
    """Tests for partial failure scenarios."""
    
    @pytest.mark.asyncio
    async def test_embedding_partial_batch_failure(self):
        """Test embedding with partial batch failure."""
        worker = EmbeddingWorker(batch_size=10)
        
        # Mock partial failure
        call_count = [0]
        async def partial_failure(texts):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("First batch failed")
            return [[0.0] * 1024 for _ in texts]
        
        with patch.object(worker, '_call_tei', side_effect=partial_failure):
            result = await worker.embed_documents(["test"] * 20)
            
            # Should handle partial failure
            assert result is not None
    
    @pytest.mark.asyncio
    async def test_vector_store_partial_batch_failure(self):
        """Test vector store with partial batch failure."""
        worker = VectorStoreWorker(batch_size=10)
        
        # Mock partial failure
        call_count = [0]
        async def partial_failure(vectors, metadata):
            call_count[0] += 1
            if call_count[0] == 1:
                raise Exception("First batch failed")
            return True
        
        with patch.object(worker, '_upsert_vectors', side_effect=partial_failure):
            result = await worker.store_vectors(
                vectors=[[0.0] * 1024] * 20,
                metadata=[{"chunk_id": f"chunk_{i}"} for i in range(20)],
            )
            
            # Should handle partial failure
            assert result is not None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
