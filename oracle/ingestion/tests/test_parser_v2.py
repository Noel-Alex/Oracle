"""
Comprehensive Tests for Document Parser V2 (Production Grade)
"""

import asyncio
import pytest
import time
from pathlib import Path
import tempfile
import shutil
from unittest.mock import Mock, patch, MagicMock
from typing import List

from oracle.ingestion.parser_v2 import (
    DocumentParser,
    AsyncParserPool,
    DocumentType,
    DocumentMetadata,
    ParsedDocument,
    ExtractedImage,
    ExtractedTable,
    ParserProgress,
    ParserStats,
    ParserError,
    ParserCancelledError,
    ParserTimeoutError,
    ParserLimitExceededError,
    DEFAULT_MAX_WORKERS,
    DEFAULT_MAX_FILE_SIZE_MB,
    DEFAULT_MAX_PAGES,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_RETRY_ATTEMPTS,
    DEFAULT_RETRY_DELAY_SECONDS,
)


@pytest.fixture
def temp_corpus():
    """Create temporary corpus with test files."""
    temp_dir = tempfile.mkdtemp()
    corpus_path = Path(temp_dir)
    
    # Create test files
    (corpus_path / "test.txt").write_text("Test content\nLine 2\nLine 3", encoding='utf-8')
    (corpus_path / "test.md").write_text("# Test Markdown\n\nContent here", encoding='utf-8')
    (corpus_path / "test.json").write_text('{"key": "value"}', encoding='utf-8')
    
    # Create subdirectory
    subdir = corpus_path / "subdir"
    subdir.mkdir()
    (subdir / "nested.txt").write_text("Nested content", encoding='utf-8')
    
    yield corpus_path
    
    # Cleanup
    shutil.rmtree(temp_dir)


@pytest.fixture
def parser():
    """Create a document parser instance."""
    return DocumentParser(
        use_fallback=True,
        max_file_size_mb=10,
        max_pages=100,
        timeout_seconds=30,
        retry_attempts=2,
        retry_delay_seconds=0.1,
    )


@pytest.fixture
def parser_pool():
    """Create a parser pool instance."""
    return AsyncParserPool(
        max_workers=2,
        parser_config={
            'use_fallback': True,
            'max_file_size_mb': 10,
            'max_pages': 100,
            'timeout_seconds': 30,
            'retry_attempts': 2,
            'retry_delay_seconds': 0.1,
        },
    )


class TestDocumentType:
    """Test DocumentType enum."""
    
    def test_document_type_values(self):
        """Test document type values."""
        assert DocumentType.PDF.value == "pdf"
        assert DocumentType.DOCX.value == "docx"
        assert DocumentType.TEXT.value == "text"
        assert DocumentType.IMAGE.value == "image"
        assert DocumentType.VIDEO.value == "video"
        assert DocumentType.AUDIO.value == "audio"
        assert DocumentType.UNKNOWN.value == "unknown"


class TestDocumentMetadata:
    """Test DocumentMetadata dataclass."""
    
    def test_document_metadata_creation(self):
        """Test creating document metadata."""
        metadata = DocumentMetadata(
            file_path="/path/to/file.pdf",
            file_type=DocumentType.PDF,
            file_size=1024,
            page_count=10,
            title="Test Document",
            author="Test Author",
        )
        
        assert metadata.file_path == "/path/to/file.pdf"
        assert metadata.file_type == DocumentType.PDF
        assert metadata.file_size == 1024
        assert metadata.page_count == 10
        assert metadata.title == "Test Document"
        assert metadata.author == "Test Author"


class TestParsedDocument:
    """Test ParsedDocument dataclass."""
    
    def test_parsed_document_creation(self):
        """Test creating parsed document."""
        metadata = DocumentMetadata(
            file_path="/path/to/file.pdf",
            file_type=DocumentType.PDF,
            file_size=1024,
        )
        
        document = ParsedDocument(
            metadata=metadata,
            content="Test content",
            pages=["Page 1", "Page 2"],
            images=[],
            tables=[],
            success=True,
        )
        
        assert document.metadata == metadata
        assert document.content == "Test content"
        assert len(document.pages) == 2
        assert document.success is True
        assert document.error is None


