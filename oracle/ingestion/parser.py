"""
ORACLE Document Parser

Handles parsing of various document types including PDF, DOCX, images, video, and audio.
Uses Docling as the primary parser with LiteParse as fallback.

Media Handling Strategy:
- Docling handles audio and video natively via ASR pipeline with Whisper Turbo
- Docling handles images via OCR and picture description with SmolVLM
- No separate Whisper, LLaVA, CLIP, or FFmpeg pipelines needed
"""

import asyncio
from pathlib import Path
from typing import Optional, Dict, Any, List
from dataclasses import dataclass
from enum import Enum
import structlog

log = structlog.get_logger()


class DocumentType(Enum):
    """Supported document types."""
    PDF = "pdf"
    DOCX = "docx"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    TEXT = "text"
    UNKNOWN = "unknown"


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


@dataclass
class ParsedDocument:
    """Result of document parsing."""
    metadata: DocumentMetadata
    content: str
    pages: List[str]  # Content per page
    images: List[Dict[str, Any]]  # Extracted images
    tables: List[Dict[str, Any]]  # Extracted tables
    success: bool
    error: Optional[str] = None

    @property
    def text(self) -> str:
        """Alias for content for backward compatibility."""
        return self.content

    @property
    def char_count(self) -> int:
        """Character count of the document content."""
        return len(self.content)


