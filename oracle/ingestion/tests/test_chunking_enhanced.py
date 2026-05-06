"""
Comprehensive tests for enhanced chunking with document-type detection and adaptive overlap.

Tests cover:
- Document type detection
- Adaptive overlap calculation
- Enhanced chunking with document-type-specific strategies
- Quality metrics tracking
- Error handling and edge cases
"""

import pytest
from pathlib import Path
from typing import List, Dict, Any
from unittest.mock import patch, MagicMock

from oracle.ingestion.chunking_enhanced import (
    DocumentTypeDetector,
    AdaptiveOverlapCalculator,
    EnhancedChunker,
    ChunkingQualityMetrics,
    ChunkingConfig,
    DocumentType,
    MediaType,
)
from oracle.ingestion.chunking import (
    ChunkingStrategy,
    TextChunk,
    ChunkMetadata,
)


class TestDocumentTypeDetector:
    """Tests for document type detection."""
    
    def test_detect_from_path_pdf(self):
        """Test detecting PDF documents by path."""
        doc_type = DocumentTypeDetector.detect_from_path("/path/to/document.pdf")
        assert doc_type == DocumentType.ACADEMIC
    
    def test_detect_from_path_markdown(self):
        """Test detecting Markdown documents by path."""
        doc_type = DocumentTypeDetector.detect_from_path("/path/to/document.md")
        assert doc_type == DocumentType.MARKDOWN
    
    def test_detect_from_path_code(self):
        """Test detecting code files by path."""
        # Test various code extensions
        code_extensions = ['.py', '.js', '.ts', '.java', '.cpp', '.go', '.rs']
        for ext in code_extensions:
            doc_type = DocumentTypeDetector.detect_from_path(f"/path/to/file{ext}")
            assert doc_type == DocumentType.CODE
    
    def test_detect_from_path_image(self):
        """Test detecting image files by path."""
        # Test various image extensions
        image_extensions = ['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff']
        for ext in image_extensions:
            doc_type = DocumentTypeDetector.detect_from_path(f"/path/to/image{ext}")
            assert doc_type == DocumentType.IMAGE_OCR
    
    def test_detect_from_path_audio(self):
        """Test detecting audio files by path."""
        # Test various audio extensions
        audio_extensions = ['.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a']
        for ext in audio_extensions:
            doc_type = DocumentTypeDetector.detect_from_path(f"/path/to/audio{ext}")
            assert doc_type == DocumentType.AUDIO_TRANSCRIPT
    
    def test_detect_from_path_video(self):
        """Test detecting video files by path."""
        # Test various video extensions
        video_extensions = ['.mp4', '.avi', '.mov', '.mkv', '.webm']
        for ext in video_extensions:
            doc_type = DocumentTypeDetector.detect_from_path(f"/path/to/video{ext}")
            assert doc_type == DocumentType.VIDEO_TRANSCRIPT
    
    def test_detect_from_path_plain_text(self):
        """Test detecting plain text files by path."""
        # Test various text extensions
        text_extensions = ['.txt', '.docx', '.doc', '.rtf']
        for ext in text_extensions:
            doc_type = DocumentTypeDetector.detect_from_path(f"/path/to/text{ext}")
            assert doc_type == DocumentType.PLAIN_TEXT
    
    def test_detect_from_path_unknown(self):
        """Test detecting unknown file types."""
        doc_type = DocumentTypeDetector.detect_from_path("/path/to/file.unknown")
        assert doc_type == DocumentType.PLAIN_TEXT  # Default fallback
    
    def test_detect_from_content_markdown(self):
        """Test detecting Markdown by content."""
        # Test with markdown headers
        markdown_content = """
# Main Heading

## Subheading

Some content here.
"""
        doc_type = DocumentTypeDetector.detect_from_content(markdown_content)
        assert doc_type == DocumentType.MARKDOWN
    
    def test_detect_from_content_code(self):
        """Test detecting code by content."""
        # Test with Python code patterns
        code_content = """
def hello_world():
    print("Hello, World!")
    return True
"""
        doc_type = DocumentTypeDetector.detect_from_content(code_content)
        assert doc_type == DocumentType.CODE
    
    def test_detect_from_content_academic(self):
        """Test detecting academic content."""
        # Test with academic structure
        academic_content = """
Abstract

This paper presents a novel approach to...

1. Introduction

2. Related Work

3. Methodology

4. Results

5. Conclusion

References
"""
        doc_type = DocumentTypeDetector.detect_from_content(academic_content)
        assert doc_type == DocumentType.ACADEMIC
    
    def test_detect_from_content_transcript(self):
        """Test detecting transcript by content."""
        # Test with timestamp patterns
        transcript_content = """
[00:00:00] Speaker 1: Hello everyone
[00:00:05] Speaker 2: Hi there
[00:00:10] Speaker 1: Let's begin
"""
        doc_type = DocumentTypeDetector.detect_from_content(transcript_content)
        assert doc_type in [DocumentType.AUDIO_TRANSCRIPT, DocumentType.VIDEO_TRANSCRIPT]
    
    def test_detect_combined(self):
        """Test combined detection (path + content)."""
        # Test with markdown file and markdown content
        doc_type = DocumentTypeDetector.detect(
            "/path/to/document.md",
            "# Heading\n\nContent here"
        )
        assert doc_type == DocumentType.MARKDOWN
        
        # Test with code file and code content
        doc_type = DocumentTypeDetector.detect(
            "/path/to/script.py",
            "def test():\n    pass"
        )
        assert doc_type == DocumentType.CODE
    
    def test_detect_empty_content(self):
        """Test detection with empty content."""
        doc_type = DocumentTypeDetector.detect("/path/to/file.txt", "")
        assert doc_type == DocumentType.PLAIN_TEXT  # Default fallback


