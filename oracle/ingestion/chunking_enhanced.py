"""
ORACLE Enhanced Chunking with Document-Type Detection and Adaptive Overlap

This module extends the base chunking system with:
- Document-type detection (text, markdown, academic, code, images, audio, video)
- Adaptive overlap based on document type
- Quality metrics for chunking effectiveness
- Phased processing support for different media types
"""

import re
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Optional, Dict, Any, List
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
    TEXT_DOCUMENTS = "text_documents"
    IMAGES = "images"
    AUDIO_VIDEO = "audio_video"
    CODE = "code"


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
    semantic_coherence: float = 0.0
    boundary_accuracy: float = 0.0
    retrieval_hit_rate: float = 0.0
    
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
    
    EXTENSION_MAP = {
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
        '.png': DocumentType.IMAGE_OCR,
        '.jpg': DocumentType.IMAGE_OCR,
        '.jpeg': DocumentType.IMAGE_OCR,
        '.gif': DocumentType.IMAGE_OCR,
        '.bmp': DocumentType.IMAGE_OCR,
        '.tiff': DocumentType.IMAGE_OCR,
        '.mp3': DocumentType.AUDIO_TRANSCRIPT,
        '.wav': DocumentType.AUDIO_TRANSCRIPT,
        '.m4a': DocumentType.AUDIO_TRANSCRIPT,
        '.flac': DocumentType.AUDIO_TRANSCRIPT,
        '.aac': DocumentType.AUDIO_TRANSCRIPT,
        '.ogg': DocumentType.AUDIO_TRANSCRIPT,
        '.mp4': DocumentType.VIDEO_TRANSCRIPT,
        '.avi': DocumentType.VIDEO_TRANSCRIPT,
        '.mov': DocumentType.VIDEO_TRANSCRIPT,
        '.mkv': DocumentType.VIDEO_TRANSCRIPT,
        '.webm': DocumentType.VIDEO_TRANSCRIPT,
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
        """Detect document type from file path."""
        path = Path(file_path)
        extension = path.suffix.lower()
        
        if extension in cls.EXTENSION_MAP:
            return cls.EXTENSION_MAP[extension]
        
        logger.debug("unknown_extension", extension=extension, file_path=file_path)
        return DocumentType.PLAIN_TEXT
    
    @classmethod
    def detect_from_content(cls, content: str) -> DocumentType:
        """Detect document type from content."""
        if re.search(r'^#{1,6}\s+', content, re.MULTILINE):
            return DocumentType.MARKDOWN
        
        if re.search(r'(def |class |function |import |from |#include )', content):
            return DocumentType.CODE
        
        if re.search(r'(Abstract|Introduction|Methodology|Results|Conclusion|References)', content, re.IGNORECASE):
            return DocumentType.ACADEMIC
        
        if re.search(r'\[\d+:\d+\.\d+|\d+:\d+\]', content):
            return DocumentType.AUDIO_TRANSCRIPT
        
        return DocumentType.PLAIN_TEXT
    
    @classmethod
    def detect(cls, file_path: str, content: Optional[str] = None) -> DocumentType:
        """Detect document type from path and optionally content."""
        doc_type = cls.detect_from_path(file_path)
        
        if content and doc_type == DocumentType.PLAIN_TEXT:
            doc_type = cls.detect_from_content(content)
        
        return doc_type


class AdaptiveOverlapCalculator:
    """Calculates adaptive overlap based on document type and chunk size."""
    
    OVERLAP_RATIOS = {
        DocumentType.MARKDOWN: 0.125,
        DocumentType.ACADEMIC: 0.1875,
        DocumentType.PLAIN_TEXT: 0.125,
        DocumentType.CODE: 0.0625,
        DocumentType.IMAGE_OCR: 0.125,
        DocumentType.AUDIO_TRANSCRIPT: 0.1875,
        DocumentType.VIDEO_TRANSCRIPT: 0.1875,
    }
    
    @classmethod
    def calculate_overlap(cls, chunk_size: int, doc_type: DocumentType) -> int:
        """Calculate optimal overlap based on chunk size and document type."""
        overlap_ratio = cls.OVERLAP_RATIOS.get(doc_type, 0.125)
        overlap = int(chunk_size * overlap_ratio)
        overlap = max(overlap, 32)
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
    """Enhanced chunker with document-type detection and adaptive overlap."""
    
    DEFAULT_CONFIGS = {
        DocumentType.MARKDOWN: ChunkingConfig(
            chunk_size=512,
            overlap=64,
            primary_strategy=ChunkingStrategy.HEADER_BASED,
            secondary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
        ),
        DocumentType.ACADEMIC: ChunkingConfig(
            chunk_size=512,
            overlap=96,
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
            chunk_size=256,
            overlap=32,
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
            overlap=96,
            primary_strategy=ChunkingStrategy.PARAGRAPH_BASED,
            secondary_strategy=ChunkingStrategy.SENTENCE_BASED,
        ),
        DocumentType.VIDEO_TRANSCRIPT: ChunkingConfig(
            chunk_size=512,
            overlap=96,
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
        """Initialize enhanced chunker."""
        self.default_chunk_size = default_chunk_size
        self.default_overlap = default_overlap
        self.min_chunk_size = min_chunk_size
        self.max_chunk_size = max_chunk_size
        self.enable_quality_metrics = enable_quality_metrics
        
        self.base_chunker = SemanticChunker(
            chunk_size=default_chunk_size,
            chunk_overlap=default_overlap,
            min_chunk_size=min_chunk_size,
            max_chunk_size=max_chunk_size,
        )
        
        self._quality_metrics: Dict[str, ChunkingQualityMetrics] = {}
        
        logger.info(
            "enhanced_chunker_initialized",
            default_chunk_size=default_chunk_size,
            default_overlap=default_overlap,
            enable_quality_metrics=enable_quality_metrics,
        )
    
    def get_config_for_document_type(self, doc_type: DocumentType) -> ChunkingConfig:
        """Get chunking configuration for document type."""
        config = self.DEFAULT_CONFIGS.get(doc_type)
        
        if config is None:
            config = ChunkingConfig(
                chunk_size=self.default_chunk_size,
                overlap=self.default_overlap,
                min_chunk_size=self.min_chunk_size,
                max_chunk_size=self.max_chunk_size,
            )
            logger.debug("using_default_config", doc_type=doc_type.value)
        
        return config
    
    def calculate_adaptive_overlap(self, chunk_size: int, doc_type: DocumentType) -> int:
        """Calculate adaptive overlap for document type."""
        return AdaptiveOverlapCalculator.calculate_overlap(chunk_size, doc_type)
    
    async def chunk(
        self,
        text: str,
        file_path: str,
        strategy: Optional[ChunkingStrategy] = None,
    ) -> List[TextChunk]:
        """Chunk text with document-type detection and adaptive overlap."""
        doc_type = DocumentTypeDetector.detect(file_path, text)
        
        logger.info(
            "chunking_with_document_type",
            file_path=file_path,
            doc_type=doc_type.value,
            text_length=len(text),
        )
        
        config = self.get_config_for_document_type(doc_type)
        adaptive_overlap = self.calculate_adaptive_overlap(config.chunk_size, doc_type)
        
        self.base_chunker.chunk_size = config.chunk_size
        self.base_chunker.chunk_overlap = adaptive_overlap
        self.base_chunker.min_chunk_size = config.min_chunk_size
        self.base_chunker.max_chunk_size = config.max_chunk_size
        
        chunking_strategy = strategy or config.primary_strategy
        
        chunks = await self.base_chunker.chunk(text, file_path, chunking_strategy)
        
        for chunk in chunks:
            chunk.metadata.section = doc_type.value
        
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
    
    def _calculate_quality_metrics(self, chunks: List[TextChunk], doc_type: DocumentType) -> ChunkingQualityMetrics:
        """Calculate quality metrics for chunking."""
        if not chunks:
            return ChunkingQualityMetrics()
        
        chunk_sizes = [chunk.metadata.token_count or 0 for chunk in chunks]
        avg_chunk_size = sum(chunk_sizes) / len(chunk_sizes)
        
        if len(chunk_sizes) > 1:
            variance = sum((x - avg_chunk_size) ** 2 for x in chunk_sizes) / len(chunk_sizes)
            chunk_size_std = variance ** 0.5
        else:
            chunk_size_std = 0.0
        
        overlap_ratio = self.base_chunker.chunk_overlap / self.base_chunker.chunk_size
        
        metrics = ChunkingQualityMetrics(
            avg_chunk_size=avg_chunk_size,
            chunk_size_std=chunk_size_std,
            overlap_ratio=overlap_ratio,
            semantic_coherence=0.0,
            boundary_accuracy=0.0,
            retrieval_hit_rate=0.0,
        )
        
        self._quality_metrics[doc_type.value] = metrics
        
        logger.debug(
            "quality_metrics_calculated",
            doc_type=doc_type.value,
            metrics=metrics.to_dict(),
        )
        
        return metrics
    
    def get_quality_metrics(self, doc_type: Optional[DocumentType] = None) -> Dict[str, ChunkingQualityMetrics]:
        """Get quality metrics."""
        if doc_type:
            return {doc_type.value: self._quality_metrics.get(doc_type.value, ChunkingQualityMetrics())}
        return self._quality_metrics.copy()
    
    def get_stats(self) -> ChunkingStats:
        """Get chunking statistics from base chunker."""
        return self.base_chunker.get_stats()
