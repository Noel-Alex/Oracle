"""
File Discovery Worker for ORACLE Ingestion Pipeline

This module implements file discovery and filtering for the ingestion pipeline.
"""

import asyncio
from pathlib import Path
from typing import List, Set, Optional
from dataclasses import dataclass
from enum import Enum
import logging

from oracle.ingestion.parser import DocumentType

logger = logging.getLogger(__name__)


class FileFilter(Enum):
    """File filter types"""
    ALL = "all"
    PDF = "pdf"
    DOCX = "docx"
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


@dataclass
class DiscoveredFile:
    """Represents a discovered file"""
    path: Path
    file_type: DocumentType
    size: int
    modified_time: float
    
    def __str__(self) -> str:
        return f"DiscoveredFile(path={self.path}, type={self.file_type}, size={self.size})"


class FileDiscoveryWorker:
    """
    Worker for discovering and filtering files in a corpus directory.
    
    This worker walks through directories, identifies file types,
    and filters files based on configuration.
    """
    
    # Supported file extensions by type
    PDF_EXTENSIONS = {'.pdf'}
    DOCX_EXTENSIONS = {'.docx', '.doc'}
    TEXT_EXTENSIONS = {'.txt', '.md', '.rst', '.html', '.htm'}
    IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.webp'}
    VIDEO_EXTENSIONS = {'.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv'}
    AUDIO_EXTENSIONS = {'.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a'}
    
    # Directories to skip
    SKIP_DIRECTORIES = {
        '__pycache__',
        '.git',
        '.svn',
        'node_modules',
        'venv',
        '.venv',
        'env',
        '.env',
        'dist',
        'build',
        '.tox',
        '.pytest_cache',
    }
    
    # Files to skip
    SKIP_FILES = {
        '.gitignore',
        '.gitkeep',
        '.DS_Store',
        'Thumbs.db',
    }
    
    def __init__(
        self,
        corpus_path: Path,
        file_filter: FileFilter = FileFilter.ALL,
        max_depth: Optional[int] = None,
        max_size_mb: Optional[int] = None,
        include_patterns: Optional[List[str]] = None,
        exclude_patterns: Optional[List[str]] = None,
    ):
        """
        Initialize the file discovery worker.
        
        Args:
            corpus_path: Path to the corpus directory
            file_filter: Filter for file types
            max_depth: Maximum directory depth to traverse (None = unlimited)
            max_size_mb: Maximum file size in MB (None = unlimited)
            include_patterns: Glob patterns to include (None = all)
            exclude_patterns: Glob patterns to exclude (None = none)
        """
        self.corpus_path = corpus_path
        self.file_filter = file_filter
        self.max_depth = max_depth
        self.max_size_bytes = max_size_mb * 1024 * 1024 if max_size_mb else None
        self.include_patterns = include_patterns
        self.exclude_patterns = exclude_patterns or []
        
        # Statistics
        self.stats = {
            'total_files': 0,
            'filtered_files': 0,
            'skipped_files': 0,
            'error_files': 0,
        }
    
    def _get_file_type(self, path: Path) -> DocumentType:
        """
        Determine the document type based on file extension.
        
        Args:
            path: Path to the file
            
        Returns:
            DocumentType enum value
        """
        suffix = path.suffix.lower()
        
        if suffix in self.PDF_EXTENSIONS:
            return DocumentType.PDF
        elif suffix in self.DOCX_EXTENSIONS:
            return DocumentType.DOCX
        elif suffix in self.TEXT_EXTENSIONS:
            return DocumentType.TEXT
        elif suffix in self.IMAGE_EXTENSIONS:
            return DocumentType.IMAGE
        elif suffix in self.VIDEO_EXTENSIONS:
            return DocumentType.VIDEO
        elif suffix in self.AUDIO_EXTENSIONS:
            return DocumentType.AUDIO
        else:
            return DocumentType.UNKNOWN
    
    def _should_include_file(self, path: Path) -> bool:
        """
        Check if a file should be included based on filters.
        
        Args:
            path: Path to the file
            
        Returns:
            True if file should be included, False otherwise
        """
        # Check file name
        if path.name in self.SKIP_FILES:
            return False
        
        # Check file type
        file_type = self._get_file_type(path)
        
        if self.file_filter != FileFilter.ALL:
            if self.file_filter == FileFilter.PDF and file_type != DocumentType.PDF:
                return False
            elif self.file_filter == FileFilter.DOCX and file_type != DocumentType.DOCX:
                return False
            elif self.file_filter == FileFilter.TEXT and file_type != DocumentType.TEXT:
                return False
            elif self.file_filter == FileFilter.IMAGE and file_type != DocumentType.IMAGE:
                return False
            elif self.file_filter == FileFilter.VIDEO and file_type != DocumentType.VIDEO:
                return False
            elif self.file_filter == FileFilter.AUDIO and file_type != DocumentType.AUDIO:
                return False
        
        # Check file size
        if self.max_size_bytes:
            try:
                file_size = path.stat().st_size
                if file_size > self.max_size_bytes:
                    logger.debug(f"Skipping {path}: size {file_size} exceeds limit {self.max_size_bytes}")
                    return False
            except OSError as e:
                logger.warning(f"Error getting size for {path}: {e}")
                return False
        
        # Check include patterns
        if self.include_patterns:
            import fnmatch
            if not any(fnmatch.fnmatch(path.name, pattern) for pattern in self.include_patterns):
                return False
        
        # Check exclude patterns
        if self.exclude_patterns:
            import fnmatch
            if any(fnmatch.fnmatch(path.name, pattern) for pattern in self.exclude_patterns):
                logger.debug(f"Skipping {path}: matches exclude pattern")
                return False
        
        return True
    
    def _should_skip_directory(self, path: Path) -> bool:
        """
        Check if a directory should be skipped.
        
        Args:
            path: Path to the directory
            
        Returns:
            True if directory should be skipped, False otherwise
        """
        return path.name in self.SKIP_DIRECTORIES
    
    async def discover_files(self) -> List[DiscoveredFile]:
        """
        Discover all files in the corpus directory.
        
        Returns:
            List of discovered files
            
        Raises:
            FileNotFoundError: If corpus path doesn't exist
            NotADirectoryError: If corpus path is not a directory
        """
        if not self.corpus_path.exists():
            raise FileNotFoundError(f"Corpus path does not exist: {self.corpus_path}")
        
        if not self.corpus_path.is_dir():
            raise NotADirectoryError(f"Corpus path is not a directory: {self.corpus_path}")
        
        discovered_files: List[DiscoveredFile] = []
        
        logger.info(f"Starting file discovery in {self.corpus_path}")
        
        # Walk through directory tree
        for root, dirs, files in await asyncio.to_thread(self._walk_directory):
            root_path = Path(root)
            
            for file_name in files:
                file_path = root_path / file_name
                
                try:
                    # Check if file should be included
                    if not self._should_include_file(file_path):
                        self.stats['skipped_files'] += 1
                        continue
                    
                    # Get file info
                    stat = file_path.stat()
                    file_type = self._get_file_type(file_path)
                    
                    # Create discovered file
                    discovered_file = DiscoveredFile(
                        path=file_path,
                        file_type=file_type,
                        size=stat.st_size,
                        modified_time=stat.st_mtime,
                    )
                    
                    discovered_files.append(discovered_file)
                    self.stats['total_files'] += 1
                    
                    logger.debug(f"Discovered: {file_path} ({file_type})")
                    
                except OSError as e:
                    logger.warning(f"Error processing {file_path}: {e}")
                    self.stats['error_files'] += 1
                    continue
        
        self.stats['filtered_files'] = len(discovered_files)
        
        logger.info(
            f"File discovery complete: "
            f"{self.stats['filtered_files']} files found, "
            f"{self.stats['skipped_files']} skipped, "
            f"{self.stats['error_files']} errors"
        )
        
        return discovered_files
    
    def _walk_directory(self):
        """
        Walk through directory tree synchronously.
        
        This is a wrapper around os.walk that applies depth and directory filters.
        """
        import os
        
        for root, dirs, files in os.walk(self.corpus_path):
            root_path = Path(root)
            
            # Calculate depth
            try:
                depth = len(root_path.relative_to(self.corpus_path).parts)
            except ValueError:
                depth = 0
            
            # Check max depth
            if self.max_depth is not None and depth > self.max_depth:
                dirs[:] = []  # Don't recurse into subdirectories
                continue
            
            # Filter directories in-place
            dirs[:] = [d for d in dirs if not self._should_skip_directory(root_path / d)]
            
            yield root, dirs, files
    
    def get_stats(self) -> dict:
        """
        Get discovery statistics.
        
        Returns:
            Dictionary with statistics
        """
        return self.stats.copy()


async def main():
    """Test the file discovery worker."""
    import sys
    
    # Set up logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Test with current directory
    corpus_path = Path(sys.argv[1] if len(sys.argv) > 1 else '.')
    
    worker = FileDiscoveryWorker(
        corpus_path=corpus_path,
        file_filter=FileFilter.ALL,
        max_depth=3,
        max_size_mb=100,
    )
    
    discovered_files = await worker.discover_files()
    
    print(f"\nDiscovered {len(discovered_files)} files:")
    for file in discovered_files[:10]:  # Show first 10
        print(f"  {file}")
    
    if len(discovered_files) > 10:
        print(f"  ... and {len(discovered_files) - 10} more")
    
    print(f"\nStatistics: {worker.get_stats()}")


if __name__ == '__main__':
    asyncio.run(main())