class TestAdaptiveOverlapCalculator:
    """Tests for adaptive overlap calculation."""
    
    def test_calculate_overlap_markdown(self):
        """Test overlap calculation for Markdown."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.MARKDOWN)
        assert overlap == 64  # 12.5% of 512
    
    def test_calculate_overlap_academic(self):
        """Test overlap calculation for academic papers."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.ACADEMIC)
        assert overlap == 96  # 18.75% of 512
    
    def test_calculate_overlap_plain_text(self):
        """Test overlap calculation for plain text."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.PLAIN_TEXT)
        assert overlap == 64  # 12.5% of 512
    
    def test_calculate_overlap_code(self):
        """Test overlap calculation for code."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(256, DocumentType.CODE)
        assert overlap == 32  # 6.25% of 256
    
    def test_calculate_overlap_image(self):
        """Test overlap calculation for images."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.IMAGE_OCR)
        assert overlap == 64  # 12.5% of 512
    
    def test_calculate_overlap_transcript(self):
        """Test overlap calculation for transcripts."""
        # Test audio transcript
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.AUDIO_TRANSCRIPT)
        assert overlap == 96  # 18.75% of 512
        
        # Test video transcript
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.VIDEO_TRANSCRIPT)
        assert overlap == 96  # 18.75% of 512
    
    def test_calculate_overlap_minimum_constraint(self):
        """Test minimum overlap constraint."""
        # Test with very small chunk size
        overlap = AdaptiveOverlapCalculator.calculate_overlap(64, DocumentType.CODE)
        assert overlap >= 32  # Minimum overlap constraint
    
    def test_calculate_overlap_maximum_constraint(self):
        """Test maximum overlap constraint."""
        # Test with very large chunk size
        overlap = AdaptiveOverlapCalculator.calculate_overlap(2048, DocumentType.ACADEMIC)
        assert overlap <= 409  # Maximum 20% of chunk size


class TestChunkingConfig:
    """Tests for chunking configuration."""
    
    def test_default_config(self):
        """Test default configuration."""
        config = ChunkingConfig()
        
        assert config.chunk_size == 512
        assert config.overlap == 64
        assert config.min_chunk_size == 128
        assert config.max_chunk_size == 1024
        assert config.primary_strategy == ChunkingStrategy.SEMANTIC
        assert config.secondary_strategy == ChunkingStrategy.PARAGRAPH_BASED
    
    def test_custom_config(self):
        """Test custom configuration."""
        config = ChunkingConfig(
            chunk_size=256,
            overlap=32,
            min_chunk_size=64,
            max_chunk_size=512,
            primary_strategy=ChunkingStrategy.FIXED_SIZE,
            secondary_strategy=ChunkingStrategy.SENTENCE_BASED,
        )
        
        assert config.chunk_size == 256
        assert config.overlap == 32
        assert config.min_chunk_size == 64
        assert config.max_chunk_size == 512
        assert config.primary_strategy == ChunkingStrategy.FIXED_SIZE
        assert config.secondary_strategy == ChunkingStrategy.SENTENCE_BASED
    
    def test_config_to_dict(self):
        """Test converting config to dictionary."""
        config = ChunkingConfig(
            chunk_size=256,
            overlap=32,
        )
        
        config_dict = config.to_dict()
        
        assert config_dict['chunk_size'] == 256
        assert config_dict['overlap'] == 32
        assert config_dict['min_chunk_size'] == 128
        assert config_dict['max_chunk_size'] == 1024
        assert 'primary_strategy' in config_dict
        assert 'secondary_strategy' in config_dict


class TestChunkingQualityMetrics:
    """Tests for chunking quality metrics."""
    
    def test_default_metrics(self):
        """Test default metrics."""
        metrics = ChunkingQualityMetrics()
        
        assert metrics.avg_chunk_size == 0.0
        assert metrics.chunk_size_std == 0.0
        assert metrics.overlap_ratio == 0.0
        assert metrics.semantic_coherence == 0.0
        assert metrics.boundary_accuracy == 0.0
        assert metrics.retrieval_hit_rate == 0.0
    
    def test_metrics_to_dict(self):
        """Test converting metrics to dictionary."""
        metrics = ChunkingQualityMetrics(
            avg_chunk_size=512.0,
            chunk_size_std=50.0,
            overlap_ratio=0.125,
            semantic_coherence=0.85,
            boundary_accuracy=0.90,
            retrieval_hit_rate=0.95,
        )
        
        metrics_dict = metrics.to_dict()
        
        assert metrics_dict['avg_chunk_size'] == 512.0
        assert metrics_dict['chunk_size_std'] == 50.0
        assert metrics_dict['overlap_ratio'] == 0.125
        assert metrics_dict['semantic_coherence'] == 0.85
        assert metrics_dict['boundary_accuracy'] == 0.90
        assert metrics_dict['retrieval_hit_rate'] == 0.95


class TestEnhancedChunker:
    """Tests for enhanced chunking with document-type detection."""
    
    @pytest.fixture
    def chunker(self):
        """Create an enhanced chunker for testing."""
        return EnhancedChunker()
    
    @pytest.mark.asyncio
    async def test_chunk_markdown_document(self, chunker):
        """Test chunking a Markdown document."""
        markdown_content = """