class DocumentParser:
    """
    Document parser supporting multiple file types.
    
    Uses Docling as the primary parser with LiteParse as fallback.
    
    Media Handling:
    - Audio/Video: Docling ASR pipeline with Whisper Turbo
    - Images: Docling OCR + picture description with SmolVLM
    - PDFs: Docling with picture description for figures
    """
    
    def __init__(self, use_fallback: bool = True):
        """
        Initialize document parser.
        
        Args:
            use_fallback: Whether to use LiteParse as fallback
        """
        self.use_fallback = use_fallback
        self._docling_available = self._check_docling()
        self._liteparse_available = self._check_liteparse()
        self._converter = None
        
        # Initialize Docling converter if available
        if self._docling_available:
            self._converter = self._build_converter()
        
        log.info("document_parser_initialized",
                docling_available=self._docling_available,
                liteparse_available=self._liteparse_available,
                use_fallback=use_fallback)
    
    def _build_converter(self):
        """
        Build DocumentConverter with ASR and picture description options.
        
        Returns:
            DocumentConverter instance configured for all media types
        """
        try:
            from docling.datamodel import asr_model_specs
            from docling.datamodel.base_models import InputFormat
            from docling.datamodel.pipeline_options import (
                AsrPipelineOptions, PdfPipelineOptions, smolvlm_picture_description
            )
            from docling.document_converter import AudioFormatOption, DocumentConverter, PdfFormatOption
            from docling.pipeline.asr_pipeline import AsrPipeline
            
            # Audio/video: Whisper Turbo via Docling ASR
            asr_options = AsrPipelineOptions()
            asr_options.asr_options = asr_model_specs.WHISPER_TURBO
            
            # PDF: standard pipeline + picture description for figures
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
            
            log.info("docling_converter_built",
                    asr_model="WHISPER_TURBO",
                    picture_description_enabled=True)
            
            return converter
        except Exception as e:
            log.error("docling_converter_build_failed", error=str(e))
            return None
    
    def _check_docling(self) -> bool:
        """Check if Docling is available."""
        try:
            import docling
            return True
        except ImportError:
            log.warning("docling_not_available")
            return False
    
    def _check_liteparse(self) -> bool:
        """Check if LiteParse is available."""
        try:
            import pymupdf  # PyMuPDF
            return True
        except ImportError:
            log.warning("liteparse_not_available")
            return False
    
    def detect_document_type(self, file_path: str) -> DocumentType:
        """
        Detect document type from file extension.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Document type
        """
        path = Path(file_path)
        extension = path.suffix.lower()
        
        type_map = {
            '.pdf': DocumentType.PDF,
            '.docx': DocumentType.DOCX,
            '.doc': DocumentType.DOCX,
            '.png': DocumentType.IMAGE,
            '.jpg': DocumentType.IMAGE,
            '.jpeg': DocumentType.IMAGE,
            '.gif': DocumentType.IMAGE,
            '.bmp': DocumentType.IMAGE,
            '.tiff': DocumentType.IMAGE,
            '.mp4': DocumentType.VIDEO,
            '.avi': DocumentType.VIDEO,
            '.mov': DocumentType.VIDEO,
            '.mkv': DocumentType.VIDEO,
            '.mp3': DocumentType.AUDIO,
            '.wav': DocumentType.AUDIO,
            '.flac': DocumentType.AUDIO,
            '.txt': DocumentType.TEXT,
            '.md': DocumentType.TEXT,
        }
        
        return type_map.get(extension, DocumentType.UNKNOWN)
    
    async def parse(self, file_path: str) -> ParsedDocument:
        """
        Parse a document.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Parsed document
        """
        # Check if file exists
        if not Path(file_path).exists():
            log.error("file_not_found", file_path=file_path)
            return ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=file_path,
                    file_type=DocumentType.UNKNOWN,
                    file_size=0
                ),
                content="",
                pages=[],
                images=[],
                tables=[],
                success=False,
                error=f"File not found: {file_path}"
            )
        
        doc_type = self.detect_document_type(file_path)
        
        log.info("parsing_document",
                file_path=file_path,
                doc_type=doc_type.value)
        
        try:
            if doc_type == DocumentType.PDF:
                return await self._parse_pdf(file_path)
            elif doc_type == DocumentType.DOCX:
                return await self._parse_docx(file_path)
            elif doc_type == DocumentType.TEXT:
                return await self._parse_text(file_path)
            else:
                return await self._parse_generic(file_path, doc_type)
        except Exception as e:
            log.error("parse_failed",
                     file_path=file_path,
                     error=str(e))
            return ParsedDocument(
                metadata=DocumentMetadata(
                    file_path=file_path,
                    file_type=doc_type,
                    file_size=Path(file_path).stat().st_size
                ),
                content="",
                pages=[],
                images=[],
                tables=[],
                success=False,
                error=str(e)
            )
    
    async def _parse_pdf(self, file_path: str) -> ParsedDocument:
        """Parse a PDF document."""
        if self._docling_available:
            return await self._parse_pdf_docling(file_path)
        elif self._liteparse_available and self.use_fallback:
            return await self._parse_pdf_liteparse(file_path)
        else:
            raise RuntimeError("No PDF parser available")
    
    async def _parse_pdf_docling(self, file_path: str) -> ParsedDocument:
        """Parse PDF using Docling."""
        try:
            if self._converter is None:
                raise RuntimeError("Docling converter not initialized")
            
            result = self._converter.convert(file_path)
            
            content = result.document.export_to_markdown()
            
            # Extract pages
            pages = []
            for page in result.document.pages:
                page_text = page.export_to_markdown()
                pages.append(page_text)
            
            # Extract metadata
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=Path(file_path).stat().st_size,
                page_count=len(pages),
                title=result.document.title,
            )
            
            log.info("pdf_parsed_docling",
                    file_path=file_path,
                    page_count=len(pages))
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True
            )
        except Exception as e:
            log.error("docling_parse_failed",
                     file_path=file_path,
                     error=str(e))
            raise
    
    async def _parse_pdf_liteparse(self, file_path: str) -> ParsedDocument:
        """Parse PDF using LiteParse (PyMuPDF)."""
        try:
            import pymupdf
            
            doc = pymupdf.open(file_path)
            pages = []
            content_parts = []
            
            for page in doc:
                text = page.get_text()
                pages.append(text)
                content_parts.append(text)
            
            content = "\n\n".join(content_parts)
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.PDF,
                file_size=Path(file_path).stat().st_size,
                page_count=len(pages),
            )
            
            doc.close()
            
            log.info("pdf_parsed_liteparse",
                    file_path=file_path,
                    page_count=len(pages))
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True
            )
        except Exception as e:
            log.error("liteparse_parse_failed",
                     file_path=file_path,
                     error=str(e))
            raise
    
    async def _parse_docx(self, file_path: str) -> ParsedDocument:
        """Parse a DOCX document."""
        try:
            from docx import Document
            
            doc = Document(file_path)
            
            # Extract paragraphs
            paragraphs = [p.text for p in doc.paragraphs]
            content = "\n\n".join(paragraphs)
            
            # Extract tables
            tables = []
            for table in doc.tables:
                table_data = []
                for row in table.rows:
                    row_data = [cell.text for cell in row.cells]
                    table_data.append(row_data)
                tables.append({"data": table_data})
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.DOCX,
                file_size=Path(file_path).stat().st_size,
                title=doc.core_properties.title or None,
                author=doc.core_properties.author or None,
            )
            
            log.info("docx_parsed",
                    file_path=file_path,
                    paragraph_count=len(paragraphs),
                    table_count=len(tables))
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=[content],  # DOCX doesn't have pages
                images=[],
                tables=tables,
                success=True
            )
        except Exception as e:
            log.error("docx_parse_failed",
                     file_path=file_path,
                     error=str(e))
            raise
    
    async def _parse_text(self, file_path: str) -> ParsedDocument:
        """Parse a text document."""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                content = f.read()
            
            metadata = DocumentMetadata(
                file_path=file_path,
                file_type=DocumentType.TEXT,
                file_size=Path(file_path).stat().st_size,
            )
            
            log.info("text_parsed",
                    file_path=file_path,
                    char_count=len(content))
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=[content],
                images=[],
                tables=[],
                success=True
            )
        except Exception as e:
            log.error("text_parse_failed",
                     file_path=file_path,
                     error=str(e))
            raise
    
    async def _parse_generic(self, file_path: str, doc_type: DocumentType) -> ParsedDocument:
        """
        Parse a generic document (audio, video, or image).
        
        Uses Docling's native support for:
        - Audio files (MP3, WAV, FLAC, M4A) via ASR pipeline with Whisper Turbo
        - Video files (MP4, MOV, AVI) via ASR pipeline (audio extracted automatically)
        - Images via OCR and picture description with SmolVLM
        """
        if self._converter is None:
            log.warning("docling_converter_not_available",
                      file_path=file_path,
                      doc_type=doc_type.value)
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
                error="Docling converter not initialized"
            )
        
        try:
            log.info("parsing_with_docling",
                    file_path=file_path,
                    doc_type=doc_type.value)
            
            result = self._converter.convert(file_path)
            content = result.document.export_to_markdown()
            
            # Extract pages (for images) or segments (for audio/video)
            pages = []
            if result.document.pages:
                for page in result.document.pages:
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
            )
            
            log.info("generic_parsed_docling",
                    file_path=file_path,
                    doc_type=doc_type.value,
                    content_length=len(content),
                    page_count=len(pages))
            
            return ParsedDocument(
                metadata=metadata,
                content=content,
                pages=pages,
                images=[],
                tables=[],
                success=True
            )
        except Exception as e:
            log.error("docling_generic_parse_failed",
                     file_path=file_path,
                     doc_type=doc_type.value,
                     error=str(e))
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
                error=str(e)
            )


class AsyncParserPool:
    """
    Async parser pool for concurrent document parsing.
    """
    
    def __init__(self, max_workers: int = 4):
        """
        Initialize parser pool.
        
        Args:
            max_workers: Maximum number of concurrent parsers
        """
        self.max_workers = max_workers
        self._semaphore = asyncio.Semaphore(max_workers)
        self.parser = DocumentParser()
        
        log.info("parser_pool_initialized", max_workers=max_workers)
    
    async def parse(self, file_path: str) -> ParsedDocument:
        """
        Parse a document with pool limiting.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Parsed document
        """
        async with self._semaphore:
            return await self.parser.parse(file_path)
    
    async def parse_batch(self, file_paths: List[str]) -> List[ParsedDocument]:
        """
        Parse multiple documents concurrently.
        
        Args:
            file_paths: List of file paths
            
        Returns:
            List of parsed documents
        """
        tasks = [self.parse(fp) for fp in file_paths]
        return await asyncio.gather(*tasks)
