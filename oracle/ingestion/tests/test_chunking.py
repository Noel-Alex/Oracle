"""
Comprehensive Tests for Semantic Chunking Worker (Production Grade)
"""

import asyncio
import pytest
import time
from typing import List, Tuple

from oracle.ingestion.chunking import (
    SemanticChunker,
    AsyncChunkingPool,
    ChunkingStrategy,
    ChunkMetadata,
    TextChunk,
    ChunkingProgress,
    ChunkingStats,
    ChunkingError,
    ChunkingCancelledError,
    ChunkingTimeoutError,
    ChunkingLimitExceededError,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_MAX_CHUNKS,
    DEFAULT_MIN_CHUNK_SIZE,
    DEFAULT_MAX_CHUNK_SIZE,
    DEFAULT_WORKERS,
    DEFAULT_TIMEOUT_SECONDS,
)


class TestChunkingStrategy:
    """Test ChunkingStrategy enum."""
    
    def test_chunking_strategy_values(self):
        """Test chunking strategy values."""
        assert ChunkingStrategy.SEMANTIC.value == "semantic"
        assert ChunkingStrategy.HEADER_BASED.value == "header_based"
        assert ChunkingStrategy.PARAGRAPH_BASED.value == "paragraph_based"
        assert ChunkingStrategy.SENTENCE_BASED.value == "sentence_based"
        assert ChunkingStrategy.FIXED_SIZE.value == "fixed_size"


class TestChunkMetadata:
    """Test ChunkMetadata dataclass."""
    
    def test_chunk_metadata_creation(self):
        """Test creating chunk metadata."""
        metadata = ChunkMetadata(
            chunk_id="doc1_chunk_0",
            source_document="doc1",
            chunk_index=0,
            total_chunks=5,
            start_position=0,
            end_position=100,
            chunk_size=100,
            strategy=ChunkingStrategy.SEMANTIC,
            section="Introduction",
            page_number=1,
            header="Introduction",
            word_count=20,
            char_count=100,
            token_count=25,
        )
        
        assert metadata.chunk_id == "doc1_chunk_0"
        assert metadata.source_document == "doc1"
        assert metadata.chunk_index == 0
        assert metadata.total_chunks == 5
        assert metadata.start_position == 0
        assert metadata.end_position == 100
        assert metadata.chunk_size == 100
        assert metadata.strategy == ChunkingStrategy.SEMANTIC
        assert metadata.section == "Introduction"
        assert metadata.page_number == 1
        assert metadata.header == "Introduction"
        assert metadata.word_count == 20
        assert metadata.char_count == 100
        assert metadata.token_count == 25


class TestTextChunk:
    """Test TextChunk dataclass."""
    
    def test_text_chunk_creation(self):
        """Test creating text chunk."""
        metadata = ChunkMetadata(
            chunk_id="doc1_chunk_0",
            source_document="doc1",
            chunk_index=0,
            total_chunks=5,
            start_position=0,
            end_position=100,
            chunk_size=100,
            strategy=ChunkingStrategy.SEMANTIC,
        )
        
        chunk = TextChunk(
            text="This is a test chunk.",
            metadata=metadata,
        )
        
        assert chunk.text == "This is a test chunk."
        assert chunk.metadata == metadata