# Main Heading

This is the first paragraph with some content.

## Subheading

This is another paragraph with more content.

### Sub-subheading

Final paragraph here.
"""
        
        chunks = await chunker.chunk(markdown_content, "/path/to/document.md")
        
        assert len(chunks) > 0
        assert all(isinstance(chunk, TextChunk) for chunk in chunks)
        
        # Check that chunks respect document structure
        for chunk in chunks:
            assert chunk.text
            assert chunk.metadata
            assert chunk.metadata.chunk_size > 0
    
    @pytest.mark.asyncio
    async def test_chunk_academic_document(self, chunker):
        """Test chunking an academic document."""
        academic_content = """
Abstract

This paper presents a novel approach to machine learning.

1. Introduction

Machine learning is a subset of artificial intelligence.

2. Related Work

Previous work has focused on...

3. Methodology

Our approach uses...

4. Results

The results show...

5. Conclusion

We conclude that...
"""
        
        chunks = await chunker.chunk(academic_content, "/path/to/paper.pdf")
        
        assert len(chunks) > 0
        assert all(isinstance(chunk, TextChunk) for chunk in chunks)
        
        # Academic papers should have more overlap
        # Check that overlap is appropriate
        if len(chunks) > 1:
            # Verify overlap between consecutive chunks
            for i in range(len(chunks) - 1):
                chunk1_end = chunks[i].text[-50:]
                chunk2_start = chunks[i+1].text[:50]
                # Should have some overlap
                assert len(set(chunk1_end) & set(chunk2_start)) > 0
    
    @pytest.mark.asyncio
    async def test_chunk_code_document(self, chunker):
        """Test chunking a code document."""
        code_content = """
def hello_world():
    print("Hello, World!")
    return True

def another_function():
    x = 10
    y = 20
    return x + y

class MyClass:
    def __init__(self):
        self.value = 0
    
    def increment(self):
        self.value += 1
"""
        
        chunks = await chunker.chunk(code_content, "/path/to/script.py")
        
        assert len(chunks) > 0
        assert all(isinstance(chunk, TextChunk) for chunk in chunks)
        
        # Code chunks should be smaller
        for chunk in chunks:
            assert chunk.metadata.chunk_size <= 256  # Code uses smaller chunks
    
    @pytest.mark.asyncio
    async def test_chunk_plain_text(self, chunker):
        """Test chunking plain text."""
        plain_text = """
This is a plain text document with multiple paragraphs.

Each paragraph contains several sentences that should be chunked appropriately.

The chunking algorithm should respect paragraph boundaries and maintain coherence.

Here is another paragraph with different content.

