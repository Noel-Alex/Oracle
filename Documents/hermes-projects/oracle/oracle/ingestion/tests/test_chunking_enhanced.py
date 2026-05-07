"""
Tests for Enhanced Chunking with Document-Type Detection and Adaptive Overlap
"""

import pytest
from pathlib import Path

from oracle.ingestion.chunking_enhanced import (
    DocumentTypeDetector,
    AdaptiveOverlapCalculator,
    EnhancedChunker,
    DocumentType,
    MediaType,
    ChunkingConfig,
    ChunkingQualityMetrics,
    ChunkingStrategy,
)


class TestDocumentTypeDetector:
    """Test document type detection."""
    
    def test_detect_from_path_pdf(self):
        """Test PDF detection."""
        doc_type = DocumentTypeDetector.detect_from_path("document.pdf")
        assert doc_type == DocumentType.ACADEMIC
    
    def test_detect_from_path_markdown(self):
        """Test Markdown detection."""
        doc_type = DocumentTypeDetector.detect_from_path("README.md")
        assert doc_type == DocumentType.MARKDOWN
    
    def test_detect_from_path_code(self):
        """Test code detection."""
        doc_type = DocumentTypeDetector.detect_from_path("script.py")
        assert doc_type == DocumentType.CODE
    
    def test_detect_from_path_image(self):
        """Test image detection."""
        doc_type = DocumentTypeDetector.detect_from_path("image.png")
        assert doc_type == DocumentType.IMAGE_OCR
    
    def test_detect_from_path_audio(self):
        """Test audio detection."""
        doc_type = DocumentTypeDetector.detect_from_path("audio.mp3")
        assert doc_type == DocumentType.AUDIO_TRANSCRIPT
    
    def test_detect_from_path_video(self):
        """Test video detection."""
        doc_type = DocumentTypeDetector.detect_from_path("video.mp4")
        assert doc_type == DocumentType.VIDEO_TRANSCRIPT
    
    def test_detect_from_path_unknown(self):
        """Test unknown extension defaults to plain text."""
        doc_type = DocumentTypeDetector.detect_from_path("file.unknown")
        assert doc_type == DocumentType.PLAIN_TEXT
    
    def test_detect_from_content_markdown(self):
        """Test markdown content detection."""
        content = "# Heading\n\nSome content"
        doc_type = DocumentTypeDetector.detect_from_content(content)
        assert doc_type == DocumentType.MARKDOWN
    
    def test_detect_from_content_code(self):
        """Test code content detection."""
        content = "def function():\n    pass"
        doc_type = DocumentTypeDetector.detect_from_content(content)
        assert doc_type == DocumentType.CODE
    
    def test_detect_from_content_academic(self):
        """Test academic content detection."""
        content = "Abstract\n\nIntroduction\n\nMethodology"
        doc_type = DocumentTypeDetector.detect_from_content(content)
        assert doc_type == DocumentType.ACADEMIC
    
    def test_detect_from_content_transcript(self):
        """Test transcript content detection."""
        content = "[0:00-0:30] Speaker 1: Hello\n[0:30-1:00] Speaker 2: Hi"
        doc_type = DocumentTypeDetector.detect_from_content(content)
        assert doc_type == DocumentType.AUDIO_TRANSCRIPT
    
    def test_detect_from_content_plain_text(self):
        """Test plain text content detection."""
        content = "This is just plain text."
        doc_type = DocumentTypeDetector.detect_from_content(content)
        assert doc_type == DocumentType.PLAIN_TEXT
    
    def test_detect_combined(self):
        """Test combined detection from path and content."""
        # Path-based detection
        doc_type = DocumentTypeDetector.detect("document.pdf")
        assert doc_type == DocumentType.ACADEMIC
        
        # Content-based refinement
        doc_type = DocumentTypeDetector.detect("file.txt", "# Heading\n\nContent")
        assert doc_type == DocumentType.MARKDOWN


