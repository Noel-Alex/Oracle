"""
File Discovery Worker for ORACLE Ingestion Pipeline (Production Grade)

This module implements high-performance, robust file discovery and filtering
for the ingestion pipeline with comprehensive error handling, monitoring, and
optimization for maximum throughput.

Key Features:
- Parallel file system traversal
- Cached file metadata
- Progress reporting
- Resource limits
- Cancellation support
- Comprehensive error handling
- Structured logging
- Performance metrics
"""

import asyncio
import os
import fnmatch
import time
from pathlib import Path
from typing import List, Set, Optional, Dict, Any, Iterator, Tuple
from dataclasses import dataclass, field
from enum import Enum
from collections import defaultdict
import logging
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

from oracle.ingestion.parser import DocumentType

logger = logging.getLogger(__name__)


# Constants for configuration
DEFAULT_MAX_DEPTH = 10
DEFAULT_MAX_SIZE_MB = 500
DEFAULT_MAX_FILES = 100000
DEFAULT_WORKERS = 4
DEFAULT_CHUNK_SIZE = 1000

# File extension sets (optimized for fast lookup)
PDF_EXTENSIONS = frozenset({'.pdf'})
DOCX_EXTENSIONS = frozenset({'.docx', '.doc'})
TEXT_EXTENSIONS = frozenset({'.txt', '.md', '.rst', '.html', '.htm', '.xml', '.json', '.yaml', '.yml'})
IMAGE_EXTENSIONS = frozenset({'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.tiff', '.tif', '.webp', '.svg'})
VIDEO_EXTENSIONS = frozenset({'.mp4', '.avi', '.mov', '.mkv', '.webm', '.flv', '.wmv', '.m4v'})
AUDIO_EXTENSIONS = frozenset({'.mp3', '.wav', '.flac', '.aac', '.ogg', '.m4a', '.wma', '.opus'})

# Directories to skip (optimized for fast lookup)
SKIP_DIRECTORIES = frozenset({
    '__pycache__', '.git', '.svn', 'node_modules', 'venv', '.venv', 'env',
    '.env', 'dist', 'build', '.tox', '.pytest_cache', '.mypy_cache',
    'target', 'bin', 'obj', '.gradle', 'gradle', 'out', '.idea',
    '.vscode', '.eclipse', '.settings', 'vendor', 'bower_components',
})

# Files to skip (optimized for fast lookup)
SKIP_FILES = frozenset({
    '.gitignore', '.gitkeep', '.DS_Store', 'Thumbs.db', '.gitattributes',
    '.gitmodules', '.hgignore', '.bzrignore', '.cvsignore',
})


class FileFilter(Enum):
    """File filter types"""
    ALL = "all"
    PDF = "pdf"
    DOCX = "docx"
    TEXT = "text"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"


class DiscoveryError(Exception):
    """Base exception for discovery errors"""
    pass


class DiscoveryCancelledError(DiscoveryError):
    """Raised when discovery is cancelled"""
    pass


class DiscoveryLimitExceededError(DiscoveryError):
    """Raised when discovery limits are exceeded"""
    pass


@dataclass
class DiscoveredFile:
    """Represents a discovered file with full metadata"""
    path: Path
    file_type: DocumentType
    size: int
    modified_time: float
    created_time: float = 0.0
    is_symlink: bool = False
    permissions: int = 0
    
    def __str__(self) -> str:
        return f"DiscoveredFile(path={self.path}, type={self.file_type}, size={self.size})"
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        return {
            'path': str(self.path),
            'file_type': self.file_type.value,
            'size': self.size,
            'modified_time': self.modified_time,
            'created_time': self.created_time,
            'is_symlink': self.is_symlink,
            'permissions': self.permissions,
        }


