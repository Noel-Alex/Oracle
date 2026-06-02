"""
ORACLE Semantic Chunking Worker (Production Grade)

This module implements high-performance, intelligent text chunking for the ingestion pipeline
with comprehensive error handling, progress tracking, and multiple chunking strategies.

Key Features:
- Multiple chunking strategies (semantic, header-based, paragraph-based, sentence-based)
- Configurable chunk size and overlap
- Parallel processing with configurable worker pools
- Comprehensive error handling with retry logic
- Progress tracking and statistics
- Resource management and cleanup
- Smart chunking based on document type
- Lineage tracking for chunks
"""

import asyncio
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Optional, Dict, Any, List, Callable, Tuple
import structlog

logger = structlog.get_logger()


# Constants
DEFAULT_CHUNK_SIZE = 512       # target tokens per chunk (Jina/Qwen2 ≈ 7 chars/token → ~3500 chars)
DEFAULT_CHUNK_OVERLAP = 128    # token overlap between chunks
DEFAULT_MAX_CHUNKS = 50000     # raised for large-scale PDF ingestion
DEFAULT_MIN_CHUNK_SIZE = 50    # tokens
DEFAULT_MAX_CHUNK_SIZE = 1024  # tokens
DEFAULT_WORKERS = 4
DEFAULT_TIMEOUT_SECONDS = 300

# Sentence patterns
SENTENCE_PATTERN = re.compile(r'(?<=[.!?])\s+(?=[A-Z])')
PARAGRAPH_PATTERN = re.compile(r'\n\s*\n')
HEADER_PATTERN = re.compile(r'^(#{1,6}\s+.+|.+[=:]\s*$)', re.MULTILINE)

# Lazy-loaded tokenizer for accurate token counting
_tokenizer = None


def _get_tokenizer():
    """Lazy-load the Jina/Qwen2 tokenizer for accurate token estimation."""
    global _tokenizer
    if _tokenizer is None:
        try:
            from transformers import AutoTokenizer
            _tokenizer = AutoTokenizer.from_pretrained(
                "jinaai/jina-embeddings-v5-text-small-retrieval",
                trust_remote_code=False,
            )
            logger.info("tokenizer_loaded", name="jina-embeddings-v5-text-small-retrieval")
        except Exception:
            logger.warning("tokenizer_load_failed", reason="falling_back_to_char_estimate")
            _tokenizer = False  # Sentinel to avoid retry
    return _tokenizer if _tokenizer is not False else None


class ChunkingStrategy(Enum):
    """Chunking strategies."""
    SEMANTIC = "semantic"
    HEADER_BASED = "header_based"
    PARAGRAPH_BASED = "paragraph_based"
    SENTENCE_BASED = "sentence_based"
    FIXED_SIZE = "fixed_size"


class ChunkingError(Exception):
    """Base exception for chunking errors."""
    pass


class ChunkingCancelledError(ChunkingError):
    """Exception raised when chunking is cancelled."""
    pass


class ChunkingTimeoutError(ChunkingError):
    """Exception raised when chunking times out."""
    pass


class ChunkingLimitExceededError(ChunkingError):
    """Exception raised when chunking limits are exceeded."""
    pass


@dataclass
class ChunkMetadata:
    """Metadata for a text chunk."""
    chunk_id: str
    source_document: str
    chunk_index: int
    total_chunks: int
    start_position: int
    end_position: int
    chunk_size: int
    strategy: ChunkingStrategy
    section: Optional[str] = None
    page_number: Optional[int] = None
    header: Optional[str] = None
    word_count: Optional[int] = None
    char_count: Optional[int] = None
    token_count: Optional[int] = None


@dataclass
class TextChunk:
    """A text chunk with metadata."""
    text: str
    metadata: ChunkMetadata


@dataclass
class ChunkingProgress:
    """Progress information for chunking operations."""
    current_document: int
    total_documents: int
    current_chunk: int
    total_chunks: int
    current_document_path: str
    percent_complete: float
    elapsed_time_seconds: float
    estimated_time_remaining_seconds: float
    documents_chunked: int
    documents_failed: int
    documents_skipped: int
    total_chunks_created: int


