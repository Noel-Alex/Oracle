"""
ORACLE Document Parser (Production Grade)

This module implements high-performance, robust document parsing for the ingestion pipeline
with comprehensive error handling, progress tracking, and resource management.

Key Features:
- Parallel processing with configurable worker pools
- Comprehensive error handling with retry logic
- Progress tracking and statistics
- Resource management and cleanup
- Caching for improved performance
- Support for multiple document types
- Graceful degradation and fallback parsers
"""

import asyncio
import os
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Optional, Dict, Any, List, Callable, Tuple
from dataclasses import dataclass, field
from enum import Enum
import structlog

# Optional imports
try:
    import chardet
    CHARDET_AVAILABLE = True
except ImportError:
    CHARDET_AVAILABLE = False
    chardet = None

logger = structlog.get_logger()


# Constants
DEFAULT_MAX_WORKERS = 4
DEFAULT_MAX_FILE_SIZE_MB = 100
DEFAULT_MAX_PAGES = 1000
DEFAULT_TIMEOUT_SECONDS = 300
DEFAULT_RETRY_ATTEMPTS = 2
DEFAULT_RETRY_DELAY_SECONDS = 1.0

# File extensions by type
PDF_EXTENSIONS = {'.pdf'}
DOCX_EXTENSIONS = {'.docx', '.doc'}
TEXT_EXTENSIONS = {'.txt', '.md', '.rst', '.log', '.csv', '.json', '.xml', '.yaml', '.yml'}
IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif', '.webp'}
VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mov', '.mkv', '.wmv', '.flv', '.webm'}
AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a', '.wma'}

# Encoding fallback list
ENCODING_FALLBACKS = ['utf-8', 'latin-1', 'cp1252', 'iso-8859-1']


class DocumentType(Enum):
    """Supported document types."""
    PDF = "pdf"
    DOCX = "docx"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    TEXT = "text"
    UNKNOWN = "unknown"


class ParserError(Exception):
    """Base exception for parser errors."""
    pass


class ParserCancelledError(ParserError):
    """Exception raised when parsing is cancelled."""
    pass


class ParserTimeoutError(ParserError):
    """Exception raised when parsing times out."""
    pass


class ParserLimitExceededError(ParserError):
    """Exception raised when parser limits are exceeded."""
    pass


@dataclass
class DocumentMetadata:
    """Metadata extracted from a document."""
    file_path: str
    file_type: DocumentType
    file_size: int
    page_count: Optional[int] = None
    title: Optional[str] = None
    author: Optional[str] = None
    created_date: Optional[str] = None
    modified_date: Optional[str] = None
    language: Optional[str] = None
    encoding: Optional[str] = None
    word_count: Optional[int] = None
    char_count: Optional[int] = None


@dataclass
class ExtractedImage:
    """Extracted image from a document."""
    page_number: int
    image_index: int
    format: str
    width: Optional[int] = None
    height: Optional[int] = None
    data: Optional[bytes] = None
    description: Optional[str] = None


@dataclass
class ExtractedTable:
    """Extracted table from a document."""
    page_number: int
    table_index: int
    rows: List[List[str]]
    headers: Optional[List[str]] = None
    caption: Optional[str] = None


@dataclass
class ParsedDocument:
    """Result of document parsing."""
    metadata: DocumentMetadata
    content: str
    pages: List[str]  # Content per page
    images: List[ExtractedImage]
    tables: List[ExtractedTable]
    success: bool
    error: Optional[str] = None
    parse_time_seconds: float = 0.0


@dataclass
class ParserProgress:
    """Progress information for parsing operations."""
    current_file: int
    total_files: int
    current_file_path: str
    percent_complete: float
    elapsed_time_seconds: float
    estimated_time_remaining_seconds: float
    files_parsed: int
    files_failed: int
    files_skipped: int