@dataclass
class DiscoveryStats:
    """Statistics for file discovery"""
    total_files: int = 0
    filtered_files: int = 0
    skipped_files: int = 0
    error_files: int = 0
    directories_scanned: int = 0
    directories_skipped: int = 0
    symbolic_links: int = 0
    total_size_bytes: int = 0
    discovery_time_seconds: float = 0.0
    files_by_type: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization"""
        return {
            'total_files': self.total_files,
            'filtered_files': self.filtered_files,
            'skipped_files': self.skipped_files,
            'error_files': self.error_files,
            'directories_scanned': self.directories_scanned,
            'directories_skipped': self.directories_skipped,
            'symbolic_links': self.symbolic_links,
            'total_size_bytes': self.total_size_bytes,
            'discovery_time_seconds': self.discovery_time_seconds,
            'files_by_type': dict(self.files_by_type),
            'throughput_files_per_sec': self.total_files / self.discovery_time_seconds if self.discovery_time_seconds > 0 else 0,
        }


@dataclass
class DiscoveryProgress:
    """Progress information for file discovery"""
    current_file: int = 0
    total_files: int = 0
    current_directory: str = ""
    percent_complete: float = 0.0
    elapsed_time_seconds: float = 0.0
    estimated_time_remaining_seconds: float = 0.0


class FileDiscoveryWorker:
    """
    High-performance file discovery worker for ORACLE ingestion pipeline.
    
    Features:
    - Parallel file system traversal
    - Cached file metadata
    - Progress reporting
    - Resource limits
    - Cancellation support
    - Comprehensive error handling
    - Performance metrics
    """
    
    def __init__(
        self,
        corpus_path: Path,
        file_filter: FileFilter = FileFilter.ALL,
        max_depth: Optional[int] = None,
        max_size_mb: Optional[int] = None,
        max_files: Optional[int] = None,
        include_patterns: Optional[List[str]] = None,
        exclude_patterns: Optional[List[str]] = None,
        follow_symlinks: bool = True,
        workers: int = DEFAULT_WORKERS,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        progress_callback: Optional[callable] = None,
    ):
        """
        Initialize the file discovery worker.
        
        Args:
            corpus_path: Path to the corpus directory
            file_filter: Filter for file types
            max_depth: Maximum directory depth to traverse (None = unlimited)
            max_size_mb: Maximum file size in MB (None = unlimited)
            max_files: Maximum number of files to discover (None = unlimited)
            include_patterns: Glob patterns to include (None = all)
            exclude_patterns: Glob patterns to exclude (None = none)
            follow_symlinks: Whether to follow symbolic links
            workers: Number of parallel workers for file processing
            chunk_size: Number of files to process in each chunk
            progress_callback: Optional callback for progress updates
            
        Raises:
            ValueError: If corpus_path is not a valid directory
        """
        # Validate inputs
        if not corpus_path or not isinstance(corpus_path, Path):
            raise ValueError(f"corpus_path must be a Path object, got {type(corpus_path)}")
        
        if not corpus_path.exists():
            raise FileNotFoundError(f"Corpus path does not exist: {corpus_path}")
        
        if not corpus_path.is_dir():
            raise NotADirectoryError(f"Corpus path is not a directory: {corpus_path}")
        
        # Configuration
        self.corpus_path = corpus_path.resolve()
        self.file_filter = file_filter
        self.max_depth = max_depth if max_depth is not None else DEFAULT_MAX_DEPTH
        self.max_size_bytes = max_size_mb * 1024 * 1024 if max_size_mb else None
        self.max_files = max_files if max_files is not None else DEFAULT_MAX_FILES
        self.include_patterns = include_patterns
        self.exclude_patterns = exclude_patterns or []
        self.follow_symlinks = follow_symlinks
        self.workers = max(1, min(workers, 32))  # Clamp between 1 and 32
        self.chunk_size = max(1, chunk_size)
        self.progress_callback = progress_callback
        
        # State
        self._cancelled = False
        self._stats = DiscoveryStats()
        self._start_time = 0.0
        self._last_progress_time = 0.0
        
        # Pre-compile patterns for performance
        import re
        self._compiled_include_patterns = [
            re.compile(fnmatch.translate(p)) for p in (include_patterns or [])
        ]
        self._compiled_exclude_patterns = [
            re.compile(fnmatch.translate(p)) for p in self.exclude_patterns
        ]
        
        # File type mapping for fast lookup
        self._file_type_map = {
            **{ext: DocumentType.PDF for ext in PDF_EXTENSIONS},
            **{ext: DocumentType.DOCX for ext in DOCX_EXTENSIONS},
            **{ext: DocumentType.TEXT for ext in TEXT_EXTENSIONS},
            **{ext: DocumentType.IMAGE for ext in IMAGE_EXTENSIONS},
            **{ext: DocumentType.VIDEO for ext in VIDEO_EXTENSIONS},
            **{ext: DocumentType.AUDIO for ext in AUDIO_EXTENSIONS},
        }
        
        logger.info(
            f"FileDiscoveryWorker initialized: corpus={self.corpus_path}, "
            f"filter={file_filter.value}, max_depth={self.max_depth}, "
            f"max_size_mb={max_size_mb}, max_files={self.max_files}, "
            f"workers={self.workers}"
        )
    
    def cancel(self) -> None:
        """Cancel the ongoing discovery operation."""
        logger.info("File discovery cancelled")
        self._cancelled = True
    
    @lru_cache(maxsize=10000)
    def _get_file_type(self, path: Path) -> DocumentType:
        """
        Determine the document type based on file extension (cached).
        
        Args:
            path: Path to the file
            
        Returns:
            DocumentType enum value
        """
        suffix = path.suffix.lower()
        return self._file_type_map.get(suffix, DocumentType.UNKNOWN)
    
    def _matches_pattern(self, path: Path, patterns: List[Any], original_patterns: Optional[List[str]] = None) -> bool:
        """
        Check if a path matches any of the given patterns.
        
        Args:
            path: Path to check
            patterns: List of compiled patterns (regex objects)
            original_patterns: Optional list of original string glob patterns
            
        Returns:
            True if path matches any pattern
        """
        if original_patterns:
            try:
                rel_path = path.relative_to(self.corpus_path)
            except ValueError:
                rel_path = path
            
            for p in original_patterns:
                if rel_path.match(p) or path.match(p) or fnmatch.fnmatch(path.name, p) or fnmatch.fnmatch(str(rel_path), p):
                    return True
            return False

        try:
            rel_path_str = str(path.relative_to(self.corpus_path))
        except ValueError:
            rel_path_str = str(path)
        
        path_str = str(path)
        for pattern in patterns:
            if pattern.match(path.name) or pattern.match(rel_path_str) or pattern.match(path_str):
                return True
        return False
    
    def _should_include_file(self, path: Path, stat: Optional[os.stat_result] = None) -> bool:
        """
        Check if a file should be included based on filters.
        
        Args:
            path: Path to the file
            stat: Optional pre-fetched stat result
            
        Returns:
            True if file should be included, False otherwise
        """
        # Check file name
        if path.name in SKIP_FILES:
            return False
        
        # Check file type
        file_type = self._get_file_type(path)
        
        if self.file_filter != FileFilter.ALL:
            filter_map = {
                FileFilter.PDF: DocumentType.PDF,
                FileFilter.DOCX: DocumentType.DOCX,
                FileFilter.TEXT: DocumentType.TEXT,
                FileFilter.IMAGE: DocumentType.IMAGE,
                FileFilter.VIDEO: DocumentType.VIDEO,
                FileFilter.AUDIO: DocumentType.AUDIO,
            }
            if file_type != filter_map.get(self.file_filter):
                return False
        
        # Check file size
        if self.max_size_bytes:
            try:
                file_size = stat.st_size if stat else path.stat().st_size
                if file_size > self.max_size_bytes:
                    logger.debug(f"Skipping {path}: size {file_size} exceeds limit {self.max_size_bytes}")
                    return False
            except OSError as e:
                logger.warning(f"Error getting size for {path}: {e}")
                return False
        
        # Check include patterns
        if self._compiled_include_patterns:
            if not self._matches_pattern(path, self._compiled_include_patterns, self.include_patterns):
                return False
        
        # Check exclude patterns
        if self._compiled_exclude_patterns:
            if self._matches_pattern(path, self._compiled_exclude_patterns, self.exclude_patterns):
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
        return path.name in SKIP_DIRECTORIES
    
    def _get_file_info(self, file_path: Path) -> Tuple[Optional[DiscoveredFile], Optional[str]]:
        """
        Get file information with error handling.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Tuple of (DiscoveredFile or None, error message or None)
        """
        try:
            stat = file_path.stat()
            
            # Check if file should be included
            if not self._should_include_file(file_path, stat):
                return None, None
            
            # Get file type
            file_type = self._get_file_type(file_path)
            
            # Check for symbolic link
            is_symlink = file_path.is_symlink()
            
            # Create discovered file
            discovered_file = DiscoveredFile(
                path=file_path,
                file_type=file_type,
                size=stat.st_size,
                modified_time=stat.st_mtime,
                created_time=stat.st_ctime,
                is_symlink=is_symlink,
                permissions=stat.st_mode,
            )
            
            return discovered_file, None
            
        except PermissionError as e:
            return None, f"Permission denied: {e}"
        except OSError as e:
            return None, f"OS error: {e}"
        except Exception as e:
            return None, f"Unexpected error: {e}"
    
    def _process_files_chunk(
        self,
        files: List[Path],
    ) -> List[DiscoveredFile]:
        """
        Process a chunk of files in parallel.
        
        Args:
            files: List of file paths to process
            
        Returns:
            List of discovered files
        """
        discovered_files = []
        
        with ThreadPoolExecutor(max_workers=self.workers) as executor:
            # Submit all tasks
            future_to_file = {
                executor.submit(self._get_file_info, f): f
                for f in files
            }
            
            # Wait for all tasks to complete
            for future in future_to_file:
                if self._cancelled:
                    # Cancel remaining futures
                    for f in future_to_file:
                        f.cancel()
                    raise DiscoveryCancelledError("Discovery was cancelled")
                
                try:
                    discovered_file, error = future.result(timeout=30)
                    
                    if error:
                        self._stats.error_files += 1
                        logger.warning(f"Error processing file: {error}")
                    elif discovered_file:
                        discovered_files.append(discovered_file)
                        self._stats.total_files += 1
                        self._stats.total_size_bytes += discovered_file.size
                        self._stats.files_by_type[discovered_file.file_type.value] += 1
                        
                        if discovered_file.is_symlink:
                            self._stats.symbolic_links += 1
                            
                        logger.debug(f"Discovered: {discovered_file.path} ({discovered_file.file_type})")
                    else:
                        self._stats.skipped_files += 1
                        
                except TimeoutError:
                    self._stats.error_files += 1
                    logger.warning(f"Timeout processing file")
                except Exception as e:
                    self._stats.error_files += 1
                    logger.error(f"Unexpected error processing file: {e}")
        
        return discovered_files
    
    def _update_progress(self, current: int, total: int, current_dir: str, force: bool = False) -> None:
        """
        Update progress information.
        
        Args:
            current: Current file count
            total: Total file count (estimated)
            current_dir: Current directory being processed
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
        percent = (current / total * 100) if total > 0 else 0
        remaining = (elapsed / current * (total - current)) if current > 0 else 0
        
        progress = DiscoveryProgress(
            current_file=current,
            total_files=total,
            current_directory=current_dir,
            percent_complete=percent,
            elapsed_time_seconds=elapsed,
            estimated_time_remaining_seconds=remaining,
        )
        
        logger.debug(f"Progress update: {progress}")
        
        try:
            self.progress_callback(progress)
        except Exception as e:
            logger.warning(f"Error in progress callback: {e}")
    
    async def discover_files(self) -> List[DiscoveredFile]:
        """
        Discover all files in the corpus directory with high performance.
        
        Returns:
            List of discovered files
            
        Raises:
            DiscoveryCancelledError: If discovery is cancelled
            DiscoveryLimitExceededError: If limits are exceeded
            DiscoveryError: For other discovery errors
        """
        self._start_time = time.time()
        discovered_files: List[DiscoveredFile] = []
        
        logger.info(f"Starting file discovery in {self.corpus_path}")
        
        try:
            # Collect all files first (fast)
            all_files: List[Path] = []
            total_dirs = 0
            
            for root, dirs, files in os.walk(self.corpus_path):
                if self._cancelled:
                    raise DiscoveryCancelledError("Discovery was cancelled")
                
                root_path = Path(root)
                total_dirs += 1
                
                # Calculate depth
                try:
                    depth = len(root_path.relative_to(self.corpus_path).parts)
                except ValueError:
                    depth = 0
                
                # Check max depth
                if depth > self.max_depth:
                    dirs[:] = []  # Don't recurse into subdirectories
                    continue
                
                # Filter directories in-place
                original_dirs = dirs[:]
                dirs[:] = [d for d in dirs if not self._should_skip_directory(root_path / d)]
                self._stats.directories_skipped += len(original_dirs) - len(dirs)
                self._stats.directories_scanned += len(dirs)
                
                # Collect files
                for file_name in files:
                    file_path = root_path / file_name

                    # Check for symbolic links
                    if not self.follow_symlinks and file_path.is_symlink():
                        self._stats.skipped_files += 1
                        continue

                    all_files.append(file_path)

                    # Check max files limit
                    if len(all_files) >= self.max_files:
                        logger.info(f"Collected {self.max_files} files (limit reached)")
                        break

                # Update progress
                self._update_progress(len(all_files), len(all_files), str(root_path))

                # Break out of os.walk if we've collected enough files
                if len(all_files) >= self.max_files:
                    dirs[:] = []  # Stop further directory recursion
                    break
            
            logger.info(f"Collected {len(all_files)} files from {total_dirs} directories")
            
            # Process files in chunks (parallel)
            for i in range(0, len(all_files), self.chunk_size):
                if self._cancelled:
                    raise DiscoveryCancelledError("Discovery was cancelled")
                
                # Check if we've already reached the limit
                if len(discovered_files) >= self.max_files:
                    logger.info(f"Reached max files limit: {self.max_files}")
                    break
                
                chunk = all_files[i:i + self.chunk_size]
                
                # Adjust chunk size if we're close to the limit
                remaining = self.max_files - len(discovered_files)
                if remaining < len(chunk):
                    chunk = chunk[:remaining]
                
                chunk_results = await asyncio.to_thread(
                    self._process_files_chunk,
                    chunk,
                )
                
                discovered_files.extend(chunk_results)
                
                # Update progress (always update for the last chunk)
                is_last_chunk = (i + self.chunk_size) >= len(all_files)
                if is_last_chunk:
                    self._update_progress(len(discovered_files), len(all_files), "Processing", force=True)
                else:
                    self._update_progress(len(discovered_files), len(all_files), "Processing")
                
                # Check max files limit
                if len(discovered_files) >= self.max_files:
                    logger.info(f"Reached max files limit: {self.max_files}")
                    break
            
            self._stats.filtered_files = len(discovered_files)
            self._stats.discovery_time_seconds = time.time() - self._start_time
            
            logger.info(
                f"File discovery complete: "
                f"{self._stats.filtered_files} files found, "
                f"{self._stats.skipped_files} skipped, "
                f"{self._stats.error_files} errors, "
                f"{self._stats.directories_scanned} directories scanned, "
                f"{self._stats.discovery_time_seconds:.2f}s elapsed, "
                f"{self._stats.to_dict()['throughput_files_per_sec']:.1f} files/sec"
            )
            
            return discovered_files
            
        except DiscoveryCancelledError:
            raise
        except Exception as e:
            logger.error(f"Error during file discovery: {e}")
            raise DiscoveryError(f"File discovery failed: {e}") from e
    
    def get_stats(self) -> DiscoveryStats:
        """
        Get discovery statistics.
        
        Returns:
            DiscoveryStats object with statistics
        """
        return self._stats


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
    
    def progress_callback(progress: DiscoveryProgress):
        """Progress callback for testing"""
        print(f"\rProgress: {progress.percent_complete:.1f}% ({progress.current_file}/{progress.total_files}) - {progress.current_directory}", end='', flush=True)
    
    worker = FileDiscoveryWorker(
        corpus_path=corpus_path,
        file_filter=FileFilter.ALL,
        max_depth=3,
        max_size_mb=100,
        workers=4,
        progress_callback=progress_callback,
    )
    
    discovered_files = await worker.discover_files()
    
    print(f"\n\nDiscovered {len(discovered_files)} files:")
    for file in discovered_files[:10]:  # Show first 10
        print(f"  {file}")
    
    if len(discovered_files) > 10:
        print(f"  ... and {len(discovered_files) - 10} more")
    
    print(f"\nStatistics: {worker.get_stats().to_dict()}")


if __name__ == '__main__':
    asyncio.run(main())