class TestParserStats:
    """Test ParserStats dataclass."""
    
    def test_parser_stats_creation(self):
        """Test creating parser stats."""
        stats = ParserStats(
            total_files=10,
            files_parsed=8,
            files_failed=1,
            files_skipped=1,
        )
        
        assert stats.total_files == 10
        assert stats.files_parsed == 8
        assert stats.files_failed == 1
        assert stats.files_skipped == 1
    
    def test_parser_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = ParserStats(
            total_files=10,
            files_parsed=8,
            files_failed=1,
            files_skipped=1,
            total_pages=100,
            total_size_bytes=1024000,
            parse_time_seconds=10.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_files'] == 10
        assert stats_dict['files_parsed'] == 8
        assert stats_dict['files_failed'] == 1
        assert stats_dict['files_skipped'] == 1
        assert stats_dict['total_pages'] == 100
        assert stats_dict['total_size_bytes'] == 1024000
        assert stats_dict['parse_time_seconds'] == 10.0
        assert stats_dict['throughput_files_per_sec'] == 0.8
        assert stats_dict['throughput_pages_per_sec'] == 10.0


class TestDocumentParser:
    """Test DocumentParser class."""
    
    def test_parser_initialization(self):
        """Test parser initialization."""
        parser = DocumentParser(
            use_fallback=True,
            max_file_size_mb=10,
            max_pages=100,
            timeout_seconds=30,
            retry_attempts=2,
            retry_delay_seconds=0.1,
        )
        
        assert parser.use_fallback is True
        assert parser.max_file_size_bytes == 10 * 1024 * 1024
        assert parser.max_pages == 100
        assert parser.timeout_seconds == 30
        assert parser.retry_attempts == 2
        assert parser.retry_delay_seconds == 0.1
    
    def test_detect_document_type(self, temp_corpus):
        """Test document type detection."""
        parser = DocumentParser()
        
        # Test various file types
        assert parser.detect_document_type(str(temp_corpus / "test.txt")) == DocumentType.TEXT
        assert parser.detect_document_type(str(temp_corpus / "test.md")) == DocumentType.TEXT
        assert parser.detect_document_type(str(temp_corpus / "test.json")) == DocumentType.TEXT
        assert parser.detect_document_type("test.pdf") == DocumentType.PDF
        assert parser.detect_document_type("test.docx") == DocumentType.DOCX
        assert parser.detect_document_type("test.png") == DocumentType.IMAGE
        assert parser.detect_document_type("test.mp4") == DocumentType.VIDEO
        assert parser.detect_document_type("test.mp3") == DocumentType.AUDIO
        assert parser.detect_document_type("test.unknown") == DocumentType.UNKNOWN
    
    def test_detect_document_type_caching(self, temp_corpus):
        """Test document type detection caching."""
        parser = DocumentParser()
        
        # First call
        result1 = parser.detect_document_type(str(temp_corpus / "test.txt"))
        
        # Second call (should use cache)
        result2 = parser.detect_document_type(str(temp_corpus / "test.txt"))
        
        assert result1 == result2 == DocumentType.TEXT
    
    def test_validate_file_success(self, temp_corpus):
        """Test file validation success."""
        parser = DocumentParser()
        
        is_valid, error = parser._validate_file(str(temp_corpus / "test.txt"))
        
        assert is_valid is True
        assert error is None
    
    def test_validate_file_not_found(self):
        """Test file validation for non-existent file."""
        parser = DocumentParser()
        
        is_valid, error = parser._validate_file("/nonexistent/file.txt")
        
        assert is_valid is False
        assert "File not found" in error
    
    def test_validate_file_too_large(self, temp_corpus):
        """Test file validation for file exceeding size limit."""
        parser = DocumentParser(max_file_size_mb=0.001)  # 1KB limit
        
        # Create a file larger than the limit
        large_file = temp_corpus / "large.txt"
        large_file.write_text("x" * 2000, encoding='utf-8')
        
        is_valid, error = parser._validate_file(str(large_file))
        
        assert is_valid is False
        assert "exceeds limit" in error
    
    @pytest.mark.asyncio
    async def test_parse_text_file(self, temp_corpus):
        """Test parsing a text file."""
        parser = DocumentParser()
        
        result = await parser.parse(str(temp_corpus / "test.txt"))
        
        assert result.success is True
        assert result.content == "Test content\nLine 2\nLine 3"
        assert result.metadata.file_type == DocumentType.TEXT
        assert result.metadata.file_size > 0
        assert result.metadata.word_count == 6  # "Test", "content", "Line", "2", "Line", "3"
        assert result.metadata.char_count == len("Test content\nLine 2\nLine 3")
        assert len(result.pages) == 1
        assert result.error is None
    
    @pytest.mark.asyncio
    async def test_parse_markdown_file(self, temp_corpus):
        """Test parsing a markdown file."""
        parser = DocumentParser()
        
        result = await parser.parse(str(temp_corpus / "test.md"))
        
        assert result.success is True
        assert result.content == "# Test Markdown\n\nContent here"
        assert result.metadata.file_type == DocumentType.TEXT
    
    @pytest.mark.asyncio
    async def test_parse_json_file(self, temp_corpus):
        """Test parsing a JSON file."""
        parser = DocumentParser()
        
        result = await parser.parse(str(temp_corpus / "test.json"))
        
        assert result.success is True
        assert result.content == '{"key": "value"}'
        assert result.metadata.file_type == DocumentType.TEXT
    
    @pytest.mark.asyncio
    async def test_parse_nonexistent_file(self):
        """Test parsing a non-existent file."""
        parser = DocumentParser()
        
        result = await parser.parse("/nonexistent/file.txt")
        
        assert result.success is False
        assert "File not found" in result.error
        assert result.content == ""
    
    @pytest.mark.asyncio
    async def test_parse_with_retry(self, temp_corpus):
        """Test parsing with retry logic."""
        parser = DocumentParser(retry_attempts=2, retry_delay_seconds=0.01)
        
        # This should succeed on first attempt
        result = await parser.parse(str(temp_corpus / "test.txt"))
        
        assert result.success is True
    
    @pytest.mark.asyncio
    async def test_parse_timeout(self, temp_corpus):
        """Test parsing timeout."""
        parser = DocumentParser(timeout_seconds=0.1)
        
        # Create a real file
        test_file = temp_corpus / "test.txt"
        test_file.write_text("Test content", encoding='utf-8')
        
        # Mock the parse method to sleep
        async def slow_parse(*args, **kwargs):
            await asyncio.sleep(1.0)
            return await parser._parse_text(str(test_file))
        
        with patch.object(parser, '_parse_with_type', side_effect=slow_parse):
            with pytest.raises(ParserTimeoutError):
                await parser.parse(str(test_file))
    
    @pytest.mark.asyncio
    async def test_parse_cancellation(self, temp_corpus):
        """Test parsing cancellation."""
        parser = DocumentParser()
        
        # Cancel before parsing
        parser.cancel()
        
        with pytest.raises(ParserCancelledError):
            await parser.parse(str(temp_corpus / "test.txt"))
    
    def test_get_stats(self, temp_corpus):
        """Test getting parser statistics."""
        parser = DocumentParser()
        
        stats = parser.get_stats()
        
        assert isinstance(stats, ParserStats)
        assert stats.total_files == 0
        assert stats.files_parsed == 0
        assert stats.files_failed == 0
        assert stats.files_skipped == 0
    
    @pytest.mark.asyncio
    async def test_parse_updates_stats(self, temp_corpus):
        """Test that parsing updates statistics."""
        parser = DocumentParser()
        
        await parser.parse(str(temp_corpus / "test.txt"))
        
        stats = parser.get_stats()
        
        assert stats.total_files == 1
        assert stats.files_parsed == 1
        assert stats.files_failed == 0
        assert stats.files_skipped == 0
        assert stats.total_content_chars > 0


class TestAsyncParserPool:
    """Test AsyncParserPool class."""
    
    def test_parser_pool_initialization(self):
        """Test parser pool initialization."""
        pool = AsyncParserPool(
            max_workers=2,
            parser_config={'use_fallback': True},
        )
        
        assert pool.max_workers == 2
        assert pool.parser_config == {'use_fallback': True}
        assert pool.parser is not None
    
    @pytest.mark.asyncio
    async def test_parse_single_file(self, temp_corpus):
        """Test parsing a single file."""
        pool = AsyncParserPool(max_workers=2)
        
        result = await pool.parse(str(temp_corpus / "test.txt"))
        
        assert result.success is True
        assert result.content == "Test content\nLine 2\nLine 3"
    
    @pytest.mark.asyncio
    async def test_parse_batch(self, temp_corpus):
        """Test parsing multiple files in batch."""
        pool = AsyncParserPool(max_workers=2)
        
        file_paths = [
            str(temp_corpus / "test.txt"),
            str(temp_corpus / "test.md"),
            str(temp_corpus / "test.json"),
            str(temp_corpus / "subdir/nested.txt"),
        ]
        
        results = await pool.parse_batch(file_paths, chunk_size=2)
        
        assert len(results) == 4
        assert all(r.success for r in results)
    
    @pytest.mark.asyncio
    async def test_parse_batch_with_progress(self, temp_corpus):
        """Test parsing batch with progress callback."""
        progress_updates = []
        
        def callback(progress: ParserProgress):
            progress_updates.append(progress)
        
        pool = AsyncParserPool(
            max_workers=2,
            progress_callback=callback,
        )
        
        # Disable throttling for testing
        pool._last_progress_time = 0
        
        file_paths = [
            str(temp_corpus / "test.txt"),
            str(temp_corpus / "test.md"),
            str(temp_corpus / "test.json"),
        ]
        
        results = await pool.parse_batch(file_paths, chunk_size=2)
        
        assert len(results) == 3
        assert len(progress_updates) > 0
        
        # Check final progress
        final_progress = progress_updates[-1]
        assert final_progress.current_file == 3
        assert final_progress.total_files == 3
        assert final_progress.percent_complete == 100.0
    
    @pytest.mark.asyncio
    async def test_parse_batch_cancellation(self, temp_corpus):
        """Test parsing batch cancellation."""
        pool = AsyncParserPool(max_workers=2)
        
        file_paths = [
            str(temp_corpus / "test.txt"),
            str(temp_corpus / "test.md"),
            str(temp_corpus / "test.json"),
        ]
        
        # Cancel before starting
        pool.cancel()
        
        with pytest.raises(ParserCancelledError):
            await pool.parse_batch(file_paths)
    
    def test_get_pool_stats(self, temp_corpus):
        """Test getting parser pool statistics."""
        pool = AsyncParserPool(max_workers=2)
        
        stats = pool.get_stats()
        
        assert isinstance(stats, ParserStats)
    
    @pytest.mark.asyncio
    async def test_context_manager(self, temp_corpus):
        """Test using parser pool as context manager."""
        async with AsyncParserPool(max_workers=2) as pool:
            result = await pool.parse(str(temp_corpus / "test.txt"))
            assert result.success is True
    
    @pytest.mark.asyncio
    async def test_parse_batch_with_errors(self, temp_corpus):
        """Test parsing batch with some errors."""
        pool = AsyncParserPool(max_workers=2)
        
        file_paths = [
            str(temp_corpus / "test.txt"),
            "/nonexistent/file.txt",  # This will fail
            str(temp_corpus / "test.md"),
        ]
        
        results = await pool.parse_batch(file_paths, chunk_size=2)
        
        assert len(results) == 3
        assert results[0].success is True
        assert results[1].success is False
        assert results[2].success is True


class TestParserPerformance:
    """Test parser performance and resource management."""
    
    @pytest.mark.asyncio
    async def test_large_batch_performance(self, temp_corpus):
        """Test performance with large batch of files."""
        pool = AsyncParserPool(max_workers=4)
        
        # Create many test files
        file_paths = []
        for i in range(50):
            file_path = temp_corpus / f"test_{i}.txt"
            file_path.write_text(f"Test content {i}\nLine 2\nLine 3", encoding='utf-8')
            file_paths.append(str(file_path))
        
        start_time = time.time()
        results = await pool.parse_batch(file_paths, chunk_size=10)
        elapsed_time = time.time() - start_time
        
        assert len(results) == 50
        assert all(r.success for r in results)
        assert elapsed_time < 10.0  # Should complete in reasonable time
    
    @pytest.mark.asyncio
    async def test_memory_efficiency(self, temp_corpus):
        """Test memory efficiency with large files."""
        parser = DocumentParser(max_file_size_mb=1)
        
        # Create a large file
        large_file = temp_corpus / "large.txt"
        large_file.write_text("x" * 500000, encoding='utf-8')  # 500KB
        
        result = await parser.parse(str(large_file))
        
        assert result.success is True
        assert len(result.content) == 500000


class TestParserEdgeCases:
    """Test parser edge cases and error conditions."""
    
    @pytest.mark.asyncio
    async def test_empty_file(self, temp_corpus):
        """Test parsing an empty file."""
        parser = DocumentParser()
        
        empty_file = temp_corpus / "empty.txt"
        empty_file.write_text("", encoding='utf-8')
        
        result = await parser.parse(str(empty_file))
        
        assert result.success is True
        assert result.content == ""
        assert result.metadata.char_count == 0
    
    @pytest.mark.asyncio
    async def test_file_with_special_characters(self, temp_corpus):
        """Test parsing file with special characters."""
        parser = DocumentParser()
        
        special_file = temp_corpus / "special.txt"
        special_content = "Test with émojis 🎉 and spëcial çhars"
        special_file.write_text(special_content, encoding='utf-8')
        
        result = await parser.parse(str(special_file))
        
        assert result.success is True
        assert result.content == special_content
    
    @pytest.mark.asyncio
    async def test_file_with_different_encodings(self, temp_corpus):
        """Test parsing files with different encodings."""
        parser = DocumentParser()
        
        # UTF-8
        utf8_file = temp_corpus / "utf8.txt"
        utf8_file.write_text("Test UTF-8", encoding='utf-8')
        
        result = await parser.parse(str(utf8_file))
        assert result.success is True
        assert result.metadata.encoding == 'utf-8'
    
    @pytest.mark.asyncio
    async def test_very_long_file_name(self, temp_corpus):
        """Test parsing file with very long name."""
        parser = DocumentParser()
        
        long_name = "a" * 200 + ".txt"
        long_file = temp_corpus / long_name
        long_file.write_text("Test content", encoding='utf-8')
        
        result = await parser.parse(str(long_file))
        
        assert result.success is True


class TestParserIntegration:
    """Integration tests for parser components."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self, temp_corpus):
        """Test full parsing pipeline."""
        pool = AsyncParserPool(
            max_workers=2,
            parser_config={
                'use_fallback': True,
                'max_file_size_mb': 10,
                'timeout_seconds': 30,
            },
        )
        
        # Create test files
        file_paths = []
        for i in range(10):
            file_path = temp_corpus / f"test_{i}.txt"
            file_path.write_text(f"Test content {i}\nLine 2\nLine 3", encoding='utf-8')
            file_paths.append(str(file_path))
        
        # Parse all files
        results = await pool.parse_batch(file_paths, chunk_size=5)
        
        # Check results
        assert len(results) == 10
        assert all(r.success for r in results)
        
        # Check stats
        stats = pool.get_stats()
        assert stats.total_files == 10
        assert stats.files_parsed == 10
        assert stats.files_failed == 0
        assert stats.files_skipped == 0
        assert stats.total_content_chars > 0
        assert stats.parse_time_seconds > 0
        assert stats.to_dict()['throughput_files_per_sec'] > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
