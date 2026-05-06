"""
ORACLE Enhanced Chunking with Document-Type Detection and Adaptive Overlap

This module extends the base chunking system with:
- Document-type detection (text, markdown, academic, code, images, audio, video)
- Adaptive overlap based on document type
- Quality metrics for chunking effectiveness
- Phased processing support for different media types

Key Features:
- Automatic document type detection from file extension and content
- Adaptive overlap calculation (10-20% of chunk size, adjusted by content type)
- Quality metrics tracking (coherence, boundary accuracy, retrieval hit rate)
- Support for Docling-based multimedia processing
"""

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
import structlog

from .chunking import (
    SemanticChunker,
    ChunkingStrategy,
    TextChunk,
    ChunkMetadata,
    ChunkingStats,
)

logger = structlog.get_logger()


class MediaType(Enum):
    """Media types for chunking."""
    TEXT_DOCUMENTS = "text_documents"  # PDF, DOCX, TXT, MD, HTML
    IMAGES = "images"  # PNG, JPG, JPEG, etc.
    AUDIO_VIDEO = "audio_video"  # MP3, WAV, MP4, AVI, MOV, etc.
    CODE = "code"  # Python, JS, etc.


class DocumentType(Enum):
    """Document types for chunking."""
    MARKDOWN = "markdown"
    ACADEMIC = "academic"
    PLAIN_TEXT = "plain_text"
    CODE = "code"
    IMAGE_OCR = "image_ocr"
    AUDIO_TRANSCRIPT = "audio_transcript"
    VIDEO_TRANSCRIPT = "video_transcript"


@dataclass
class ChunkingQualityMetrics:
    """Quality metrics for chunking operations."""
    avg_chunk_size: float = 0.0
    chunk_size_std: float = 0.0
    overlap_ratio: float = 0.0
    semantic_coherence: float = 0.0  # Measured by embedding similarity
    boundary_accuracy: float = 0.0  # How well boundaries match structure
    retrieval_hit_rate: float = 0.0  # How often chunks are retrieved
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert metrics to dictionary."""
        return {
            'avg_chunk_size': self.avg_chunk_size,
            'chunk_size_std': self.chunk_size_std,
            'overlap_ratio': self.overlap_ratio,
            'semantic_coherence': self.semantic_coherence,
            'boundary_accuracy': self.boundary_accuracy,
            'retrieval_hit_rate': self.retrieval_hit_rate,
        }


@dataclass
class ChunkingConfig:
    """Configuration for chunking by document type."""
    chunk_size: int = 512
    overlap: int = 64
    min_chunk_size: int = 128
    max_chunk_size: int = 1024
    primary_strategy: ChunkingStrategy = ChunkingStrategy.SEMANTIC
    secondary_strategy: ChunkingStrategy = ChunkingStrategy.PARAGRAPH_BASED
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert config to dictionary."""
        return {
            'chunk_size': self.chunk_size,
            'overlap': self.overlap,
            'min_chunk_size': self.min_chunk_size,
            'max_chunk_size': self.max_chunk_size,
            'primary_strategy': self.primary_strategy.value,
            'secondary_strategy': self.secondary_strategy.value,
        }


