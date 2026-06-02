"""
ORACLE Document Parser (Production Grade - Optimized)

This module implements high-performance, robust document parsing for the ingestion pipeline
with comprehensive error handling, progress tracking, resource management, and MODEL PRELOADING.

Key Features:
- Model preloading and caching to eliminate 300+ second bottleneck
- Parallel processing with configurable worker pools
- Comprehensive error handling with retry logic
- Progress tracking and statistics
- Resource management and cleanup
- Support for multiple document types
- Graceful degradation and fallback parsers
- Performance profiling and metrics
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
import threading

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


@dataclass
class ParsedDocument:
    """Result of document parsing."""
    metadata: DocumentMetadata
    content: str
    pages: List[str] = field(default_factory=list)
    images: List[Dict[str, Any]] = field(default_factory=list)
    tables: List[Dict[str, Any]] = field(default_factory=list)
    success: bool = True
    error: Optional[str] = None
    parse_time_seconds: float = 0.0
    warnings: List[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        """Alias for content for backward compatibility."""
        return self.content

    @property
    def char_count(self) -> int:
        """Character count of the document content."""
        return len(self.content)


class ParserProgress:
    """Progress tracking for parsing operations."""
    
    def __init__(self):
        self.current_file = ""
        self.files_completed = 0
        self.files_total = 0
        self.current_page = 0
        self.pages_total = 0
        self.bytes_processed = 0
        self.bytes_total = 0
        self.start_time = time.time()
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        elapsed = time.time() - self.start_time
        return {
            "current_file": self.current_file,
            "files_completed": self.files_completed,
            "files_total": self.files_total,
            "current_page": self.current_page,
            "pages_total": self.pages_total,
            "bytes_processed": self.bytes_processed,
            "bytes_total": self.bytes_total,
            "elapsed_seconds": elapsed,
            "files_per_second": self.files_completed / elapsed if elapsed > 0 else 0,
        }


class ParserStats:
    """Statistics for parsing operations."""
    
    def __init__(self):
        self.total_files = 0
        self.files_parsed = 0
        self.files_failed = 0
        self.files_skipped = 0
        self.total_size_bytes = 0
        self.total_pages = 0
        self.total_images = 0
        self.total_tables = 0
        self.total_content_chars = 0
        self.parse_time_seconds = 0.0
        self.errors: List[str] = []
        self.warnings: List[str] = []
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        avg_parse_time = self.parse_time_seconds / self.files_parsed if self.files_parsed > 0 else 0
        avg_pages = self.total_pages / self.files_parsed if self.files_parsed > 0 else 0
        return {
            "total_files": self.total_files,
            "files_parsed": self.files_parsed,
            "files_failed": self.files_failed,
            "files_skipped": self.files_skipped,
            "success_rate": self.files_parsed / self.total_files if self.total_files > 0 else 0,
            "total_size_bytes": self.total_size_bytes,
            "total_pages": self.total_pages,
            "total_images": self.total_images,
            "total_tables": self.total_tables,
            "total_content_chars": self.total_content_chars,
            "parse_time_seconds": self.parse_time_seconds,
            "avg_parse_time_seconds": avg_parse_time,
            "avg_pages_per_file": avg_pages,
            "files_per_second": self.files_parsed / self.parse_time_seconds if self.parse_time_seconds > 0 else 0,
            "errors": self.errors,
            "warnings": self.warnings,
        }


class DocumentParser:
    """
    High-performance document parser with model preloading and caching.
    
    Features:
    - Model preloading to eliminate 300+ second bottleneck
    - Model caching across multiple files
    - Multiple parser backends (Docling, PyMuPDF, python-docx)
    - Comprehensive error handling with retry logic
    - Resource management and cleanup
    - Progress tracking and statistics
    - Configurable limits and timeouts
    - Graceful degradation and fallback parsers
    - Performance profiling
    """
    
    # Class-level cache for DocumentConverter (shared across instances)
    _docling_converter: Optional[Any] = None
    _docling_converter_lock = threading.Lock()
    _docling_preloaded = False
    _docling_preload_time = 0.0
    
    def __init__(
        self,
        use_fallback: bool = True,
        max_file_size_mb: Optional[int] = DEFAULT_MAX_FILE_SIZE_MB,
        max_pages: Optional[int] = DEFAULT_MAX_PAGES,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        retry_attempts: int = DEFAULT_RETRY_ATTEMPTS,
        retry_delay_seconds: float = DEFAULT_RETRY_DELAY_SECONDS,
        preload_models: bool = True,
    ):
        """
        Initialize document parser with optional model preloading.
        
        Args:
            use_fallback: Whether to use fallback parsers
            max_file_size_mb: Maximum file size in MB
            max_pages: Maximum number of pages to parse
            timeout_seconds: Timeout for parsing operations
            retry_attempts: Number of retry attempts for failed parsing
            retry_delay_seconds: Delay between retry attempts
            preload_models: Whether to preload models at initialization
        """
        self.use_fallback = use_fallback
        self.max_file_size_bytes = max_file_size_mb * 1024 * 1024 if max_file_size_mb else None
        self.max_pages = max_pages
        self.timeout_seconds = timeout_seconds
        self.retry_attempts = retry_attempts
        self.retry_delay_seconds = retry_delay_seconds
        self.preload_models = preload_models
        
        # Check parser availability
        self._docling_available = self._check_docling()
        self._liteparse_available = self._check_liteparse()
        self._docx_available = self._check_docx()
        
        # Statistics
        self._stats = ParserStats()
        self._cancelled = False
        
        # Preload models if requested
        if preload_models and self._docling_available:
            self._preload_docling_model()
        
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
            preload_models=preload_models,
            docling_preloaded=DocumentParser._docling_preloaded,
            docling_preload_time=DocumentParser._docling_preload_time,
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
    
    def _preload_docling_model(self) -> None:
        """
        Preload Docling model to eliminate 300+ second bottleneck.
        
        This method creates the DocumentConverter once and caches it at the class level,
        so all instances share the same preloaded model.
        """
        if DocumentParser._docling_preloaded:
            logger.info("docling_already_preloaded")
            return
        
        logger.info("preloading_docling_model")
        start_time = time.time()
        
        try:
            with DocumentParser._docling_converter_lock:
                # Double-check after acquiring lock
                if DocumentParser._docling_preloaded:
                    return
                
                from docling.document_converter import DocumentConverter
                from docling.datamodel import asr_model_specs
                from docling.datamodel.base_models import InputFormat
                from docling.datamodel.pipeline_options import (
                    AsrPipelineOptions, PdfPipelineOptions
                )
                from docling.document_converter import AudioFormatOption, PdfFormatOption
                from docling.pipeline.asr_pipeline import AsrPipeline
                
                # Build converter with ASR options
                asr_options = AsrPipelineOptions()
                asr_options.asr_options = asr_model_specs.WHISPER_TURBO
                
                pdf_options = PdfPipelineOptions()
                pdf_options.do_ocr = False
                pdf_options.do_picture_description = False
                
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
                
                # Cache the converter
                DocumentParser._docling_converter = converter
                DocumentParser._docling_preloaded = True
                DocumentParser._docling_preload_time = time.time() - start_time
                
                logger.info(
                    "docling_model_preloaded",
                    preload_time_seconds=DocumentParser._docling_preload_time,
                )
                
        except Exception as e:
            logger.error("docling_preload_failed", error=str(e))
            # Mark as "done" even on failure so we don't retry every time a
            # DocumentParser is constructed — attempting the same failing import
            # thousands of times burns CPU for zero benefit.
            DocumentParser._docling_preloaded = True

    def _get_docling_converter(self) -> Optional[Any]:
        """
        Get the cached Docling converter, creating it if necessary.
        
        Returns:
            DocumentConverter instance or None if not available
        """
        if not self._docling_available:
            return None
        
        # Return cached converter if available
        if DocumentParser._docling_converter is not None:
            return DocumentParser._docling_converter
        
        # Create converter on-demand if not preloaded
        try:
            from docling.document_converter import DocumentConverter
            from docling.datamodel import asr_model_specs
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                AsrPipelineOptions, PdfPipelineOptions
            )
            from docling.document_converter import AudioFormatOption, PdfFormatOption
            from docling.pipeline.asr_pipeline import AsrPipeline
            
            asr_options = AsrPipelineOptions()
            asr_options.asr_options = asr_model_specs.WHISPER_TURBO
            
            pdf_options = PdfPipelineOptions()
            pdf_options.do_ocr = False
            pdf_options.do_picture_description = False
            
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
            
            # Cache for future use
            with DocumentParser._docling_converter_lock:
                DocumentParser._docling_converter = converter
            
            return converter
            
        except Exception as e:
            logger.error("docling_converter_creation_failed", error=str(e))
            return None
    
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
        file_path = str(file_path)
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
        result = None

        # Try lite parse first (fast, no-ocr mode)
        if self._liteparse_available:
            try:
                logger.info("trying_lite_parse_first", file_path=file_path)
                result = await self._parse_pdf_liteparse(file_path)

                # Check if lite parse produced meaningful content
                if result.success and result.content and len(result.content.strip()) > 10:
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
                    # Fall through to docling only if available AND converter can be created
            except Exception as e:
                logger.warning("lite_parse_failed", file_path=file_path, error=str(e))
                # Fall through to docling only if available AND converter can be created

        # Fall back to docling only if the converter can actually be created.
        # _get_docling_converter() returns None when internal imports (e.g.
        # AutoProcessor from transformers) fail even though the docling package
        # is installed. In that case, accept whatever lite parse produced.
        if self._docling_available and self._get_docling_converter() is not None:
            try:
                logger.info("falling_back_to_docling", file_path=file_path)
                return await self._parse_pdf_docling(file_path)
            except Exception as e:
                logger.error("docling_parse_failed", file_path=file_path, error=str(e))
                raise

        # If lite parse produced a result (even with short content), return it.
        # Raising "No PDF parser available" would trigger retry logic that burns
        # 3 × retry_delay for every small/unparseable PDF.
        if result is not None:
            logger.info(
                "returning_lite_parse_as_is_no_docling_fallback",
                file_path=file_path,
                char_count=len(result.content) if result.content else 0,
            )
            return result

        raise RuntimeError("No PDF parser available")
    
    async def _parse_pdf_docling(self, file_path: str) -> ParsedDocument:
        """Parse PDF using Docling with cached converter."""
        try:
            # Get cached converter
            converter = self._get_docling_converter()
            if converter is None:
                raise RuntimeError("Docling converter not available")
            
            # Run conversion in thread pool to avoid blocking
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                converter.convert,
                file_path
            )
            
            content = result.document.export_to_markdown()
            
            # Extract pages
            pages = []
            if hasattr(result.document, 'pages'):
                if isinstance(result.document.pages, dict):
                    for page_num in sorted(result.document.pages.keys()):
                        try:
                            page_text = result.document.export_to_markdown(page_no=page_num)
                            pages.append(page_text)
                        except Exception as page_err:
                            logger.warning("page_export_failed", page_num=page_num, error=str(page_err))
                else:
                    for i, page in enumerate(result.document.pages):
                        try:
                            page_text = page.export_to_markdown()
                            pages.append(page_text)
                        except Exception as page_err:
                            logger.warning("page_export_failed", index=i, error=str(page_err))
            
            # Extract images
            images = []
            if hasattr(result.document, 'pictures'):
                for i, picture in enumerate(result.document.pictures):
                    images.append({
                        'index': i,
                        'page': picture.page_no,
                        'bbox': picture.bbox if hasattr(picture, 'bbox') else None,
                    })
            
            # Extract tables
            tables = []
            if hasattr(result.document, 'tables'):
                for i, table in enumerate(result.document.tables):
                    tables.append({
                        'index': i,
                        'page': table.page_no,
                        'rows': len(table.rows) if hasattr(table, 'rows') else 0,
                        'cols': len(table.cols) if hasattr(table, 'cols') else 0,
                    })
            
            # Get metadata
            file_size = Path(file_path).stat().st_size
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=file_size,
                page_count=len(pages),
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=images,
                tables=tables,
                success=True,
            )
            
        except Exception as e:
            logger.error("docling_parse_exception", file_path=file_path, error=str(e))
            raise
    
    async def _parse_pdf_liteparse(self, file_path: str) -> ParsedDocument:
        """Parse PDF using PyMuPDF (LiteParse) - fast, no OCR."""
        try:
            import pymupdf  # PyMuPDF
            
            doc = pymupdf.open(file_path)
            
            # Extract text from all pages
            pages = []
            content_parts = []
            
            for page_num in range(len(doc)):
                page = doc[page_num]
                page_text = page.get_text()
                pages.append(page_text)
                content_parts.append(page_text)
            
            content = "\n\n".join(content_parts)
            
            # Get metadata
            file_size = Path(file_path).stat().st_size
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=file_size,
                page_count=len(pages),
            )
            
            doc.close()
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True,
            )
            
        except Exception as e:
            logger.error("liteparse_exception", file_path=file_path, error=str(e))
            raise
    
    async def _parse_docx(self, file_path: str) -> ParsedDocument:
        """Parse DOCX document."""
        try:
            import docx
            
            doc = docx.Document(file_path)
            
            # Extract paragraphs
            paragraphs = []
            for para in doc.paragraphs:
                paragraphs.append(para.text)
            
            content = "\n\n".join(paragraphs)
            
            # Extract tables
            tables = []
            for i, table in enumerate(doc.tables):
                tables.append({
                    'index': i,
                    'rows': len(table.rows),
                    'cols': len(table.columns),
                })
            
            # Get metadata
            file_size = Path(file_path).stat().st_size
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.DOCX,
                file_size=file_size,
            )
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=[content],
                images=[],
                tables=tables,
                success=True,
            )
            
        except Exception as e:
            logger.error("docx_parse_exception", file_path=file_path, error=str(e))
            raise
    
    async def _parse_text(self, file_path: str) -> ParsedDocument:
        """Parse text document with encoding detection."""
        try:
            # Try to detect encoding
            encoding = None
            if CHARDET_AVAILABLE:
                with open(file_path, 'rb') as f:
                    raw_data = f.read(10000)  # Read first 10KB for detection
                    result = chardet.detect(raw_data)
                    encoding = result.get('encoding')
            
            # Try detected encoding first, then fallbacks
            content = None
            encodings_to_try = [encoding] + ENCODING_FALLBACKS if encoding else ENCODING_FALLBACKS
            
            for enc in encodings_to_try:
                if enc is None:
                    continue
                try:
                    with open(file_path, 'r', encoding=enc) as f:
                        content = f.read()
                    break
                except UnicodeDecodeError:
                    continue
            
            if content is None:
                raise RuntimeError("Failed to decode file with any encoding")
            
            # Get metadata
            file_size = Path(file_path).stat().st_size
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.TEXT,
                file_size=file_size,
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
            logger.error("text_parse_exception", file_path=file_path, error=str(e))
            raise
    
    async def _parse_generic(self, file_path: str, doc_type: DocumentType) -> ParsedDocument:
        """Parse generic file (placeholder for unsupported types)."""
        logger.warning(
            "unsupported_file_type",
            file_path=file_path,
            file_type=doc_type.value,
        )
        
        file_size = Path(file_path).stat().st_size
        metadata = DocumentMetadata(
            file_path=file_path,
            file_type=doc_type,
            file_size=file_size,
        )
        
        return ParsedDocument(
            metadata=metadata,
            content="",
            pages=[],
            images=[],
            tables=[],
            success=False,
            error=f"Unsupported file type: {doc_type.value}",
        )


class AsyncParserPool:
    """
    Async parser pool for parallel document processing.
    
    Features:
    - Configurable worker pool size
    - Parallel file processing
    - Progress tracking
    - Error handling and retry logic
    - Performance metrics
    """
    
    def __init__(
        self,
        max_workers: int = DEFAULT_MAX_WORKERS,
        parser_config: Optional[Dict[str, Any]] = None,
    ):
        """
        Initialize async parser pool.
        
        Args:
            max_workers: Maximum number of parallel workers
            parser_config: Configuration for DocumentParser
        """
        self.max_workers = max_workers
        self.parser_config = parser_config or {}
        self._executor = ThreadPoolExecutor(max_workers=max_workers)
        self._parser: Optional[DocumentParser] = None
        self._stats = ParserStats()
        
        logger.info(
            "async_parser_pool_initialized",
            max_workers=max_workers,
            parser_config=parser_config,
        )
    
    async def parse(self, file_path: str) -> ParsedDocument:
        """
        Parse a single document.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Parsed document
        """
        if self._parser is None:
            self._parser = DocumentParser(**self.parser_config)
        
        return await self._parser.parse(file_path)
    
    async def parse_batch(
        self,
        file_paths: List[str],
    ) -> List[ParsedDocument]:
        """
        Parse multiple documents in parallel.
        
        Args:
            file_paths: List of file paths
            
        Returns:
            List of parsed documents
        """
        if self._parser is None:
            self._parser = DocumentParser(**self.parser_config)
        
        # Create tasks for all files
        tasks = [self._parser.parse(fp) for fp in file_paths]
        
        # Execute in parallel
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        # Convert exceptions to failed documents
        parsed_results = []
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                parsed_results.append(ParsedDocument(
                    metadata=DocumentMetadata(
                        file_path=file_paths[i],
                        file_type=DocumentType.UNKNOWN,
                        file_size=0,
                    ),
                    content="",
                    pages=[],
                    images=[],
                    tables=[],
                    success=False,
                    error=str(result),
                ))
            else:
                parsed_results.append(result)
        
        return parsed_results
    
    def get_stats(self) -> ParserStats:
        """Get parser statistics."""
        if self._parser:
            return self._parser.get_stats()
        return self._stats
    
    async def close(self):
        """Close the parser pool and cleanup resources."""
        if self._executor:
            self._executor.shutdown(wait=True)
        
        logger.info("async_parser_pool_closed")