class TestAdaptiveOverlapCalculator:
    """Test adaptive overlap calculation."""
    
    def test_calculate_overlap_markdown(self):
        """Test markdown overlap calculation."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.MARKDOWN)
        assert overlap == 64  # 12.5% of 512
    
    def test_calculate_overlap_academic(self):
        """Test academic overlap calculation."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(512, DocumentType.ACADEMIC)
        assert overlap == 96  # 18.75% of 512
    
    def test_calculate_overlap_code(self):
        """Test code overlap calculation."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(256, DocumentType.CODE)
        assert overlap == 16  # 6.25% of 256
    
    def test_calculate_overlap_minimum(self):
        """Test minimum overlap constraint."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(128, DocumentType.PLAIN_TEXT)
        assert overlap >= 32  # Minimum overlap
    
    def test_calculate_overlap_maximum(self):
        """Test maximum overlap constraint."""
        overlap = AdaptiveOverlapCalculator.calculate_overlap(1024, DocumentType.ACADEMIC)
        assert overlap <= 205  # 20% of 1024


class TestChunkingConfig:
    """Test chunking configuration."""
    
    def test_config_creation(self):
        """Test config creation."""
        config = ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.HEADER_BASED,
        )
        assert config.chunk_size == 512
        assert config.overlap == 64
        assert config.primary_strategy == ChunkingStrategy.HEADER_BASED
    
    def test_config_to_dict(self):
        """Test config to dictionary conversion."""
        config = ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.SEMANTIC,
        )
        config_dict = config.to_dict()
        assert config_dict['chunk_size'] == 512
        assert config_dict['overlap'] == 64
        assert config_dict['primary_strategy'] == 'semantic'


class TestChunkingQualityMetrics:
    """Test chunking quality metrics."""
    
    def test_metrics_creation(self):
        """Test metrics creation."""
        metrics = ChunkingQualityMetrics(
            avg_chunk_size=512.0,
            chunk_size_std=50.0,
            overlap_ratio=0.125,
        )
        assert metrics.avg_chunk_size == 512.0
        assert metrics.chunk_size_std == 50.0
        assert metrics.overlap_ratio == 0.125
    
    def test_metrics_to_dict(self):
        """Test metrics to dictionary conversion."""
        metrics = ChunkingQualityMetrics(
            avg_chunk_size=512.0,
            chunk_size_std=50.0,
            overlap_ratio=0.125,
        )
        metrics_dict = metrics.to_dict()
        assert metrics_dict['avg_chunk_size'] == 512.0
        assert metrics_dict['chunk_size_std'] == 50.0
        assert metrics_dict['overlap_ratio'] == 0.125