@dataclass
class ChunkingStats:
    """Statistics for chunking operations."""
    total_documents: int = 0
    documents_chunked: int = 0
    documents_failed: int = 0
    documents_skipped: int = 0
    total_chunks: int = 0
    total_chars: int = 0
    total_words: int = 0
    total_tokens: int = 0
    chunking_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert stats to dictionary."""
        return {
            'total_documents': self.total_documents,
            'documents_chunked': self.documents_chunked,
            'documents_failed': self.documents_failed,
            'documents_skipped': self.documents_skipped,
            'total_chunks': self.total_chunks,
            'total_chars': self.total_chars,
            'total_words': self.total_words,
            'total_tokens': self.total_tokens,
            'chunking_time_seconds': self.chunking_time_seconds,
            'throughput_documents_per_sec': self.documents_chunked / self.chunking_time_seconds if self.chunking_time_seconds > 0 else 0,
            'throughput_chunks_per_sec': self.total_chunks / self.chunking_time_seconds if self.chunking_time_seconds > 0 else 0,
            'throughput_chars_per_sec': self.total_chars / self.chunking_time_seconds if self.chunking_time_seconds > 0 else 0,
            'avg_chunk_size': self.total_chars / self.total_chunks if self.total_chunks > 0 else 0,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


class SemanticChunker:
    """
    High-performance semantic chunker with multiple strategies.
    
    Features:
    - Multiple chunking strategies (semantic, header-based, paragraph-based, sentence-based)
    - Configurable chunk size and overlap
    - Smart chunking based on document type
    - Lineage tracking for chunks
    - Comprehensive error handling
    - Progress tracking and statistics
    """
    
    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
        max_chunks: int = DEFAULT_MAX_CHUNKS,
        min_chunk_size: int = DEFAULT_MIN_CHUNK_SIZE,
        max_chunk_size: int = DEFAULT_MAX_CHUNK_SIZE,
        strategy: ChunkingStrategy = ChunkingStrategy.SEMANTIC,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    ):
        """
        Initialize semantic chunker.
        
        Args:
            chunk_size: Target chunk size in tokens
            chunk_overlap: Overlap between chunks in tokens
            max_chunks: Maximum number of chunks per document
            min_chunk_size: Minimum chunk size in tokens
            max_chunk_size: Maximum chunk size in tokens
            strategy: Default chunking strategy
            timeout_seconds: Timeout for chunking operations
        """
        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap
        self.max_chunks = max_chunks
        self.min_chunk_size = min_chunk_size
        self.max_chunk_size = max_chunk_size
        self.default_strategy = strategy
        self.timeout_seconds = timeout_seconds
        
        # Statistics
        self._stats = ChunkingStats()
        self._cancelled = False
        
        logger.info(
            "semantic_chunker_initialized",
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
            max_chunks=max_chunks,
            strategy=strategy.value,
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing chunking operation."""
        logger.info("semantic_chunker_cancelled")
        self._cancelled = True
    
    def get_stats(self) -> ChunkingStats:
        """Get chunking statistics."""
        return self._stats
    
    # Ratio: Jina/Qwen2 tokenizer ≈ 1 token per 7 characters for English text.
    # Used for fast intermediate size checks to avoid HuggingFace tokenizer overhead
    # on every sentence/paragraph during chunk building.
    _CHARS_PER_TOKEN = 7

    def _fast_token_estimate(self, text: str) -> int:
        """Fast char-based token estimate for intermediate size gating.

        Avoids the HuggingFace tokenizer (tok.encode) overhead in tight loops.
        Only use for size checks during chunk assembly — final metadata still
        uses _estimate_tokens() for accuracy.
        """
        return len(text) // self._CHARS_PER_TOKEN

    def _estimate_tokens(self, text: str) -> int:
        """
        Estimate token count for text using real tokenizer if available.

        Args:
            text: Text to estimate tokens for

        Returns:
            Estimated token count
        """
        tok = _get_tokenizer()
        if tok is not None:
            return len(tok.encode(text, add_special_tokens=False))
        # Fallback: Jina/Qwen2 tokenizer ≈ 1 token per 7 characters for English
        return self._fast_token_estimate(text)
    
    def _count_words(self, text: str) -> int:
        """
        Count words in text.
        
        Args:
            text: Text to count words in
            
        Returns:
            Word count
        """
        return len(text.split())
    
    def _split_by_sentences(self, text: str) -> List[str]:
        """
        Split text into sentences.
        
        Args:
            text: Text to split
            
        Returns:
            List of sentences
        """
        sentences = SENTENCE_PATTERN.split(text)
        return [s.strip() for s in sentences if s.strip()]
    
    def _split_by_paragraphs(self, text: str) -> List[str]:
        """
        Split text into paragraphs.
        
        Args:
            text: Text to split
            
        Returns:
            List of paragraphs
        """
        paragraphs = PARAGRAPH_PATTERN.split(text)
        return [p.strip() for p in paragraphs if p.strip()]
    
    def _extract_headers(self, text: str) -> List[Tuple[str, int]]:
        """
        Extract headers from text.
        
        Args:
            text: Text to extract headers from
            
        Returns:
            List of (header, position) tuples
        """
        headers = []
        for match in HEADER_PATTERN.finditer(text):
            header = match.group(1).strip()
            position = match.start()
            headers.append((header, position))
        return headers
    
    def _chunk_fixed_size(
        self,
        text: str,
        document_id: str,
        chunk_offset: int = 0,
    ) -> List[TextChunk]:
        """
        Chunk text using fixed-size strategy.
        
        Args:
            text: Text to chunk
            document_id: Document identifier
            chunk_offset: Starting index for chunk_id numbering (prevents duplicates)
            
        Returns:
            List of text chunks
        """
        chunks = []
        chunk_size_chars = self.chunk_size * 7  # Jina/Qwen2: ~7 chars/token
        overlap_chars = self.chunk_overlap * 7
        
        for i in range(0, len(text), chunk_size_chars - overlap_chars):
            chunk_text = text[i:i + chunk_size_chars]
            
            if not chunk_text.strip():
                continue
            
            chunk_id = f"{document_id}_chunk_{len(chunks)}"
            metadata = ChunkMetadata(
                chunk_id=chunk_id,
                source_document=document_id,
                chunk_index=len(chunks),
                total_chunks=0,  # Will be updated later
                start_position=i,
                end_position=min(i + chunk_size_chars, len(text)),
                chunk_size=len(chunk_text),
                strategy=ChunkingStrategy.FIXED_SIZE,
                word_count=self._count_words(chunk_text),
                char_count=len(chunk_text),
                token_count=self._estimate_tokens(chunk_text),
            )
            
            chunks.append(TextChunk(text=chunk_text, metadata=metadata))
            
            if len(chunks) >= self.max_chunks:
                logger.warning(
                    "max_chunks_reached",
                    document_id=document_id,
                    max_chunks=self.max_chunks,
                )
                break
        
        # Update total chunks
        for chunk in chunks:
            chunk.metadata.total_chunks = len(chunks)
        
        return chunks
    
    def _chunk_sentence_based(
        self,
        text: str,
        document_id: str,
        start_index: int = 0,
    ) -> List[TextChunk]:
        """
        Chunk text using sentence-based strategy.

        Args:
            text: Text to chunk
            document_id: Document identifier
            start_index: Starting index for chunk_id numbering (prevents duplicate IDs
                         when called as a sub-method from header/semantic chunking)

        Returns:
            List of text chunks
        """
        # Split into sentences with positions tracked via a single forward scan.
        # We use SENTENCE_PATTERN.split() to get sentence texts, then track each
        # sentence's byte position by searching forward from where we last found one.
        raw_sentences = [s.strip() for s in SENTENCE_PATTERN.split(text) if s.strip()]
        sentences: list[tuple[str, int]] = []  # (text, start_position)
        search_from = 0
        for sent in raw_sentences:
            pos = text.find(sent, search_from)
            if pos == -1:
                pos = search_from  # fallback, shouldn't happen
            sentences.append((sent, pos))
            search_from = pos + len(sent)

        chunks = []
        current_chunk: list[str] = []
        current_tokens = 0
        chunk_start_pos = 0

        for sent_text, sent_pos in sentences:
            sent_tokens = self._fast_token_estimate(sent_text)

            # If adding this sentence would exceed max chunk size, start new chunk
            if current_tokens + sent_tokens > self.max_chunk_size and current_chunk:
                chunk_text = ' '.join(current_chunk)

                if len(chunk_text.strip()) >= self.min_chunk_size * 4:
                    end_pos = sent_pos  # end at the start of the next sentence
                    chunk_id = f"{document_id}_chunk_{start_index + len(chunks)}"
                    metadata = ChunkMetadata(
                        chunk_id=chunk_id,
                        source_document=document_id,
                        chunk_index=start_index + len(chunks),
                        total_chunks=0,
                        start_position=chunk_start_pos,
                        end_position=end_pos,
                        chunk_size=len(chunk_text),
                        strategy=ChunkingStrategy.SENTENCE_BASED,
                        word_count=self._count_words(chunk_text),
                        char_count=len(chunk_text),
                        token_count=self._estimate_tokens(chunk_text),
                    )

                    chunks.append(TextChunk(text=chunk_text, metadata=metadata))

                current_chunk = []
                current_tokens = 0
                chunk_start_pos = sent_pos

            if not current_chunk:
                chunk_start_pos = sent_pos
            current_chunk.append(sent_text)
            current_tokens += sent_tokens

            # If we've reached target chunk size, start new chunk
            if current_tokens >= self.chunk_size:
                chunk_text = ' '.join(current_chunk)
                end_pos = sent_pos + len(sent_text)

                chunk_id = f"{document_id}_chunk_{start_index + len(chunks)}"
                metadata = ChunkMetadata(
                    chunk_id=chunk_id,
                    source_document=document_id,
                    chunk_index=start_index + len(chunks),
                    total_chunks=0,
                    start_position=chunk_start_pos,
                    end_position=end_pos,
                    chunk_size=len(chunk_text),
                    strategy=ChunkingStrategy.SENTENCE_BASED,
                    word_count=self._count_words(chunk_text),
                    char_count=len(chunk_text),
                    token_count=self._estimate_tokens(chunk_text),
                )

                chunks.append(TextChunk(text=chunk_text, metadata=metadata))

                # Keep overlap sentences (char-based estimate, not tokenizer)
                overlap_sentences = []
                overlap_chars = 0
                overlap_token_budget = self.chunk_overlap * self._CHARS_PER_TOKEN
                for sent in reversed(current_chunk):
                    sent_chars = len(sent)
                    if overlap_chars + sent_chars <= overlap_token_budget:
                        overlap_sentences.insert(0, sent)
                        overlap_chars += sent_chars
                    else:
                        break

                current_chunk = overlap_sentences
                current_tokens = sum(self._fast_token_estimate(s) for s in overlap_sentences)
                if overlap_sentences:
                    # Position after overlap: find the first overlap sentence's position
                    chunk_start_pos = text.find(overlap_sentences[0], chunk_start_pos)
                    if chunk_start_pos == -1:
                        chunk_start_pos = end_pos
                else:
                    chunk_start_pos = end_pos

            if len(chunks) >= self.max_chunks:
                logger.warning(
                    "max_chunks_reached",
                    document_id=document_id,
                    max_chunks=self.max_chunks,
                )
                break

        # Add remaining sentences
        if current_chunk:
            chunk_text = ' '.join(current_chunk)

            if len(chunk_text.strip()) >= self.min_chunk_size * 4:
                chunk_id = f"{document_id}_chunk_{start_index + len(chunks)}"
                metadata = ChunkMetadata(
                    chunk_id=chunk_id,
                    source_document=document_id,
                    chunk_index=start_index + len(chunks),
                    total_chunks=0,
                    start_position=chunk_start_pos,
                    end_position=chunk_start_pos + len(chunk_text),
                    chunk_size=len(chunk_text),
                    strategy=ChunkingStrategy.SENTENCE_BASED,
                    word_count=self._count_words(chunk_text),
                    char_count=len(chunk_text),
                    token_count=self._estimate_tokens(chunk_text),
                )

                chunks.append(TextChunk(text=chunk_text, metadata=metadata))

        # Update total chunks
        for chunk in chunks:
            chunk.metadata.total_chunks = len(chunks)

        return chunks
    
    def _chunk_paragraph_based(
        self,
        text: str,
        document_id: str,
    ) -> List[TextChunk]:
        """
        Chunk text using paragraph-based strategy.

        Args:
            text: Text to chunk
            document_id: Document identifier

        Returns:
            List of text chunks
        """
        # Split into paragraphs with positions tracked via a single forward scan.
        raw_paras = [p.strip() for p in PARAGRAPH_PATTERN.split(text) if p.strip()]
        paragraphs: list[tuple[str, int]] = []  # (text, start_position)
        search_from = 0
        for para in raw_paras:
            pos = text.find(para, search_from)
            if pos == -1:
                pos = search_from
            paragraphs.append((para, pos))
            search_from = pos + len(para)

        chunks = []
        current_chunk: list[str] = []
        current_tokens = 0
        chunk_start_pos = 0

        for para_text, para_pos in paragraphs:
            para_tokens = self._fast_token_estimate(para_text)

            # If adding this paragraph would exceed max chunk size, start new chunk
            if current_tokens + para_tokens > self.max_chunk_size and current_chunk:
                chunk_text = '\n\n'.join(current_chunk)

                if len(chunk_text.strip()) >= self.min_chunk_size * 4:
                    end_pos = para_pos
                    chunk_id = f"{document_id}_chunk_{len(chunks)}"
                    metadata = ChunkMetadata(
                        chunk_id=chunk_id,
                        source_document=document_id,
                        chunk_index=len(chunks),
                        total_chunks=0,
                        start_position=chunk_start_pos,
                        end_position=end_pos,
                        chunk_size=len(chunk_text),
                        strategy=ChunkingStrategy.PARAGRAPH_BASED,
                        word_count=self._count_words(chunk_text),
                        char_count=len(chunk_text),
                        token_count=self._estimate_tokens(chunk_text),
                    )

                    chunks.append(TextChunk(text=chunk_text, metadata=metadata))

                current_chunk = []
                current_tokens = 0
                chunk_start_pos = para_pos

            if not current_chunk:
                chunk_start_pos = para_pos
            current_chunk.append(para_text)
            current_tokens += para_tokens

            # If we've reached target chunk size, start new chunk
            if current_tokens >= self.chunk_size:
                chunk_text = '\n\n'.join(current_chunk)
                end_pos = para_pos + len(para_text)

                chunk_id = f"{document_id}_chunk_{len(chunks)}"
                metadata = ChunkMetadata(
                    chunk_id=chunk_id,
                    source_document=document_id,
                    chunk_index=len(chunks),
                    total_chunks=0,
                    start_position=chunk_start_pos,
                    end_position=end_pos,
                    chunk_size=len(chunk_text),
                    strategy=ChunkingStrategy.PARAGRAPH_BASED,
                    word_count=self._count_words(chunk_text),
                    char_count=len(chunk_text),
                    token_count=self._estimate_tokens(chunk_text),
                )

                chunks.append(TextChunk(text=chunk_text, metadata=metadata))

                # Keep overlap paragraphs (char-based estimate, not tokenizer)
                overlap_paragraphs = []
                overlap_chars = 0
                overlap_token_budget = self.chunk_overlap * self._CHARS_PER_TOKEN
                for para in reversed(current_chunk):
                    para_chars = len(para)
                    if overlap_chars + para_chars <= overlap_token_budget:
                        overlap_paragraphs.insert(0, para)
                        overlap_chars += para_chars
                    else:
                        break

                current_chunk = overlap_paragraphs
                current_tokens = sum(self._fast_token_estimate(p) for p in overlap_paragraphs)
                if overlap_paragraphs:
                    chunk_start_pos = text.find(overlap_paragraphs[0], chunk_start_pos)
                    if chunk_start_pos == -1:
                        chunk_start_pos = end_pos
                else:
                    chunk_start_pos = end_pos

            if len(chunks) >= self.max_chunks:
                logger.warning(
                    "max_chunks_reached",
                    document_id=document_id,
                    max_chunks=self.max_chunks,
                )
                break

        # Add remaining paragraphs
        if current_chunk:
            chunk_text = '\n\n'.join(current_chunk)

            if len(chunk_text.strip()) >= self.min_chunk_size * 4:
                chunk_id = f"{document_id}_chunk_{len(chunks)}"
                metadata = ChunkMetadata(
                    chunk_id=chunk_id,
                    source_document=document_id,
                    chunk_index=len(chunks),
                    total_chunks=0,
                    start_position=chunk_start_pos,
                    end_position=chunk_start_pos + len(chunk_text),
                    chunk_size=len(chunk_text),
                    strategy=ChunkingStrategy.PARAGRAPH_BASED,
                    word_count=self._count_words(chunk_text),
                    char_count=len(chunk_text),
                    token_count=self._estimate_tokens(chunk_text),
                )

                chunks.append(TextChunk(text=chunk_text, metadata=metadata))

        # Update total chunks
        for chunk in chunks:
            chunk.metadata.total_chunks = len(chunks)

        return chunks
    
    def _chunk_header_based(
        self,
        text: str,
        document_id: str,
    ) -> List[TextChunk]:
        """
        Chunk text using header-based strategy.

        Args:
            text: Text to chunk
            document_id: Document identifier

        Returns:
            List of text chunks
        """
        headers = self._extract_headers(text)
        chunks = []

        if not headers:
            # No headers found, fall back to paragraph-based
            return self._chunk_paragraph_based(text, document_id)

        # Create chunks based on headers
        for i, (header, position) in enumerate(headers):
            # Get text between this header and next header
            start = position
            end = headers[i + 1][1] if i + 1 < len(headers) else len(text)
            section_text = text[start:end].strip()

            if not section_text:
                continue

            # If section is too large, chunk it further
            section_tokens = self._fast_token_estimate(section_text)
            if section_tokens > self.max_chunk_size:
                # Use sentence-based chunking for large sections, passing current chunk count
                section_chunks = self._chunk_sentence_based(section_text, document_id, start_index=len(chunks))

                # Update header for all chunks in this section
                for chunk in section_chunks:
                    chunk.metadata.header = header
                    chunk.metadata.strategy = ChunkingStrategy.HEADER_BASED

                chunks.extend(section_chunks)
            elif section_tokens < self.min_chunk_size:
                # Merge tiny sections (bare headers) into previous chunk
                if chunks:
                    # Append to previous chunk text
                    prev = chunks[-1]
                    merged_text = prev.text + "\n\n" + section_text
                    prev.text = merged_text
                    prev.metadata.end_position = end
                    prev.metadata.chunk_size = len(merged_text)
                    prev.metadata.word_count = self._count_words(merged_text)
                    prev.metadata.char_count = len(merged_text)
                    prev.metadata.token_count = self._estimate_tokens(merged_text)
                # If this is the first section and it's tiny, merge into next
                # For now, skip and let it be added to the next section
                # (will be handled when next section becomes a chunk)
            else:
                chunk_id = f"{document_id}_chunk_{len(chunks)}"
                metadata = ChunkMetadata(
                    chunk_id=chunk_id,
                    source_document=document_id,
                    chunk_index=len(chunks),
                    total_chunks=0,
                    start_position=start,
                    end_position=end,
                    chunk_size=len(section_text),
                    strategy=ChunkingStrategy.HEADER_BASED,
                    section=header,
                    header=header,
                    word_count=self._count_words(section_text),
                    char_count=len(section_text),
                    token_count=section_tokens,
                )

                chunks.append(TextChunk(text=section_text, metadata=metadata))

            if len(chunks) >= self.max_chunks:
                logger.warning(
                    "max_chunks_reached",
                    document_id=document_id,
                    max_chunks=self.max_chunks,
                )
                break

        # Update total chunks
        for chunk in chunks:
            chunk.metadata.total_chunks = len(chunks)

        return chunks
    
    def _chunk_semantic(
        self,
        text: str,
        document_id: str,
    ) -> List[TextChunk]:
        """
        Chunk text using semantic strategy (intelligent combination).
        
        Args:
            text: Text to chunk
            document_id: Document identifier
            
        Returns:
            List of text chunks
        """
        # Try header-based first
        chunks = self._chunk_header_based(text, document_id)

        # If header-based didn't produce good chunks, fall back to paragraph-based
        if not chunks or len(chunks) < 2:
            chunks = self._chunk_paragraph_based(text, document_id)

        # If paragraph-based also didn't produce good chunks, fall back to sentence-based
        if not chunks or len(chunks) < 2:
            chunks = self._chunk_sentence_based(text, document_id)

        return chunks
    
    async def chunk(
        self,
        text: str,
        document_id: str,
        strategy: Optional[ChunkingStrategy] = None,
    ) -> List[TextChunk]:
        """
        Chunk text using specified strategy.
        
        Args:
            text: Text to chunk
            document_id: Document identifier
            strategy: Chunking strategy (uses default if not specified)
            
        Returns:
            List of text chunks
            
        Raises:
            ChunkingCancelledError: If chunking is cancelled
            ChunkingTimeoutError: If chunking times out
            ChunkingLimitExceededError: If limits are exceeded
        """
        # Check cancellation
        if self._cancelled:
            raise ChunkingCancelledError("Chunking was cancelled")
        
        # Validate input
        if not text or not text.strip():
            logger.warning("empty_text_skipped", document_id=document_id)
            self._stats.documents_skipped += 1
            return []
        
        # Use default strategy if not specified
        strategy = strategy or self.default_strategy
        
        logger.info(
            "chunking_document",
            document_id=document_id,
            strategy=strategy.value,
            text_length=len(text),
        )
        
        # Update stats
        self._stats.total_documents += 1
        
        # Chunk with timeout
        start_time = time.time()
        
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(self._chunk_with_strategy, text, document_id, strategy),
                timeout=self.timeout_seconds,
            )
            
            # Update stats
            chunking_time = time.time() - start_time
            self._stats.chunking_time_seconds += chunking_time
            self._stats.documents_chunked += 1
            self._stats.total_chunks += len(result)
            self._stats.total_chars += sum(len(chunk.text) for chunk in result)
            self._stats.total_words += sum(chunk.metadata.word_count or 0 for chunk in result)
            self._stats.total_tokens += sum(chunk.metadata.token_count or 0 for chunk in result)
            
            logger.info(
                "document_chunked_successfully",
                document_id=document_id,
                chunk_count=len(result),
                chunking_time_seconds=chunking_time,
            )
            
            return result
            
        except asyncio.TimeoutError:
            self._stats.documents_failed += 1
            self._stats.errors.append(f"Chunking timeout for {document_id}")
            raise ChunkingTimeoutError(f"Chunking timeout after {self.timeout_seconds}s")
            
        except Exception as e:
            self._stats.documents_failed += 1
            self._stats.errors.append(f"Chunking error for {document_id}: {str(e)}")
            logger.error("chunking_failed", document_id=document_id, error=str(e))
            raise
    
    def _chunk_with_strategy(
        self,
        text: str,
        document_id: str,
        strategy: ChunkingStrategy,
    ) -> List[TextChunk]:
        """
        Chunk text using specified strategy (synchronous).
        
        Args:
            text: Text to chunk
            document_id: Document identifier
            strategy: Chunking strategy
            
        Returns:
            List of text chunks
        """
        if strategy == ChunkingStrategy.FIXED_SIZE:
            return self._chunk_fixed_size(text, document_id)
        elif strategy == ChunkingStrategy.SENTENCE_BASED:
            return self._chunk_sentence_based(text, document_id)
        elif strategy == ChunkingStrategy.PARAGRAPH_BASED:
            return self._chunk_paragraph_based(text, document_id)
        elif strategy == ChunkingStrategy.HEADER_BASED:
            return self._chunk_header_based(text, document_id)
        elif strategy == ChunkingStrategy.SEMANTIC:
            return self._chunk_semantic(text, document_id)
        else:
            raise ValueError(f"Unknown chunking strategy: {strategy}")