The final paragraph concludes the document.
"""
        
        chunks = await chunker.chunk(plain_text, "/path/to/document.txt")
        
        assert len(chunks) > 0
        assert all(isinstance(chunk, TextChunk) for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_empty_content(self, chunker):
        """Test chunking empty content."""
        chunks = await chunker.chunk("", "/path/to/empty.txt")
        assert len(chunks) == 0
    
    @pytest.mark.asyncio
    async def test_chunk_very_short_content(self, chunker):
        """Test chunking very short content."""
        short_content = "Short text."
        chunks = await chunker.chunk(short_content, "/path/to/short.txt")
        
        # Should create at least one chunk
        assert len(chunks) >= 1
    
    @pytest.mark.asyncio
    async def test_chunk_very_long_content(self, chunker):
        """Test chunking very long content."""
        # Create a very long document
        long_content = "This is a sentence. " * 1000
        
        chunks = await chunker.chunk(long_content, "/path/to/long.txt")
        
        # Should create multiple chunks
        assert len(chunks) > 1
        
        # Each chunk should respect size limits
        for chunk in chunks:
            assert chunk.metadata.chunk_size <= 1024  # Max chunk size
    
    def test_get_config_for_document_type(self, chunker):
        """Test getting configuration for document type."""
        # Test markdown config
        config = chunker.get_config_for_document_type(DocumentType.MARKDOWN)
        assert config.chunk_size == 512
        assert config.overlap == 64
        assert config.primary_strategy == ChunkingStrategy.HEADER_BASED
        
        # Test academic config
        config = chunker.get_config_for_document_type(DocumentType.ACADEMIC)
        assert config.chunk_size == 512
        assert config.overlap == 96  # More overlap for academic
        
        # Test code config
        config = chunker.get_config_for_document_type(DocumentType.CODE)
        assert config.chunk_size == 256  # Smaller chunks for code
        assert config.overlap == 32  # Less overlap for code
    
    @pytest.mark.asyncio
    async def test_get_quality_metrics(self, chunker):
        """Test getting quality metrics."""
        content = """
# Heading

This is paragraph one.

This is paragraph two.

This is paragraph three.
"""
        
        chunks = await chunker.chunk(content, "/path/to/document.md")
        metrics = chunker.get_quality_metrics()
        
        assert metrics is not None
        assert isinstance(metrics, dict)
        # Should have metrics for markdown
        assert 'markdown' in metrics
        assert metrics['markdown'].avg_chunk_size > 0
        assert metrics['markdown'].overlap_ratio >= 0
    
    @pytest.mark.asyncio
    async def test_chunk_with_custom_strategy(self, chunker):
        """Test chunking with custom strategy."""
        content = "This is a test. " * 100
        chunks = await chunker.chunk(content, "/path/to/test.txt", strategy=ChunkingStrategy.FIXED_SIZE)
        
        assert len(chunks) > 0


class TestEnhancedChunkerErrorHandling:
    """Tests for error handling in enhanced chunking."""
    
    @pytest.mark.asyncio
    async def test_chunk_with_invalid_path(self):
        """Test chunking with invalid file path."""
        chunker = EnhancedChunker()
        
        # Should handle gracefully
        chunks = await chunker.chunk("Some content", "")
        assert len(chunks) >= 1
    
    @pytest.mark.asyncio
    async def test_chunk_with_none_content(self):
        """Test chunking with None content."""
        chunker = EnhancedChunker()
        
        # Should handle gracefully
        chunks = await chunker.chunk(None, "/path/to/test.txt")
        assert len(chunks) == 0
    
    @pytest.mark.asyncio
    async def test_chunk_with_special_characters(self):
        """Test chunking with special characters."""
        chunker = EnhancedChunker()
        
        content = """
Special characters: @#$%^&*()_+-=[]{}|;':",./<>?

Unicode: 你好世界 🌍 Ñoño café

Math: E = mc², ∑x², ∫f(x)dx
"""
        
        chunks = await chunker.chunk(content, "/path/to/special.txt")
        
        assert len(chunks) > 0
        # Should preserve special characters
        for chunk in chunks:
            assert chunk.text
    
    @pytest.mark.asyncio
    async def test_chunk_with_mixed_line_endings(self):
        """Test chunking with mixed line endings."""
        chunker = EnhancedChunker()
        
        # Mix Unix (\n) and Windows (\r\n) line endings
        content = "Line 1\nLine 2\r\nLine 3\nLine 4\r\nLine 5"
        
        chunks = await chunker.chunk(content, "/path/to/mixed.txt")
        
        assert len(chunks) > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