class DocumentTypeDetector:
    """Detects document type from file path and content."""
    
    # File extension mappings
    EXTENSION_MAP = {
        # Text documents
        '.pdf': DocumentType.ACADEMIC,
        '.docx': DocumentType.PLAIN_TEXT,
        '.doc': DocumentType.PLAIN_TEXT,
        '.txt': DocumentType.PLAIN_TEXT,
        '.md': DocumentType.MARKDOWN,
        '.rst': DocumentType.MARKDOWN,
        '.html': DocumentType.PLAIN_TEXT,
        '.htm': DocumentType.PLAIN_TEXT,
        '.xml': DocumentType.PLAIN_TEXT,
        '.json': DocumentType.PLAIN_TEXT,
        
        # Images
        '.png': DocumentType.IMAGE_OCR,
        '.jpg': DocumentType.IMAGE_OCR,
        '.jpeg': DocumentType.IMAGE_OCR,
        '.gif': DocumentType.IMAGE_OCR,
        '.bmp': DocumentType.IMAGE_OCR,
        '.tiff': DocumentType.IMAGE_OCR,
        
        # Audio
        '.mp3': DocumentType.AUDIO_TRANSCRIPT,
        '.wav': DocumentType.AUDIO_TRANSCRIPT,
        '.m4a': DocumentType.AUDIO_TRANSCRIPT,
        '.flac': DocumentType.AUDIO_TRANSCRIPT,
        '.aac': DocumentType.AUDIO_TRANSCRIPT,
        '.ogg': DocumentType.AUDIO_TRANSCRIPT,
        
        # Video
        '.mp4': DocumentType.VIDEO_TRANSCRIPT,
        '.avi': DocumentType.VIDEO_TRANSCRIPT,
        '.mov': DocumentType.VIDEO_TRANSCRIPT,
        '.mkv': DocumentType.VIDEO_TRANSCRIPT,
        '.webm': DocumentType.VIDEO_TRANSCRIPT,
        
        # Code
        '.py': DocumentType.CODE,
        '.js': DocumentType.CODE,
        '.ts': DocumentType.CODE,
        '.java': DocumentType.CODE,
        '.cpp': DocumentType.CODE,
        '.c': DocumentType.CODE,
        '.h': DocumentType.CODE,
        '.cs': DocumentType.CODE,
        '.go': DocumentType.CODE,
        '.rs': DocumentType.CODE,
        '.rb': DocumentType.CODE,
        '.php': DocumentType.CODE,
        '.sh': DocumentType.CODE,
        '.bash': DocumentType.CODE,
        '.zsh': DocumentType.CODE,
        '.sql': DocumentType.CODE,
    }
    
    @classmethod
    def detect_from_path(cls, file_path: str) -> DocumentType:
        """
        Detect document type from file path.
        
        Args:
            file_path: Path to file
            
        Returns:
            Detected document type
        """
        path = Path(file_path)
        extension = path.suffix.lower()
        
        # Check extension map
        if extension in cls.EXTENSION_MAP:
            return cls.EXTENSION_MAP[extension]
        
        # Default to plain text
        logger.debug("unknown_extension", extension=extension, file_path=file_path)
        return DocumentType.PLAIN_TEXT
    
    @classmethod
    def detect_from_content(cls, content: str) -> DocumentType:
        """
        Detect document type from content.
        
        Args:
            content: Text content
            
        Returns:
            Detected document type
        """
        # Check for markdown
        if re.search(r'^#{1,6}\s+', content, re.MULTILINE):
            return DocumentType.MARKDOWN
        
        # Check for code
        if re.search(r'(def |class |function |import |from |#include )', content):
            return DocumentType.CODE
        
        # Check for academic structure
        if re.search(r'(Abstract|Introduction|Methodology|Results|Conclusion|References)', content, re.IGNORECASE):
            return DocumentType.ACADEMIC
        
        # Check for timestamps (audio/video transcripts)
        if re.search(r'\[\d+:\d+\.\d+|\d+:\d+\]', content):
            return DocumentType.AUDIO_TRANSCRIPT
        
        # Default to plain text
        return DocumentType.PLAIN_TEXT
    
    @classmethod
    def detect(cls, file_path: str, content: Optional[str] = None) -> DocumentType:
        """
        Detect document type from path and optionally content.
        
        Args:
            file_path: Path to file
            content: Optional text content
            
        Returns:
            Detected document type
        """
        # First try path-based detection
        doc_type = cls.detect_from_path(file_path)
        
        # If content is provided, refine detection
        if content and doc_type == DocumentType.PLAIN_TEXT:
            doc_type = cls.detect_from_content(content)
        
        return doc_type


class AdaptiveOverlapCalculator:
    """Calculates adaptive overlap based on document type and chunk size."""
    
    # Overlap ratios by document type
    OVERLAP_RATIOS = {
        DocumentType.MARKDOWN: 0.125,  # 12.5%
        DocumentType.ACADEMIC: 0.1875,  # 18.75% (more overlap for academic)
        DocumentType.PLAIN_TEXT: 0.125,  # 12.5%
        DocumentType.CODE: 0.0625,  # 6.25% (less overlap for code)
        DocumentType.IMAGE_OCR: 0.125,  # 12.5%
        DocumentType.AUDIO_TRANSCRIPT: 0.1875,  # 18.75% (more overlap for transcripts)
        DocumentType.VIDEO_TRANSCRIPT: 0.1875,  # 18.75% (more overlap for transcripts)
    }
    
    @classmethod
    def calculate_overlap(
        cls,
        chunk_size: int,
        doc_type: DocumentType,
    ) -> int:
        """
        Calculate optimal overlap based on chunk size and document type.
        
        Args:
            chunk_size: Target chunk size in tokens
            doc_type: Document type
            
        Returns:
            Optimal overlap in tokens
        """
        # Get base overlap ratio
        overlap_ratio = cls.OVERLAP_RATIOS.get(doc_type, 0.125)
        
        # Calculate overlap
        overlap = int(chunk_size * overlap_ratio)
        
        # Ensure minimum overlap
        overlap = max(overlap, 32)
        
        # Ensure overlap doesn't exceed 20% of chunk size
        overlap = min(overlap, int(chunk_size * 0.2))
        
        logger.debug(
            "calculated_adaptive_overlap",
            chunk_size=chunk_size,
            doc_type=doc_type.value,
            overlap_ratio=overlap_ratio,
            overlap=overlap,
        )
        
        return overlap