class TestEnhancedChunker:
    """Test enhanced chunker."""
    
    @pytest.fixture
    def chunker(self):
        """Create enhanced chunker instance."""
        return EnhancedChunker(
            default_chunk_size=512,
            default_overlap=64,
            enable_quality_metrics=True,
        )
    
    def test_chunker_initialization(self, chunker):
        """Test chunker initialization."""
        assert chunker.default_chunk_size == 512
        assert chunker.default_overlap == 64
        assert chunker.enable_quality_metrics is True
    
    def test_get_config_for_document_type(self, chunker):
        """Test getting config for document type."""
        config = chunker.get_config_for_document_type(DocumentType.MARKDOWN)
        assert config.chunk_size == 512
        assert config.overlap == 64
        assert config.primary_strategy == ChunkingStrategy.HEADER_BASED
    
    def test_get_config_for_unknown_document_type(self, chunker):
        """Test getting config for unknown document type."""
        # Create a new document type not in defaults
        config = chunker.get_config_for_document_type(DocumentType.PLAIN_TEXT)
        assert config.chunk_size == 512
        assert config.overlap == 64
    
    def test_calculate_adaptive_overlap(self, chunker):
        """Test adaptive overlap calculation."""
        overlap = chunker.calculate_adaptive_overlap(512, DocumentType.ACADEMIC)
        assert overlap == 96  # 18.75% of 512
    
    @pytest.mark.asyncio
    async def test_chunk_markdown_document(self, chunker):
        """Test chunking markdown document."""
        text = """# Introduction

This is the introduction.

## Methods

This is the methods section.

## Results

These are the results.
"""
        chunks = await chunker.chunk(text, "document.md")
        
        assert len(chunks) > 0
        # Check that chunks have document type in metadata
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.MARKDOWN.value
    
    @pytest.mark.asyncio
    async def test_chunk_plain_text_document(self, chunker):
        """Test chunking plain text document."""
        text = "This is plain text.\n\nIt has multiple paragraphs.\n\nEach paragraph is separate."
        chunks = await chunker.chunk(text, "document.txt")
        
        assert len(chunks) > 0
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.PLAIN_TEXT.value
    
    @pytest.mark.asyncio
    async def test_chunk_code_document(self, chunker):
        """Test chunking code document."""
        text = """def function1():
    pass

def function2():
    pass

def function3():
    pass
"""
        chunks = await chunker.chunk(text, "script.py")
        
        assert len(chunks) > 0
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.CODE.value
    
    @pytest.mark.asyncio
    async def test_chunk_with_strategy_override(self, chunker):
        """Test chunking with strategy override."""
        text = "This is plain text.\n\nIt has multiple paragraphs."
        chunks = await chunker.chunk(text, "document.txt", strategy=ChunkingStrategy.FIXED_SIZE)
        
        assert len(chunks) > 0
    
    @pytest.mark.asyncio
    async def test_chunk_empty_text(self, chunker):
        """Test chunking empty text."""
        chunks = await chunker.chunk("", "document.txt")
        assert len(chunks) == 0
    
    @pytest.mark.asyncio
    async def test_chunk_whitespace_only(self, chunker):
        """Test chunking whitespace only."""
        chunks = await chunker.chunk("   \n\n   ", "document.txt")
        assert len(chunks) == 0
    
    def test_get_quality_metrics(self, chunker):
        """Test getting quality metrics."""
        metrics = chunker.get_quality_metrics()
        assert isinstance(metrics, dict)
    
    def test_get_quality_metrics_for_document_type(self, chunker):
        """Test getting quality metrics for specific document type."""
        metrics = chunker.get_quality_metrics(DocumentType.MARKDOWN)
        assert isinstance(metrics, dict)
        assert DocumentType.MARKDOWN.value in metrics
    
    def test_get_stats(self, chunker):
        """Test getting stats from base chunker."""
        stats = chunker.get_stats()
        assert stats is not None


