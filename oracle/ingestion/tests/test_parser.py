"""
Tests for Document Parser
"""

import pytest
import asyncio
from pathlib import Path
from oracle.ingestion.parser import (
    DocumentParser,
    DocumentType,
    DocumentMetadata,
    ParsedDocument,
    AsyncParserPool
)


@pytest.fixture
def parser():
    """Create a fresh parser for each test."""
    return DocumentParser()


@pytest.fixture
def parser_pool():
    """Create a fresh parser pool for each test."""
    return AsyncParserPool(max_workers=2)


class TestDocumentParser:
    """Test document parser functionality."""
    
    def test_detect_document_type(self, parser):
        """Test document type detection."""
        assert parser.detect_document_type("test.pdf") == DocumentType.PDF
        assert parser.detect_document_type("test.docx") == DocumentType.DOCX
        assert parser.detect_document_type("test.png") == DocumentType.IMAGE
        assert parser.detect_document_type("test.mp4") == DocumentType.VIDEO
        assert parser.detect_document_type("test.mp3") == DocumentType.AUDIO
        assert parser.detect_document_type("test.txt") == DocumentType.TEXT
        assert parser.detect_document_type("test.unknown") == DocumentType.UNKNOWN
    
    @pytest.mark.asyncio
    async def test_parse_text_file(self, parser, tmp_path):
        """Test parsing a text file."""
        # Create a test text file
        test_file = tmp_path / "test.txt"
        test_file.write_text("Hello, World!\nThis is a test document.")
        
        result = await parser.parse(str(test_file))
        
        assert result.success is True
        assert result.content == "Hello, World!\nThis is a test document."
        assert result.metadata.file_type == DocumentType.TEXT
        assert len(result.pages) == 1
    
    @pytest.mark.asyncio
    async def test_parse_nonexistent_file(self, parser):
        """Test parsing a nonexistent file."""
        result = await parser.parse("/nonexistent/file.txt")
        
        assert result.success is False
        assert result.error is not None
    
    @pytest.mark.asyncio
    async def test_parse_empty_file(self, parser, tmp_path):
        """Test parsing an empty file."""
        test_file = tmp_path / "empty.txt"
        test_file.write_text("")
        
        result = await parser.parse(str(test_file))
        
        assert result.success is True
        assert result.content == ""
    
    @pytest.mark.asyncio
    async def test_parse_unicode_file(self, parser, tmp_path):
        """Test parsing a file with unicode content."""
        test_file = tmp_path / "unicode.txt"
        test_file.write_text("Hello 世界 🌍")
        
        result = await parser.parse(str(test_file))
        
        assert result.success is True
        assert "世界" in result.content
        assert "🌍" in result.content


class TestAsyncParserPool:
    """Test async parser pool functionality."""
    
    @pytest.mark.asyncio
    async def test_parse_single_file(self, parser_pool, tmp_path):
        """Test parsing a single file with pool."""
        test_file = tmp_path / "test.txt"
        test_file.write_text("Test content")
        
        result = await parser_pool.parse(str(test_file))
        
        assert result.success is True
        assert result.content == "Test content"
    
    @pytest.mark.asyncio
    async def test_parse_batch(self, parser_pool, tmp_path):
        """Test parsing multiple files concurrently."""
        # Create test files
        files = []
        for i in range(3):
            test_file = tmp_path / f"test_{i}.txt"
            test_file.write_text(f"Content {i}")
            files.append(str(test_file))
        
        results = await parser_pool.parse_batch(files)
        
        assert len(results) == 3
        assert all(r.success for r in results)
        assert results[0].content == "Content 0"
        assert results[1].content == "Content 1"
        assert results[2].content == "Content 2"
    
    @pytest.mark.asyncio
    async def test_concurrent_limit(self, parser_pool, tmp_path):
        """Test that concurrent limit is respected."""
        # Create more files than workers
        files = []
        for i in range(5):
            test_file = tmp_path / f"test_{i}.txt"
            test_file.write_text(f"Content {i}")
            files.append(str(test_file))
        
        # Track concurrent access to parser.parse
        concurrent_count = 0
        max_concurrent = 0
        count_lock = asyncio.Lock()
        
        # Monkey patch the parser to track concurrent access
        original_parse = parser_pool.parser.parse
        
        async def tracked_parse(file_path):
            nonlocal concurrent_count, max_concurrent
            async with count_lock:
                concurrent_count += 1
                max_concurrent = max(max_concurrent, concurrent_count)
            result = await original_parse(file_path)
            async with count_lock:
                concurrent_count -= 1
            return result
        
        parser_pool.parser.parse = tracked_parse
        
        # Parse all files
        results = await parser_pool.parse_batch(files)
        
        # Should never exceed max_workers
        assert max_concurrent <= parser_pool.max_workers
        assert len(results) == 5


@pytest.mark.asyncio
async def test_parser_integration(tmp_path):
    """Integration test for document parser."""
    parser = DocumentParser()
    
    # Create test files
    text_file = tmp_path / "test.txt"
    text_file.write_text("Test document content")
    
    # Parse
    result = await parser.parse(str(text_file))
    
    # Verify
    assert result.success is True
    assert result.metadata.file_path == str(text_file)
    assert result.metadata.file_type == DocumentType.TEXT
    assert result.content == "Test document content"
    assert len(result.pages) == 1