class TestChunkingStats:
    """Test ChunkingStats dataclass."""
    
    def test_chunking_stats_creation(self):
        """Test creating chunking stats."""
        stats = ChunkingStats(
            total_documents=10,
            documents_chunked=8,
            documents_failed=1,
            documents_skipped=1,
            total_chunks=50,
            total_chars=10000,
            total_words=2000,
            total_tokens=2500,
            chunking_time_seconds=10.0,
        )
        
        assert stats.total_documents == 10
        assert stats.documents_chunked == 8
        assert stats.documents_failed == 1
        assert stats.documents_skipped == 1
        assert stats.total_chunks == 50
        assert stats.total_chars == 10000
        assert stats.total_words == 2000
        assert stats.total_tokens == 2500
        assert stats.chunking_time_seconds == 10.0
    
    def test_chunking_stats_to_dict(self):
        """Test converting stats to dictionary."""
        stats = ChunkingStats(
            total_documents=10,
            documents_chunked=8,
            documents_failed=1,
            documents_skipped=1,
            total_chunks=50,
            total_chars=10000,
            total_words=2000,
            total_tokens=2500,
            chunking_time_seconds=10.0,
        )
        
        stats_dict = stats.to_dict()
        
        assert stats_dict['total_documents'] == 10
        assert stats_dict['documents_chunked'] == 8
        assert stats_dict['documents_failed'] == 1
        assert stats_dict['documents_skipped'] == 1
        assert stats_dict['total_chunks'] == 50
        assert stats_dict['total_chars'] == 10000
        assert stats_dict['total_words'] == 2000
        assert stats_dict['total_tokens'] == 2500
        assert stats_dict['chunking_time_seconds'] == 10.0
        assert stats_dict['throughput_documents_per_sec'] == 0.8
        assert stats_dict['throughput_chunks_per_sec'] == 5.0
        assert stats_dict['throughput_chars_per_sec'] == 1000.0
        assert stats_dict['avg_chunk_size'] == 200.0