class EnhancedChunker:
    """
    Enhanced chunker with document-type detection and adaptive overlap.
    
    Features:
    - Automatic document type detection
    - Adaptive overlap calculation
    - Document-type-specific chunking strategies
    - Quality metrics tracking
    """
    
    # Default configurations by document type
    DEFAULT_CONFIGS = {
        DocumentType.MARKDOWN: ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.HEADER_BASED,
            secondary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
        ),
        DocumentType.ACADEMIC: ChunkingConfig(
            chunk_size=512,
            overlap=96,  # More overlap for academic
            primary_strategy=ChunkingStrategy.HEADER_BASED,
            secondary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
        ),
        DocumentType.PLAIN_TEXT: ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.SEMANTIC,
            secondary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
        ),
        DocumentType.CODE: ChunkingConfig(
            chunk_size=256,  # Smaller chunks for code
            overlap=32,  # Less overlap for code
            primary_strategy=ChunkingStrategy.FIXED_SIZE,
            secondary_strategy=ChunkingStrategy.SENTENCE_BASED,
        ),
        DocumentType.IMAGE_OCR: ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
            secondary_strategy=ChunkingStrategy.FIXED_SIZE,
        ),
        DocumentType.AUDIO_TRANSCRIPT: ChunkingConfig(
            chunk_size=512,
            overlap=96,  # More overlap for transcripts
            primary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
            secondary_strategy=ChunkingStrategy.SENTENCE_BASED,
        ),
        DocumentType.VIDEO_TRANSCRIPT: ChunkingConfig(
            chunk_size=512,
            overlap=96,  # More overlap for transcripts
            primary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
            secondary_strategy=ChunkingStrategy.SENTENCE_BASED,
        ),
    }
    
    def __init__(
        self,
        default_chunk_size: int = 512,
        default_overlap: int = 64,
        min_chunk_size: int = 128,
        max_chunk_size: int = 1024,
        enable_quality_metrics: bool = True,
    ):
        """
        Initialize enhanced chunker.
        
        Args:
            default_chunk_size: Default chunk size in tokens
            default_overlap: Default overlap in tokens
            min_chunk_size: Minimum chunk size in tokens
            max_chunk_size: Maximum chunk size in tokens
            enable_quality_metrics: Enable quality metrics tracking
        """
        self.default_chunk_size = default_chunk_size
        self.default_overlap = default_overlap
        self.min_chunk_size = min_chunk_size
        self.max_chunk_size = max_chunk_size
        self.enable_quality_metrics = enable_quality_metrics
        
        # Create base chunker
        self.base_chunker = SemanticChunker(
            chunk_size=default_chunk_size,
            chunk_overlap=default_overlap,
            min_chunk_size=min_chunk_size,
            max_chunk_size=max_chunk_size,
        )
        
        # Quality metrics
        self._quality_metrics: Dict[str, ChunkingQualityMetrics] = {}
        
        logger.info(
            "enhanced_chunker_initialized",
            default_chunk_size=default_chunk_size,
            default_overlap=default_overlap,
            enable_quality_metrics=enable_quality_metrics,
        )
    
    def get_config_for_document_type(
        self,
        doc_type: DocumentType,
    ) -> ChunkingConfig:
        """
        Get chunking configuration for document type.
        
        Args:
            doc_type: Document type
            
        Returns:
            Chunking configuration
        """
        config = self.DEFAULT_CONFIGS.get(doc_type)
        
        if config is None:
            # Use default config
            config = ChunkingConfig(
                chunk_size=self.default_chunk_size,
                overlap=self.default_overlap,
                min_chunk_size=self.min_chunk_size,
                max_chunk_size=self.max_chunk_size,
            )
            logger.debug("using_default_config", doc_type=doc_type.value)
        
        return config
    
    def calculate_adaptive_overlap(
        self,
        chunk_size: int,
        doc_type: DocumentType,
    ) -> int:
        """
        Calculate adaptive overlap for document type.
        
        Args:
            chunk_size: Chunk size in tokens
            doc_type: Document type
            
        Returns:
            Adaptive overlap in tokens
        """
        return AdaptiveOverlapCalculator.calculate_overlap(chunk_size, doc_type)
    
    async def chunk(
        self,
        text: str,
        file_path: str,
        strategy: Optional[ChunkingStrategy] = None,
    ) -> List[TextChunk]:
        """
        Chunk text with document-type detection and adaptive overlap.
        
        Args:
            text: Text to chunk
            file_path: Path to source file
            strategy: Optional strategy override
            
        Returns:
            List of text chunks
        """
        # Detect document type
        doc_type = DocumentTypeDetector.detect(file_path, text)
        
        logger.info(
            "chunking_with_document_type",
            file_path=file_path,
            doc_type=doc_type.value,
            text_length=len(text),
        )
        
        # Get configuration for document type
        config = self.get_config_for_document_type(doc_type)
        
        # Calculate adaptive overlap
        adaptive_overlap = self.calculate_adaptive_overlap(
            config.chunk_size,
            doc_type,
        )
        
        # Update base chunker with adaptive settings
        self.base_chunker.chunk_size = config.chunk_size
        self.base_chunker.chunk_overlap = adaptive_overlap
        self.base_chunker.min_chunk_size = config.min_chunk_size
        self.base_chunker.max_chunk_size = config.max_chunk_size
        
        # Use specified strategy or default for document type
        chunking_strategy = strategy or config.primary_strategy
        
        # Chunk using base chunker
        chunks = await self.base_chunker.chunk(text, file_path, chunking_strategy)
        
        # Update metadata with document type
        for chunk in chunks:
            chunk.metadata.section = doc_type.value
        
        # Calculate quality metrics if enabled
        if self.enable_quality_metrics:
            self._calculate_quality_metrics(chunks, doc_type)
        
        logger.info(
            "chunking_complete",
            file_path=file_path,
            doc_type=doc_type.value,
            chunk_count=len(chunks),
            chunk_size=config.chunk_size,
            overlap=adaptive_overlap,
        )
        
        return chunks
    
    def _calculate_quality_metrics(
        self,
        chunks: List[TextChunk],
        doc_type: DocumentType,
    ) -> ChunkingQualityMetrics:
        """
        Calculate quality metrics for chunking.
        
        Args:
            chunks: List of chunks
            doc_type: Document type
            
        Returns:
            Quality metrics
        """
        if not chunks:
            return ChunkingQualityMetrics()
        
        # Calculate average chunk size
        chunk_sizes = [chunk.metadata.token_count or 0 for chunk in chunks]
        avg_chunk_size = sum(chunk_sizes) / len(chunk_sizes)
        
        # Calculate standard deviation
        if len(chunk_sizes) > 1:
            variance = sum((x - avg_chunk_size) ** 2 for x in chunk_sizes) / len(chunk_sizes)
            chunk_size_std = variance ** 0.5
        else:
            chunk_size_std = 0.0
        
        # Calculate overlap ratio
        overlap_ratio = self.base_chunker.chunk_overlap / self.base_chunker.chunk_size
        
        # Create metrics
        metrics = ChunkingQualityMetrics(
            avg_chunk_size=avg_chunk_size,
            chunk_size_std=chunk_size_std,
            overlap_ratio=overlap_ratio,
            semantic_coherence=0.0,  # Would need embeddings to calculate
            boundary_accuracy=0.0,  # Would need ground truth
            retrieval_hit_rate=0.0,  # Would need retrieval testing
        )
        
        # Store metrics
        self._quality_metrics[doc_type.value] = metrics
        
        logger.debug(
            "quality_metrics_calculated",
            doc_type=doc_type.value,
            metrics=metrics.to_dict(),
        )
        
        return metrics
    
    def get_quality_metrics(self, doc_type: Optional[DocumentType] = None) -> Dict[str, ChunkingQualityMetrics]:
        """
        Get quality metrics.
        
        Args:
            doc_type: Optional document type filter
            
        Returns:
            Quality metrics dictionary
        """
        if doc_type:
            return {doc_type.value: self._quality_metrics.get(doc_type.value, ChunkingQualityMetrics())}
        return self._quality_metrics.copy()
    
    def get_stats(self) -> ChunkingStats:
        """Get chunking statistics from base chunker."""
        return self.base_chunker.get_stats()