class AsyncChunkingPool:
    """
    High-performance async chunking pool for concurrent document chunking.
    
    Features:
    - Configurable worker pool with thread pool executor
    - Progress tracking and statistics
    - Cancellation support
    - Resource management and cleanup
    - Batch processing with chunking
    """
    
    def __init__(
        self,
        max_workers: int = DEFAULT_WORKERS,
        chunker_config: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Callable[[ChunkingProgress], None]] = None,
    ):
        """
        Initialize chunking pool.
        
        Args:
            max_workers: Maximum number of concurrent chunkers
            chunker_config: Configuration for SemanticChunker
            progress_callback: Optional progress callback
        """
        self.max_workers = max_workers
        self.chunker_config = chunker_config or {}
        self.progress_callback = progress_callback
        
        # Create thread pool executor for CPU-bound operations
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        
        # Create chunker
        self.chunker = SemanticChunker(**self.chunker_config)
        
        # Progress tracking
        self._current_document = 0
        self._total_documents = 0
        self._current_chunk = 0
        self._total_chunks = 0
        self._start_time = 0.0
        self._last_progress_time = 0.0
        
        logger.info(
            "chunking_pool_initialized",
            max_workers=max_workers,
            chunker_config=chunker_config,
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing chunking operation."""
        logger.info("chunking_pool_cancelled")
        self.chunker.cancel()
    
    def get_stats(self) -> ChunkingStats:
        """Get chunking statistics."""
        return self.chunker.get_stats()
    
    async def chunk(
        self,
        text: str,
        document_id: str,
        strategy: Optional[ChunkingStrategy] = None,
    ) -> List[TextChunk]:
        """
        Chunk a document with pool limiting.
        
        Args:
            text: Text to chunk
            document_id: Document identifier
            strategy: Chunking strategy
            
        Returns:
            List of text chunks
        """
        return await self.chunker.chunk(text, document_id, strategy)
    
    async def chunk_batch(
        self,
        documents: List[Tuple[str, str]],
        chunk_size: int = 100,
    ) -> List[List[TextChunk]]:
        """
        Chunk multiple documents concurrently with progress tracking.
        
        Args:
            documents: List of (text, document_id) tuples
            chunk_size: Number of documents to process in each chunk
            
        Returns:
            List of chunked documents
        """
        self._total_documents = len(documents)
        self._current_document = 0
        self._current_chunk = 0
        self._total_chunks = 0
        self._start_time = time.time()
        
        logger.info(
            "batch_chunking_started",
            total_documents=self._total_documents,
            chunk_size=chunk_size,
        )
        
        results = []
        
        # Process documents in chunks
        for i in range(0, len(documents), chunk_size):
            if self.chunker._cancelled:
                raise ChunkingCancelledError("Chunking was cancelled")
            
            chunk = documents[i:i + chunk_size]
            
            # Chunk chunk concurrently
            chunk_results = await asyncio.gather(
                *[self.chunk(text, doc_id) for text, doc_id in chunk],
                return_exceptions=True,
            )
            
            # Handle exceptions
            for result in chunk_results:
                if isinstance(result, Exception):
                    logger.error("chunking_exception_in_batch", error=str(result))
                    results.append([])
                else:
                    results.append(result)
                    self._current_chunk += len(result)
                    self._total_chunks += len(result)
            
            # Update progress (always update for the last chunk)
            self._current_document = len(results)
            is_last_chunk = (i + chunk_size) >= len(documents)
            if is_last_chunk:
                self._update_progress(force=True)
            else:
                self._update_progress()
        
        logger.info(
            "batch_chunking_completed",
            total_documents=len(results),
            total_chunks=self._total_chunks,
            chunking_time_seconds=time.time() - self._start_time,
        )
        
        return results
    
    def _update_progress(self, force: bool = False) -> None:
        """
        Update progress information.
        
        Args:
            force: Force update even if throttled
        """
        if not self.progress_callback:
            return
        
        # Throttle progress updates (max once per second)
        now = time.time()
        if not force and now - self._last_progress_time < 1.0:
            return
        
        self._last_progress_time = now
        
        elapsed = now - self._start_time
        percent = (self._current_document / self._total_documents * 100) if self._total_documents > 0 else 0
        remaining = (elapsed / self._current_document * (self._total_documents - self._current_document)) if self._current_document > 0 else 0
        
        stats = self.chunker.get_stats()
        
        progress = ChunkingProgress(
            current_document=self._current_document,
            total_documents=self._total_documents,
            current_chunk=self._current_chunk,
            total_chunks=self._total_chunks,
            current_document_path="",
            percent_complete=percent,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=remaining,
            documents_chunked=stats.documents_chunked,
            documents_failed=stats.documents_failed,
            documents_skipped=stats.documents_skipped,
            total_chunks_created=self._total_chunks,
        )
        
        logger.debug(f"Progress update: {progress}")
        
        try:
            self.progress_callback(progress)
        except Exception as e:
            logger.warning(f"Error in progress callback: {e}")
    
    async def __aenter__(self):
        """Async context manager entry."""
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Async context manager exit."""
        self._executor.shutdown(wait=True)
        logger.info("chunking_pool_shutdown")