class TestSemanticChunker:
    """Test SemanticChunker class."""
    
    def test_chunker_initialization(self):
        """Test chunker initialization."""
        chunker = SemanticChunker(
            chunk_size=512,
            chunk_overlap=64,
            max_chunks=10000,
            min_chunk_size=100,
            max_chunk_size=2048,
            strategy=ChunkingStrategy.SEMANTIC,
            timeout_seconds=300,
        )
        
        assert chunker.chunk_size == 512
        assert chunker.chunk_overlap == 64
        assert chunker.max_chunks == 10000
        assert chunker.min_chunk_size == 100
        assert chunker.max_chunk_size == 2048
        assert chunker.default_strategy == ChunkingStrategy.SEMANTIC
        assert chunker.timeout_seconds == 300
    
    def test_estimate_tokens(self):
        """Test token estimation."""
        chunker = SemanticChunker()
        
        # Rough estimate: 1 token ≈ 4 characters
        text = "This is a test sentence."
        tokens = chunker._estimate_tokens(text)
        
        assert tokens > 0
        assert tokens == len(text) // 4
    
    def test_count_words(self):
        """Test word counting."""
        chunker = SemanticChunker()
        
        text = "This is a test sentence with multiple words."
        word_count = chunker._count_words(text)
        
        assert word_count == 8
    
    def test_split_by_sentences(self):
        """Test sentence splitting."""
        chunker = SemanticChunker()
        
        text = "This is sentence one. This is sentence two! This is sentence three?"
        sentences = chunker._split_by_sentences(text)
        
        assert len(sentences) == 3
        assert "This is sentence one" in sentences[0]
        assert "This is sentence two" in sentences[1]
        assert "This is sentence three" in sentences[2]
    
    def test_split_by_paragraphs(self):
        """Test paragraph splitting."""
        chunker = SemanticChunker()
        
        text = "This is paragraph one.\n\nThis is paragraph two.\n\nThis is paragraph three."
        paragraphs = chunker._split_by_paragraphs(text)
        
        assert len(paragraphs) == 3
        assert "This is paragraph one" in paragraphs[0]
        assert "This is paragraph two" in paragraphs[1]
        assert "This is paragraph three" in paragraphs[2]
    
    def test_extract_headers(self):
        """Test header extraction."""
        chunker = SemanticChunker()
        
        text = """# Introduction

This is the introduction.

## Methods

This is the methods section.

## Results

This is the results section."""
        
        headers = chunker._extract_headers(text)
        
        assert len(headers) == 3
        assert "# Introduction" in [h[0] for h in headers]
        assert "## Methods" in [h[0] for h in headers]
        assert "## Results" in [h[0] for h in headers]
    
    @pytest.mark.asyncio
    async def test_chunk_fixed_size(self):
        """Test fixed-size chunking."""
        chunker = SemanticChunker(
            chunk_size=100,
            chunk_overlap=20,
        )
        
        text = "This is a test document. " * 50  # Create a long text
        chunks = await chunker.chunk(text, "doc1", ChunkingStrategy.FIXED_SIZE)
        
        assert len(chunks) > 1
        assert all(chunk.text for chunk in chunks)
        assert all(chunk.metadata.strategy == ChunkingStrategy.FIXED_SIZE for chunk in chunks)
        assert all(chunk.metadata.source_document == "doc1" for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_sentence_based(self):
        """Test sentence-based chunking."""
        chunker = SemanticChunker(
            chunk_size=50,
            chunk_overlap=10,
        )
        
        text = "This is sentence one. This is sentence two. This is sentence three. " * 20
        chunks = await chunker.chunk(text, "doc1", ChunkingStrategy.SENTENCE_BASED)
        
        assert len(chunks) > 1
        assert all(chunk.text for chunk in chunks)
        assert all(chunk.metadata.strategy == ChunkingStrategy.SENTENCE_BASED for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_paragraph_based(self):
        """Test paragraph-based chunking."""
        chunker = SemanticChunker(
            chunk_size=100,
            chunk_overlap=20,
        )
        
        text = "This is paragraph one.\n\n" * 20
        chunks = await chunker.chunk(text, "doc1", ChunkingStrategy.PARAGRAPH_BASED)
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)
        assert all(chunk.metadata.strategy == ChunkingStrategy.PARAGRAPH_BASED for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_header_based(self):
        """Test header-based chunking."""
        chunker = SemanticChunker()
        
        text = """# Introduction

This is the introduction text with multiple sentences. It should be chunked properly.

## Methods

This is the methods section text. It contains important information.

## Results

This is the results section text. It shows the findings."""
        
        chunks = await chunker.chunk(text, "doc1", ChunkingStrategy.HEADER_BASED)
        
        assert len(chunks) >= 3
        assert all(chunk.text for chunk in chunks)
        assert all(chunk.metadata.strategy == ChunkingStrategy.HEADER_BASED for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_semantic(self):
        """Test semantic chunking."""
        chunker = SemanticChunker()
        
        text = """# Introduction

This is the introduction text.

## Methods

This is the methods section.

## Results

This is the results section."""
        
        chunks = await chunker.chunk(text, "doc1", ChunkingStrategy.SEMANTIC)
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_empty_text(self):
        """Test chunking empty text."""
        chunker = SemanticChunker()
        
        chunks = await chunker.chunk("", "doc1")
        
        assert len(chunks) == 0
    
    @pytest.mark.asyncio
    async def test_chunk_whitespace_only(self):
        """Test chunking whitespace-only text."""
        chunker = SemanticChunker()
        
        chunks = await chunker.chunk("   \n\n   ", "doc1")
        
        assert len(chunks) == 0
    
    @pytest.mark.asyncio
    async def test_chunk_cancellation(self):
        """Test chunking cancellation."""
        chunker = SemanticChunker()
        
        # Cancel before chunking
        chunker.cancel()
        
        with pytest.raises(ChunkingCancelledError):
            await chunker.chunk("Test text", "doc1")
    
    @pytest.mark.asyncio
    async def test_chunk_timeout(self):
        """Test chunking timeout."""
        chunker = SemanticChunker(timeout_seconds=0.1)
        
        # Create a very long text that will take time to process
        text = "This is a test. " * 1000000  # Much longer to ensure timeout
        
        with pytest.raises(ChunkingTimeoutError):
            await chunker.chunk(text, "doc1")
    
    def test_get_stats(self):
        """Test getting chunking statistics."""
        chunker = SemanticChunker()
        
        stats = chunker.get_stats()
        
        assert isinstance(stats, ChunkingStats)
        assert stats.total_documents == 0
        assert stats.documents_chunked == 0
        assert stats.documents_failed == 0
        assert stats.documents_skipped == 0
    
    @pytest.mark.asyncio
    async def test_chunk_updates_stats(self):
        """Test that chunking updates statistics."""
        chunker = SemanticChunker()
        
        text = "This is a test document. " * 50
        await chunker.chunk(text, "doc1")
        
        stats = chunker.get_stats()
        
        assert stats.total_documents == 1
        assert stats.documents_chunked == 1
        assert stats.documents_failed == 0
        assert stats.documents_skipped == 0
        assert stats.total_chunks > 0
        assert stats.total_chars > 0


class TestAsyncChunkingPool:
    """Test AsyncChunkingPool class."""
    
    def test_pool_initialization(self):
        """Test pool initialization."""
        pool = AsyncChunkingPool(
            max_workers=2,
            chunker_config={'chunk_size': 512},
        )
        
        assert pool.max_workers == 2
        assert pool.chunker_config == {'chunk_size': 512}
        assert pool.chunker is not None
    
    @pytest.mark.asyncio
    async def test_chunk_single_document(self):
        """Test chunking a single document."""
        pool = AsyncChunkingPool(max_workers=2)
        
        text = "This is a test document. " * 50
        chunks = await pool.chunk(text, "doc1")
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_chunk_batch(self):
        """Test chunking multiple documents in batch."""
        pool = AsyncChunkingPool(max_workers=2)
        
        documents = [
            ("This is document one. " * 20, "doc1"),
            ("This is document two. " * 20, "doc2"),
            ("This is document three. " * 20, "doc3"),
        ]
        
        results = await pool.chunk_batch(documents, chunk_size=2)
        
        assert len(results) == 3
        assert all(len(chunks) > 0 for chunks in results)
    
    @pytest.mark.asyncio
    async def test_chunk_batch_with_progress(self):
        """Test chunking batch with progress callback."""
        progress_updates = []
        
        def callback(progress: ChunkingProgress):
            progress_updates.append(progress)
        
        pool = AsyncChunkingPool(
            max_workers=2,
            progress_callback=callback,
        )
        
        # Disable throttling for testing
        pool._last_progress_time = 0
        
        documents = [
            ("This is document one. " * 20, "doc1"),
            ("This is document two. " * 20, "doc2"),
            ("This is document three. " * 20, "doc3"),
        ]
        
        results = await pool.chunk_batch(documents, chunk_size=2)
        
        assert len(results) == 3
        assert len(progress_updates) > 0
        
        # Check final progress
        final_progress = progress_updates[-1]
        assert final_progress.current_document == 3
        assert final_progress.total_documents == 3
        assert final_progress.percent_complete == 100.0
    
    @pytest.mark.asyncio
    async def test_chunk_batch_cancellation(self):
        """Test chunking batch cancellation."""
        pool = AsyncChunkingPool(max_workers=2)
        
        documents = [
            ("This is document one. " * 20, "doc1"),
            ("This is document two. " * 20, "doc2"),
            ("This is document three. " * 20, "doc3"),
        ]
        
        # Cancel before starting
        pool.cancel()
        
        with pytest.raises(ChunkingCancelledError):
            await pool.chunk_batch(documents)
    
    def test_get_pool_stats(self):
        """Test getting pool statistics."""
        pool = AsyncChunkingPool(max_workers=2)
        
        stats = pool.get_stats()
        
        assert isinstance(stats, ChunkingStats)
    
    @pytest.mark.asyncio
    async def test_context_manager(self):
        """Test using pool as context manager."""
        async with AsyncChunkingPool(max_workers=2) as pool:
            text = "This is a test document. " * 20
            chunks = await pool.chunk(text, "doc1")
            assert len(chunks) > 0


class TestChunkingEdgeCases:
    """Test chunking edge cases and error conditions."""
    
    @pytest.mark.asyncio
    async def test_very_short_text(self):
        """Test chunking very short text."""
        chunker = SemanticChunker(min_chunk_size=10)
        
        text = "Short"
        chunks = await chunker.chunk(text, "doc1")
        
        # Short text should be skipped or handled gracefully
        assert isinstance(chunks, list)
    
    @pytest.mark.asyncio
    async def test_very_long_text(self):
        """Test chunking very long text."""
        chunker = SemanticChunker(max_chunks=100)
        
        text = "This is a test. " * 10000
        chunks = await chunker.chunk(text, "doc1")
        
        # Should respect max_chunks limit
        assert len(chunks) <= 100
    
    @pytest.mark.asyncio
    async def test_text_with_special_characters(self):
        """Test chunking text with special characters."""
        chunker = SemanticChunker()
        
        text = "Test with émojis 🎉 and spëcial çhars & symbols @#$% " * 10
        chunks = await chunker.chunk(text, "doc1")
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_text_with_markdown(self):
        """Test chunking markdown text."""
        chunker = SemanticChunker()
        
        text = """# Title

This is **bold** and *italic* text.

## Subtitle

- List item 1
- List item 2
- List item 3"""
        
        chunks = await chunker.chunk(text, "doc1")
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)
    
    @pytest.mark.asyncio
    async def test_text_with_code_blocks(self):
        """Test chunking text with code blocks."""
        chunker = SemanticChunker()
        
        text = """# Code Example

Here's some code:

```python
def hello():
    print("Hello, World!")
```

And some more text."""
        
        chunks = await chunker.chunk(text, "doc1")
        
        assert len(chunks) > 0
        assert all(chunk.text for chunk in chunks)


class TestChunkingPerformance:
    """Test chunking performance and resource management."""
    
    @pytest.mark.asyncio
    async def test_large_batch_performance(self):
        """Test performance with large batch of documents."""
        pool = AsyncChunkingPool(max_workers=4)
        
        # Create many test documents
        documents = []
        for i in range(50):
            text = "This is test document {}. ".format(i) * 100
            documents.append((text, f"doc{i}"))
        
        start_time = time.time()
        results = await pool.chunk_batch(documents, chunk_size=10)
        elapsed_time = time.time() - start_time
        
        assert len(results) == 50
        assert all(len(chunks) > 0 for chunks in results)
        assert elapsed_time < 10.0  # Should complete in reasonable time
    
    @pytest.mark.asyncio
    async def test_memory_efficiency(self):
        """Test memory efficiency with large documents."""
        chunker = SemanticChunker(
            chunk_size=100,  # Smaller chunk size to ensure multiple chunks
            chunk_overlap=20,
            max_chunks=100,
        )
        
        # Create a large document with paragraph breaks
        text = "This is a test paragraph.\n\n" * 10000
        
        chunks = await chunker.chunk(text, "doc1")
        
        assert len(chunks) > 0
        # Check that chunks are reasonably sized and we have multiple chunks
        assert len(chunks) > 1  # Should be chunked into multiple pieces
        # Check that individual chunks are not excessively large
        assert all(len(chunk.text) < 10000 for chunk in chunks)  # Reasonable upper bound


class TestChunkingIntegration:
    """Integration tests for chunking components."""
    
    @pytest.mark.asyncio
    async def test_full_pipeline(self):
        """Test full chunking pipeline."""
        pool = AsyncChunkingPool(
            max_workers=2,
            chunker_config={
                'chunk_size': 512,
                'chunk_overlap': 64,
                'strategy': ChunkingStrategy.SEMANTIC,
            },
        )
        
        # Create test documents
        documents = []
        for i in range(10):
            text = f"""# Document {i}

This is the introduction to document {i}. It contains multiple sentences.

## Section 1

This is section 1 of document {i}. It has important information.

## Section 2

This is section 2 of document {i}. It contains more details."""
            
            documents.append((text, f"doc{i}"))
        
        # Chunk all documents
        results = await pool.chunk_batch(documents, chunk_size=5)
        
        # Check results
        assert len(results) == 10
        assert all(len(chunks) > 0 for chunks in results)
        
        # Check stats
        stats = pool.get_stats()
        assert stats.total_documents == 10
        assert stats.documents_chunked == 10
        assert stats.documents_failed == 0
        assert stats.documents_skipped == 0
        assert stats.total_chunks > 0
        assert stats.total_chars > 0
        assert stats.chunking_time_seconds > 0
        assert stats.to_dict()['throughput_documents_per_sec'] > 0


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