@dataclass
class ParserStats:
    """Statistics for parsing operations."""
    total_files: int = 0
    files_parsed: int = 0
    files_failed: int = 0
    files_skipped: int = 0
    total_pages: int = 0
    total_images: int = 0
    total_tables: int = 0
    total_size_bytes: int = 0
    total_content_chars: int = 0
    parse_time_seconds: float = 0.0
    errors: List[str] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert stats to dictionary."""
        return {
            'total_files': self.total_files,
            'files_parsed': self.files_parsed,
            'files_failed': self.files_failed,
            'files_skipped': self.files_skipped,
            'total_pages': self.total_pages,
            'total_images': self.total_images,
            'total_tables': self.total_tables,
            'total_size_bytes': self.total_size_bytes,
            'total_content_chars': self.total_content_chars,
            'parse_time_seconds': self.parse_time_seconds,
            'throughput_files_per_sec': self.files_parsed / self.parse_time_seconds if self.parse_time_seconds > 0 else 0,
            'throughput_pages_per_sec': self.total_pages / self.parse_time_seconds if self.parse_time_seconds > 0 else 0,
            'throughput_chars_per_sec': self.total_content_chars / self.parse_time_seconds if self.parse_time_seconds > 0 else 0,
            'error_count': len(self.errors),
            'errors': self.errors[:10],  # First 10 errors
        }


class DocumentParser:
    """
    High-performance document parser supporting multiple file types.
    
    Features:
    - Multiple parser backends (Docling, PyMuPDF, python-docx)
    - Comprehensive error handling with retry logic
    - Resource management and cleanup
    - Progress tracking and statistics
    - Configurable limits and timeouts
    - Graceful degradation and fallback parsers
    """
    
    def __init__(
        self,
        use_fallback: bool = True,
        max_file_size_mb: Optional[int] = DEFAULT_MAX_FILE_SIZE_MB,
        max_pages: Optional[int] = DEFAULT_MAX_PAGES,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
    ):
        """
        Initialize document parser.
        
        Args:
            use_fallback: Whether to use fallback parsers
            max_file_size_mb: Maximum file size in MB
            max_pages: Maximum number of pages to parse
            timeout_seconds: Timeout for parsing operations
            retry_attempts: Number of retry attempts for failed parsing
            retry_delay_seconds: Delay between retry attempts
        """
        self.use_fallback = use_fallback
        self.max_file_size_bytes = max_file_size_mb * 1024 * 1024 if max_file_size_mb else None
        self.max_pages = max_pages
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = retry_attempts
        self.retry_delay_seconds = retry_delay_seconds
        
        # Check parser availability
        self._docling_available = self._check_docling()
        self._liteparse_available = self._check_liteparse()
        self._docx_available = self._check_docx()
        
        # Statistics
        self._stats = ParserStats()
        self._cancelled = False
        
        logger.info(
            "document_parser_initialized",
            docling_available=self._docling_available,
            liteparse_available=self._liteparse_available,
            docx_available=self._docx_available,
            use_fallback=use_fallback,
            max_file_size_mb=max_file_size_mb,
            max_pages=max_pages,
            timeout_seconds=timeout_seconds,
            retry_attempts=retry_attempts,
        )
    
    def _check_docling(self) -> bool:
        """Check if Docling is available."""
        try:
            import docling
            return True
        except ImportError:
            logger.warning("docling_not_available")
            return False
    
    def _check_liteparse(self) -> bool:
        """Check if LiteParse (PyMuPDF) is available."""
        try:
            import pymupdf
            return True
        except ImportError:
            logger.warning("liteparse_not_available")
            return False
    
    def _check_docx(self) -> bool:
        """Check if python-docx is available."""
        try:
            import docx
            return True
        except ImportError:
            logger.warning("docx_not_available")
            return False
    
    def cancel(self) -> None:
        """Cancel the ongoing parsing operation."""
        logger.info("document_parser_cancelled")
        self._cancelled = True
    
    def get_stats(self) -> ParserStats:
        """Get parsing statistics."""
        return self._stats
    
    @lru_cache(maxsize=10000)
    def detect_document_type(self, file_path: str) -> DocumentType:
        """
        Detect document type from file extension (cached).
        
        Args:
            file_path: Path to the file
            
        Returns:
            Document type
        """
        path = Path(file_path)
        suffix = path.suffix.lower()
        
        type_map = {
            **{ext: DocumentType.PDF for ext in PDF_EXTENSIONS},
            **{ext: DocumentType.DOCX for ext in DOCX_EXTENSIONS},
            **{ext: DocumentType.TEXT for ext in TEXT_EXTENSIONS},
            **{ext: DocumentType.IMAGE for ext in IMAGE_EXTENSIONS},
            **{ext: DocumentType.VIDEO for ext in VIDEO_EXTENSIONS},
            **{ext: DocumentType.AUDIO for ext in AUDIO_EXTENSIONS},
        }
        
        return type_map.get(suffix, DocumentType.UNKNOWN)
    
    def _validate_file(self, file_path: str) -> Tuple[bool, Optional[str]]:
        """
        Validate file before parsing.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Tuple of (is_valid, error_message)
        """
        path = Path(file_path)
        
        # Check if file exists
        if not path.exists():
            return False, f"File not found: {file_path}"
        
        # Check if it's a file
        if not path.is_file():
            return False, f"Not a file: {file_path}"
        
        # Check file size
        try:
            file_size = path.stat().st_size
            if self.max_file_size_bytes and file_size > self.max_file_size_bytes:
                return False, f"File size {file_size} exceeds limit {self.max_file_size_bytes}"
        except OSError as e:
            return False, f"Error getting file size: {e}"
        
        return True, None
    
    async def parse(self, file_path: str) -> ParsedDocument:
        """
        Parse a document with retry logic and error handling.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Parsed document
            
        Raises:
            ParserCancelledError: If parsing is cancelled
            ParserTimeoutError: If parsing times out
            ParserLimitExceededError: If limits are exceeded
        """
        # Check cancellation
        if self._cancelled:
            raise ParserCancelledError("Parsing was cancelled")
        
        # Validate file
        is_valid, error_msg = self._validate_file(file_path)
        if not is_valid:
            logger.error("file_validation_failed", file_path=file_path, error=error_msg)
            self._stats.files_skipped += 1
            self._stats.errors.append(error_msg)
            return ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=file_path,
                    file_type=DocumentType.UNKNOWN,
                    file_size=0,
                ),
                content="",
                pages=[],
                images=[],
                tables=[],
                success=False,
                error=error_msg,
            )
        
        # Detect document type
        doc_type = self.detect_document_type(file_path)
        
        logger.info(
            "parsing_document",
            file_path=file_path,
            doc_type=doc_type.value,
        )
        
        # Update stats
        self._stats.total_files += 1
        file_size = Path(file_path).stat().st_size
        self._stats.total_size_bytes += file_size
        
        # Parse with retry logic
        start_time = time.time()
        last_error = None
        
        for attempt in range(self.retry_attempts + 1):
            try:
                # Parse with timeout
                result = await asyncio.wait_for(
                    self._parse_with_type(file_path, doc_type),
                    timeout=self.timeout_seconds,
                )
                
                # Update stats
                parse_time = time.time() - start_time
                result.parse_time_seconds = parse_time
                
                if result.success:
                    self._stats.files_parsed += 1
                    self._stats.total_pages += result.metadata.page_count or 0
                    self._stats.total_images += len(result.images)
                    self._stats.total_tables += len(result.tables)
                    self._stats.total_content_chars += len(result.content)
                    self._stats.parse_time_seconds += parse_time
                    
                    logger.info(
                        "document_parsed_successfully",
                        file_path=file_path,
                        parse_time_seconds=parse_time,
                        page_count=result.metadata.page_count,
                        image_count=len(result.images),
                        table_count=len(result.tables),
                    )
                else:
                    self._stats.files_failed += 1
                    self._stats.errors.append(result.error or "Unknown error")
                    
                    logger.warning(
                        "document_parse_failed",
                        file_path=file_path,
                        error=result.error,
                        attempt=attempt + 1,
                    )
                
                return result
                
            except asyncio.TimeoutError:
                last_error = f"Parse timeout after {self.timeout_seconds}s"
                logger.warning(
                    "parse_timeout",
                    file_path=file_path,
                    timeout_seconds=self.timeout_seconds,
                    attempt=attempt + 1,
                )
                
                if attempt < self.retry_attempts:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.files_failed += 1
                    self._stats.errors.append(last_error)
                    raise ParserTimeoutError(last_error)
                    
            except Exception as e:
                last_error = str(e)
                logger.error(
                    "parse_exception",
                    file_path=file_path,
                    error=str(e),
                    attempt=attempt + 1,
                )
                
                if attempt < self.retry_attempts:
                    await asyncio.sleep(self.retry_delay_seconds)
                else:
                    self._stats.files_failed += 1
                    self._stats.errors.append(last_error)
                    
                    # Return failed document
                    return ParsedDocument(
                        metadata=DocumentMetadata(
                            file_path=file_path,
                            file_type=doc_type,
                            file_size=file_size,
                        ),
                        content="",
                        pages=[],
                        images=[],
                        tables=[],
                        success=False,
                        error=last_error,
                    )
        
        # Should never reach here
        raise ParserError(f"Failed to parse document: {last_error}")
    
    async def _parse_with_type(self, file_path: str, doc_type: DocumentType) -> ParsedDocument:
        """
        Parse document based on type.
        
        Args:
            file_path: Path to the file
            doc_type: Document type
            
        Returns:
            Parsed document
        """
        if doc_type == DocumentType.PDF:
            return await self._parse_pdf(file_path)
        elif doc_type == DocumentType.DOCX:
            return await self._parse_docx(file_path)
        elif doc_type == DocumentType.TEXT:
            return await self._parse_text(file_path)
        else:
            return await self._parse_generic(file_path, doc_type)
    
    async def _parse_pdf(self, file_path: str) -> ParsedDocument:
        """Parse a PDF document with fallback support.
        
        Strategy: Try lite parse first (fast, no-ocr), fall back to docling if needed.
        Most academic papers have embedded text and don't need OCR.
        """
        # Try lite parse first (fast, no-ocr mode)
        if self._liteparse_available:
            try:
                logger.info("trying_lite_parse_first", file_path=file_path)
                result = await self._parse_pdf_liteparse(file_path)
                
                # Check if lite parse produced meaningful content
                if result.success and result.content and len(result.content.strip()) > 100:
                    logger.info(
                        "lite_parse_successful",
                        file_path=file_path,
                        char_count=len(result.content),
                    )
                    return result
                else:
                    logger.warning(
                        "lite_parse_produced_insufficient_content",
                        file_path=file_path,
                        char_count=len(result.content) if result.content else 0,
                    )
                    # Fall through to docling if available
            except Exception as e:
                logger.warning("lite_parse_failed", file_path=file_path, error=str(e))
                # Fall through to docling if available
        
        # Fall back to docling if available
        if self._docling_available:
            try:
                logger.info("falling_back_to_docling", file_path=file_path)
                return await self._parse_pdf_docling(file_path)
            except Exception as e:
                logger.error("docling_parse_failed", file_path=file_path, error=str(e))
                raise
        else:
            raise RuntimeError("No PDF parser available")
    
    async def _parse_pdf_docling(self, file_path: str) -> ParsedDocument:
        """Parse PDF using Docling with picture description support."""
        try:
            from docling.document_converter import DocumentConverter
            from docling.datamodel import asr_model_specs
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                AsrPipelineOptions, PdfPipelineOptions, smolvlm_picture_description
            )
            from docling.document_converter import AudioFormatOption, PdfFormatOption
            from docling.pipeline.asr_pipeline import AsrPipeline
            
            # Build converter with ASR and picture description options
            asr_options = AsrPipelineOptions()
            asr_options.asr_options = asr_model_specs.WHISPER_TURBO
            
            pdf_options = PdfPipelineOptions()
            pdf_options.do_picture_description = True
            pdf_options.picture_description_options = smolvlm_picture_description
            
            converter = DocumentConverter(
                format_options={
                    InputFormat.AUDIO: AudioFormatOption(
                        pipeline_cls=AsrPipeline,
                        pipeline_options=asr_options,
                    ),
                    InputFormat.PDF: PdfFormatOption(
                        pipeline_options=pdf_options,
                    ),
                }
            )
            
            result = converter.convert(file_path)
            
            content = result.document.export_to_markdown()
            
            # Extract pages
            pages = []
            for i, page in enumerate(result.document.pages):
                if self.max_pages and i >= self.max_pages:
                    logger.warning(
                        "max_pages_reached",
                        file_path=file_path,
                        max_pages=self.max_pages,
                    )
                    break
                page_text = page.export_to_markdown()
                pages.append(page_text)
            
            # Extract metadata
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=Path(file_path).stat().st_size,
                page_count=len(pages),
                title=result.document.title,
                word_count=len(content.split()),
                char_count=len(content),
            )
            
            logger.info(
                "pdf_parsed_docling",
                file_path=file_path,
                page_count=len(pages),
                char_count=len(content),
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True,
            )
        except Exception as e:
            logger.error("docling_parse_failed", file_path=file_path, error=str(e))
            raise
    
    async def _parse_pdf_liteparse(self, file_path: str) -> ParsedDocument:
        """Parse PDF using LiteParse (PyMuPDF)."""
        try:
            import pymupdf
            
            doc = pymupdf.open(file_path)
            pages = []
            content_parts = []
            
            for i, page in enumerate(doc):
                if self.max_pages and i >= self.max_pages:
                    logger.warning(
                        "max_pages_reached",
                        file_path=file_path,
                        max_pages=self.max_pages,
                    )
                    break
                text = page.get_text()
                pages.append(text)
                content_parts.append(text)
            
            content = "\n\n".join(content_parts)
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=Path(file_path).stat().st_size,
                page_count=len(pages),
                word_count=len(content.split()),
                char_count=len(content),
            )
            
            doc.close()
            
            logger.info(
                "pdf_parsed_liteparse",
                file_path=file_path,
                page_count=len(pages),
                char_count=len(content),
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True,
            )
        except Exception as e:
            logger.error("liteparse_parse_failed", file_path=file_path, error=str(e))
            raise
    
    async def _parse_docx(self, file_path: str) -> ParsedDocument:
        """Parse a DOCX document."""
        if not self._docx_available:
            raise RuntimeError("DOCX parser not available")
        
        try:
            from docx import Document
            
            doc = Document(file_path)
            
            # Extract paragraphs
            paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
            content = "\n\n".join(paragraphs)
            
            # Extract tables
            tables = []
            for table_idx, table in enumerate(doc.tables):
                table_data = []
                for row in table.rows:
                    row_data = [cell.text.strip() for cell in row.cells]
                    table_data.append(row_data)
                
                # Extract headers from first row
                headers = table_data[0] if table_data else None
                
                tables.append(
                    ExtractedTable(
                        page_number=0,  # DOCX doesn't have pages
                        table_index=table_idx,
                        rows=table_data,
                        headers=headers,
                    )
                )
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.DOCX,
                file_size=Path(file_path).stat().st_size,
                title=doc.core_properties.title or None,
                author=doc.core_properties.author or None,
                created_date=str(doc.core_properties.created) if doc.core_properties.created else None,
                modified_date=str(doc.core_properties.modified) if doc.core_properties.modified else None,
                word_count=len(content.split()),
                char_count=len(content),
            )
            
            logger.info(
                "docx_parsed",
                file_path=file_path,
                paragraph_count=len(paragraphs),
                table_count=len(tables),
                char_count=len(content),
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=[content],  # DOCX doesn't have pages
                images=[],
                tables=tables,
                success=True,
            )
        except Exception as e:
            logger.error("docx_parse_failed", file_path=file_path, error=str(e))
            raise
    
    async def _parse_text(self, file_path: str) -> ParsedDocument:
        """Parse a text document with encoding detection."""
        try:
            # Read raw data
            with open(file_path, 'rb') as f:
                raw_data = f.read()
            
            # Detect encoding if chardet is available
            encoding = 'utf-8'
            confidence = 0.0
            
            if CHARDET_AVAILABLE:
                detected = chardet.detect(raw_data)
                encoding = detected['encoding'] or 'utf-8'
                confidence = detected['confidence']
                logger.debug(
                    "text_encoding_detected",
                    file_path=file_path,
                    encoding=encoding,
                    confidence=confidence,
                )
            else:
                logger.debug("chardet_not_available_using_utf8", file_path=file_path)
            
            # Try detected encoding first, then fallbacks
            content = None
            for enc in [encoding] + ENCODING_FALLBACKS:
                try:
                    content = raw_data.decode(enc)
                    logger.debug(
                        "text_encoding_success",
                        file_path=file_path,
                        encoding=enc,
                        confidence=confidence,
                    )
                    break
                except (UnicodeDecodeError, LookupError):
                    continue
            
            if content is None:
                raise RuntimeError(f"Failed to decode file with any encoding: {file_path}")
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.TEXT,
                file_size=Path(file_path).stat().st_size,
                encoding=encoding,
                word_count=len(content.split()),
                char_count=len(content),
            )
            
            logger.info(
                "text_parsed",
                file_path=file_path,
                char_count=len(content),
                encoding=encoding,
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=[content],
                images=[],
                tables=[],
                success=True,
            )
        except Exception as e:
            logger.error("text_parse_failed", file_path=file_path, error=str(e))
            raise
    
    async def _parse_generic(self, file_path: str, doc_type: DocumentType) -> ParsedDocument:
        """
        Parse a generic document (audio, video, or image).
        
        Uses Docling's native support for:
        - Audio files (MP3, WAV, FLAC, M4A) via ASR pipeline with Whisper Turbo
        - Video files (MP4, MOV, AVI) via ASR pipeline (audio extracted automatically)
        - Images via OCR and picture description with SmolVLM
        """
        try:
            from docling.document_converter import DocumentConverter
            from docling.datamodel import asr_model_specs
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                AsrPipelineOptions, PdfPipelineOptions, smolvlm_picture_description
            )
            from docling.document_converter import AudioFormatOption, PdfFormatOption
            from docling.pipeline.asr_pipeline import AsrPipeline
            
            # Build converter with ASR and picture description options
            asr_options = AsrPipelineOptions()
            asr_options.asr_options = asr_model_specs.WHISPER_TURBO
            
            pdf_options = PdfPipelineOptions()
            pdf_options.do_picture_description = True
            pdf_options.picture_description_options = smolvlm_picture_description
            
            converter = DocumentConverter(
                format_options={
                    InputFormat.AUDIO: AudioFormatOption(
                        pipeline_cls=AsrPipeline,
                        pipeline_options=asr_options,
                    ),
                    InputFormat.PDF: PdfFormatOption(
                        pipeline_options=pdf_options,
                    ),
                }
            )
            
            logger.info(
                "parsing_with_docling",
                file_path=file_path,
                doc_type=doc_type.value,
            )
            
            result = converter.convert(file_path)
            
            # Check result structure
            logger.debug(
                "docling_result_structure",
                result_type=type(result).__name__,
                has_document=hasattr(result, 'document'),
                document_type=type(result.document).__name__ if hasattr(result, 'document') else None,
            )
            
            # Handle different result structures
            if not hasattr(result, 'document'):
                logger.error(
                    "docling_result_missing_document",
                    file_path=file_path,
                    result_type=type(result).__name__,
                    result=str(result),
                )
                return ParsedDocument(
                    metadata=DocumentMetadata(
                        file_path=file_path,
                        file_type=doc_type,
                        file_size=Path(file_path).stat().st_size,
                    ),
                    content="",
                    pages=[],
                    images=[],
                    tables=[],
                    success=False,
                    error="Result missing document attribute",
                )
            
            # Check if document has export_to_markdown
            if not hasattr(result.document, 'export_to_markdown'):
                logger.error(
                    "docling_document_missing_export",
                    file_path=file_path,
                    document_type=type(result.document).__name__,
                    document=str(result.document),
                )
                return ParsedDocument(
                    metadata=DocumentMetadata(
                        file_path=file_path,
                        file_type=doc_type,
                        file_size=Path(file_path).stat().st_size,
                    ),
                    content="",
                    pages=[],
                    images=[],
                    tables=[],
                    success=False,
                    error="Document missing export_to_markdown method",
                )
            
            content = result.document.export_to_markdown()
            
            # Extract pages (for images) or segments (for audio/video)
            pages = []
            if result.document.pages:
                for i, page in enumerate(result.document.pages):
                    if self.max_pages and i >= self.max_pages:
                        logger.warning(
                            "max_pages_reached",
                            file_path=file_path,
                            max_pages=self.max_pages,
                        )
                        break
                    
                    # Check if page has export_to_markdown
                    if not hasattr(page, 'export_to_markdown'):
                        logger.warning(
                            "page_missing_export_method",
                            file_path=file_path,
                            page_index=i,
                            page_type=type(page).__name__,
                        )
                        continue
                    
                    page_text = page.export_to_markdown()
                    pages.append(page_text)
            else:
                # For audio/video, treat entire content as one "page"
                pages = [content]
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=doc_type,
                file_size=Path(file_path).stat().st_size,
                page_count=len(pages),
                word_count=len(content.split()),
                char_count=len(content),
            )
            
            logger.info(
                "generic_parsed_docling",
                file_path=file_path,
                doc_type=doc_type.value,
                content_length=len(content),
                page_count=len(pages),
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True,
            )
        except Exception as e:
            logger.error(
                "docling_generic_parse_failed",
                file_path=file_path,
                doc_type=doc_type.value,
                error=str(e),
            )
            return ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=file_path,
                    file_type=doc_type,
                    file_size=Path(file_path).stat().st_size,
                ),
                content="",
                pages=[],
                images=[],
                tables=[],
                success=False,
                error=str(e),
            )


class AsyncParserPool:
    """
    High-performance async parser pool for concurrent document parsing.
    
    Features:
    - Configurable worker pool with thread pool executor
    - Progress tracking and statistics
    - Cancellation support
    - Resource management and cleanup
    - Batch processing with chunking
    """
    
    def __init__(
        self,
        max_workers: int = DEFAULT_MAX_WORKERS,
        parser_config: Optional[Dict[str, Any]] = None,
        progress_callback: Optional[Callable[[ParserProgress], None]] = None,
    ):
        """
        Initialize parser pool.
        
        Args:
            max_workers: Maximum number of concurrent parsers
            parser_config: Configuration for DocumentParser
            progress_callback: Optional progress callback
        """
        self.max_workers = max_workers
        self.parser_config = parser_config or {}
        self.progress_callback = progress_callback
        
        # Create thread pool executor for CPU-bound operations
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        
        # Create parser
        self.parser = DocumentParser(**self.parser_config)
        
        # Progress tracking
        self._current_file = 0
        self._total_files = 0
        self._start_time = 0.0
        self._last_progress_time = 0.0
        
        logger.info(
            "parser_pool_initialized",
            max_workers=max_workers,
            parser_config=parser_config,
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing parsing operation."""
        logger.info("parser_pool_cancelled")
        self.parser.cancel()
    
    def get_stats(self) -> ParserStats:
        """Get parsing statistics."""
        return self.parser.get_stats()
    
    async def parse(self, file_path: str) -> ParsedDocument:
        """
        Parse a document with pool limiting.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Parsed document
        """
        return await self.parser.parse(file_path)
    
    async def parse_batch(
        self,
        file_paths: List[str],
        chunk_size: int = 100,
    ) -> List[ParsedDocument]:
        """
        Parse multiple documents concurrently with progress tracking.
        
        Args:
            file_paths: List of file paths
            chunk_size: Number of files to process in each chunk
            
        Returns:
            List of parsed documents
        """
        self._total_files = len(file_paths)
        self._current_file = 0
        self._start_time = time.time()
        
        logger.info(
            "batch_parse_started",
            total_files=self._total_files,
            chunk_size=chunk_size,
        )
        
        results = []
        
        # Process files in chunks
        for i in range(0, len(file_paths), chunk_size):
            if self.parser._cancelled:
                raise ParserCancelledError("Parsing was cancelled")
            
            chunk = file_paths[i:i + chunk_size]
            
            # Parse chunk concurrently
            chunk_results = await asyncio.gather(
                *[self.parse(fp) for fp in chunk],
                return_exceptions=True,
            )
            
            # Handle exceptions
            for result in chunk_results:
                if isinstance(result, Exception):
                    logger.error("parse_exception_in_batch", error=str(result))
                    # Create failed document
                    results.append(
                        ParsedDocument(
                            metadata=DocumentMetadata(
                                file_path="",
                                file_type=DocumentType.UNKNOWN,
                                file_size=0,
                            ),
                            content="",
                            pages=[],
                            images=[],
                            tables=[],
                            success=False,
                            error=str(result),
                        )
                    )
                else:
                    results.append(result)
            
            # Update progress (always update for the last chunk)
            self._current_file = len(results)
            is_last_chunk = (i + chunk_size) >= len(file_paths)
            if is_last_chunk:
                self._update_progress(force=True)
            else:
                self._update_progress()
        
        logger.info(
            "batch_parse_completed",
            total_files=len(results),
            parse_time_seconds=time.time() - self._start_time,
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
        percent = (self._current_file / self._total_files * 100) if self._total_files > 0 else 0
        remaining = (elapsed / self._current_file * (self._total_files - self._current_file)) if self._current_file > 0 else 0
        
        stats = self.parser.get_stats()
        
        progress = ParserProgress(
            current_file=self._current_file,
            total_files=self._total_files,
            current_file_path="",
            percent_complete=percent,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=remaining,
            files_parsed=stats.files_parsed,
            files_failed=stats.files_failed,
            files_skipped=stats.files_skipped,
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
        logger.info("parser_pool_shutdown")