class TestEnhancedChunkerIntegration:
    """Integration tests for enhanced chunker."""
    
    @pytest.fixture
    def chunker(self):
        """Create enhanced chunker instance."""
        return EnhancedChunker(
            default_chunk_size=512,
            default_overlap=64,
            enable_quality_metrics=True,
        )
    
    @pytest.mark.asyncio
    async def test_full_pipeline_markdown(self, chunker):
        """Test full pipeline with markdown document."""
        text = """# Research Paper

## Abstract

This is the abstract.

## Introduction

This is the introduction with multiple paragraphs.

It has important information.

## Methods

We used various methods.

## Results

The results are shown here.

## Conclusion

This concludes the paper.
"""
        chunks = await chunker.chunk(text, "paper.md")
        
        # Verify chunks were created
        assert len(chunks) > 0
        
        # Verify metadata
        for chunk in chunks:
            assert chunk.metadata.source_document == "paper.md"
            assert chunk.metadata.section == DocumentType.MARKDOWN.value
            assert chunk.metadata.chunk_index is not None
            assert chunk.metadata.total_chunks == len(chunks)
        
        # Verify quality metrics were calculated
        metrics = chunker.get_quality_metrics(DocumentType.MARKDOWN)
        assert DocumentType.MARKDOWN.value in metrics
        assert metrics[DocumentType.MARKDOWN.value].avg_chunk_size > 0
    
    @pytest.mark.asyncio
    async def test_full_pipeline_academic(self, chunker):
        """Test full pipeline with academic document."""
        text = """Abstract

This is the abstract.

Introduction

This is the introduction.

Methodology

We used this methodology.

Results

These are the results.

Conclusion

This is the conclusion.
"""
        chunks = await chunker.chunk(text, "paper.pdf")
        
        # Verify chunks were created
        assert len(chunks) > 0
        
        # Verify document type
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.ACADEMIC.value
        
        # Verify academic has more overlap
        metrics = chunker.get_quality_metrics(DocumentType.ACADEMIC)
        if DocumentType.ACADEMIC.value in metrics:
            assert metrics[DocumentType.ACADEMIC.value].overlap_ratio > 0.15
    
    @pytest.mark.asyncio
    async def test_full_pipeline_code(self, chunker):
        """Test full pipeline with code document."""
        text = """import os
import sys

def main():
    print("Hello, world!")

def helper():
    return "helper"

class MyClass:
    def __init__(self):
        self.value = 42
    
    def method(self):
        return self.value
"""
        chunks = await chunker.chunk(text, "code.py")
        
        # Verify chunks were created
        assert len(chunks) > 0
        
        # Verify document type
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.CODE.value
        
        # Verify code has smaller chunks
        metrics = chunker.get_quality_metrics(DocumentType.CODE)
        if DocumentType.CODE.value in metrics:
            assert metrics[DocumentType.CODE.value].avg_chunk_size < 512
    
    @pytest.mark.asyncio
    async def test_full_pipeline_transcript(self, chunker):
        """Test full pipeline with transcript."""
        text = """[0:00-0:30] Speaker 1: Welcome to the show.

[0:30-1:00] Speaker 2: Thank you for having me.

[1:00-1:30] Speaker 1: Let's discuss the topic.

[1:30-2:00] Speaker 2: I agree with that point.
"""
        chunks = await chunker.chunk(text, "interview.mp3")
        
        # Verify chunks were created
        assert len(chunks) > 0
        
        # Verify document type
        for chunk in chunks:
            assert chunk.metadata.section == DocumentType.AUDIO_TRANSCRIPT.value


class TestEnhancedChunkerPerformance:
    """Performance tests for enhanced chunker."""
    
    @pytest.fixture
    def chunker(self):
        """Create enhanced chunker instance."""
        return EnhancedChunker(
            default_chunk_size=512,
            default_overlap=64,
            enable_quality_metrics=False,  # Disable for performance tests
        )
    
    @pytest.mark.asyncio
    async def test_large_document_performance(self, chunker):
        """Test chunking large document performance."""
        # Create large document
        text = "This is a sentence. " * 10000  # ~10,000 sentences
        
        import time
        start_time = time.time()
        
        chunks = await chunker.chunk(text, "large.txt")
        
        elapsed_time = time.time() - start_time
        
        # Verify chunks were created
        assert len(chunks) > 0
        
        # Verify performance (should be fast)
        assert elapsed_time < 5.0  # Should complete in under 5 seconds
    
    @pytest.mark.asyncio
    async def test_batch_chunking_performance(self, chunker):
        """Test batch chunking performance."""
        documents = [
            ("doc1.md", "# Document 1\n\nContent here."),
            ("doc2.txt", "Plain text document."),
            ("doc3.py", "def func():\n    pass"),
        ]
        
        import time
        start_time = time.time()
        
        for file_path, text in documents:
            chunks = await chunker.chunk(text, file_path)
            assert len(chunks) > 0
        
        elapsed_time = time.time() - start_time
        
        # Verify performance
        assert elapsed_time < 2.0  # Should complete in under 2 seconds
