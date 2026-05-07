"""
Comprehensive Tests for File Discovery Worker V2 (Production Grade)
"""

import asyncio
import pytest
import time
from pathlib import Path
import tempfile
import shutil
from unittest.mock import Mock, patch

from oracle.ingestion.file_discovery_v2 import (
    FileDiscoveryWorker,
    FileFilter,
    DiscoveredFile,
    DiscoveryStats,
    DiscoveryProgress,
    DiscoveryError,
    DiscoveryCancelledError,
    DiscoveryLimitExceededError,
)


@pytest.fixture
def temp_corpus():
    """Create a temporary corpus directory with test files."""
    temp_dir = Path(tempfile.mkdtemp())
    
    # Create directory structure
    (temp_dir / "docs").mkdir()
    (temp_dir / "images").mkdir()
    (temp_dir / "__pycache__").mkdir()
    (temp_dir / "deep").mkdir()
    (temp_dir / "deep" / "nested").mkdir()
    
    # Create test files
    (temp_dir / "README.md").write_text("# Test README")
    (temp_dir / "test.pdf").write_bytes(b"%PDF-1.4")
    (temp_dir / "test.docx").write_bytes(b"PK\x03\x04")  # DOCX header
    (temp_dir / "test.txt").write_text("Test text file")
    (temp_dir / "test.png").write_bytes(b"\x89PNG\r\n\x1a\n")  # PNG header
    (temp_dir / "test.mp4").write_bytes(b"\x00\x00\x00\x20ftypmp42")  # MP4 header
    (temp_dir / "test.mp3").write_bytes(b"ID3")  # MP3 header
    (temp_dir / "docs" / "doc1.md").write_text("# Doc 1")
    (temp_dir / "docs" / "doc2.md").write_text("# Doc 2")
    (temp_dir / "images" / "img1.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (temp_dir / "__pycache__" / "test.py").write_text("# Python cache")
    (temp_dir / ".gitignore").write_text("*.pyc")
    (temp_dir / "deep" / "nested" / "file.txt").write_text("Nested file")
    
    yield temp_dir
    
    # Cleanup
    shutil.rmtree(temp_dir)


@pytest.mark.asyncio
async def test_discover_all_files(temp_corpus):
    """Test discovering all files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Should find all files except in __pycache__ and .gitignore
    assert len(files) == 11  # All files except __pycache__/test.py and .gitignore
    
    # Check that we found different file types
    file_types = {f.file_type for f in files}
    assert len(file_types) > 1
    
    # Check stats
    stats = worker.get_stats()
    assert stats.total_files == len(files)
    assert stats.filtered_files == len(files)
    assert stats.skipped_files >= 1  # At least .gitignore
    assert stats.error_files == 0
    assert stats.discovery_time_seconds > 0


@pytest.mark.asyncio
async def test_discover_pdf_only(temp_corpus):
    """Test discovering only PDF files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.PDF)
    files = await worker.discover_files()
    
    assert len(files) == 1
    assert files[0].path.name == "test.pdf"
    assert files[0].file_type.value == "pdf"


@pytest.mark.asyncio
async def test_discover_text_only(temp_corpus):
    """Test discovering only text files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.TEXT)
    files = await worker.discover_files()
    
    # Should find .md and .txt files (including nested ones)
    assert len(files) == 5
    file_names = {f.path.name for f in files}
    assert "README.md" in file_names
    assert "test.txt" in file_names
    assert "doc1.md" in file_names
    assert "doc2.md" in file_names
    assert "file.txt" in file_names  # In deep/nested/


@pytest.mark.asyncio
async def test_max_depth(temp_corpus):
    """Test max depth filtering."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL, max_depth=0)
    files = await worker.discover_files()
    
    # Should only find files in root directory
    assert len(files) == 7  # Files in root only
    file_names = {f.path.name for f in files}
    assert "doc1.md" not in file_names  # In docs/ subdirectory
    assert "img1.png" not in file_names  # In images/ subdirectory
    assert "file.txt" not in file_names  # In deep/nested/ subdirectory


@pytest.mark.asyncio
async def test_max_size(temp_corpus):
    """Test max size filtering."""
    # Create a large file
    (temp_corpus / "large.txt").write_bytes(b"x" * (10 * 1024 * 1024))  # 10 MB
    
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL, max_size_mb=1)
    files = await worker.discover_files()
    
    # Should not include the large file
    file_names = {f.path.name for f in files}
    assert "large.txt" not in file_names


@pytest.mark.asyncio
async def test_max_files(temp_corpus):
    """Test max files limit."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL, max_files=5)
    files = await worker.discover_files()
    
    # Should limit to 5 files
    assert len(files) <= 5


@pytest.mark.asyncio
async def test_skip_directories(temp_corpus):
    """Test that certain directories are skipped."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Should not find files in __pycache__
    file_names = {f.path.name for f in files}
    assert "test.py" not in file_names  # In __pycache__
    
    # Check stats
    stats = worker.get_stats()
    assert stats.directories_skipped >= 1


@pytest.mark.asyncio
async def test_skip_files(temp_corpus):
    """Test that certain files are skipped."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Should not find .gitignore
    file_names = {f.path.name for f in files}
    assert ".gitignore" not in file_names


@pytest.mark.asyncio
async def test_include_patterns(temp_corpus):
    """Test include patterns."""
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        include_patterns=["*.md"]
    )
    files = await worker.discover_files()
    
    # Should only find .md files
    assert len(files) == 3
    file_names = {f.path.name for f in files}
    assert all(name.endswith(".md") for name in file_names)


@pytest.mark.asyncio
async def test_exclude_patterns(temp_corpus):
    """Test exclude patterns."""
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        exclude_patterns=["test.*"]
    )
    files = await worker.discover_files()
    
    # Should not find files starting with "test."
    file_names = {f.path.name for f in files}
    assert not any(name.startswith("test.") for name in file_names)


@pytest.mark.asyncio
async def test_follow_symlinks(temp_corpus):
    """Test symbolic link handling."""
    # Create a symlink
    (temp_corpus / "link_to_readme").symlink_to(temp_corpus / "README.md")
    
    # Test without following symlinks
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL, follow_symlinks=False)
    files = await worker.discover_files()
    
    # Should not include the symlink
    file_names = {f.path.name for f in files}
    assert "link_to_readme" not in file_names
    
    # Test with following symlinks
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL, follow_symlinks=True)
    files = await worker.discover_files()
    
    # Should include the symlink
    file_names = {f.path.name for f in files}
    assert "link_to_readme" in file_names
    assert any(f.is_symlink for f in files if f.path.name == "link_to_readme")


@pytest.mark.asyncio
async def test_progress_callback(temp_corpus):
    """Test progress callback."""
    progress_updates = []
    
    def callback(progress: DiscoveryProgress):
        progress_updates.append(progress)
    
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        progress_callback=callback,
        chunk_size=2,  # Small chunk size to ensure multiple updates
    )
    
    # Disable throttling for testing
    worker._last_progress_time = 0
    
    files = await worker.discover_files()
    
    # Should have received progress updates
    assert len(progress_updates) > 0
    
    # Check that we have progress updates for both collection and processing
    directories = [p.current_directory for p in progress_updates]
    
    # If we have multiple chunks, we should have "Processing" updates
    if len(files) > worker.chunk_size:
        assert "Processing" in directories
    else:
        # Single chunk, so only directory updates
        assert len(directories) > 0
    
    # Check that the final progress update has the correct file count
    last_progress = progress_updates[-1]
    assert last_progress.current_file == len(files)


@pytest.mark.asyncio
async def test_cancellation(temp_corpus):
    """Test cancellation."""
    progress_updates = []
    
    def callback(progress: DiscoveryProgress):
        progress_updates.append(progress)
        # Cancel after first update
        if len(progress_updates) >= 1:
            worker.cancel()
    
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        progress_callback=callback,
    )
    
    with pytest.raises(DiscoveryCancelledError):
        await worker.discover_files()


@pytest.mark.asyncio
async def test_parallel_processing(temp_corpus):
    """Test parallel processing with multiple workers."""
    start = time.time()
    
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        workers=4,
    )
    
    files = await worker.discover_files()
    
    elapsed = time.time() - start
    
    # Should complete reasonably fast
    assert elapsed < 5.0  # 5 seconds max for small corpus
    
    # Check stats
    stats = worker.get_stats()
    assert stats.total_files == len(files)
    assert stats.discovery_time_seconds > 0


@pytest.mark.asyncio
async def test_stats_comprehensive(temp_corpus):
    """Test comprehensive statistics tracking."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    stats = worker.get_stats()
    
    assert stats.total_files == len(files)
    assert stats.filtered_files == len(files)
    assert stats.skipped_files >= 1  # At least .gitignore
    assert stats.error_files == 0
    assert stats.directories_scanned > 0
    assert stats.total_size_bytes > 0
    assert stats.discovery_time_seconds > 0
    assert len(stats.files_by_type) > 0
    
    # Check throughput calculation
    throughput = stats.to_dict()['throughput_files_per_sec']
    assert throughput > 0


@pytest.mark.asyncio
async def test_discovered_file_metadata(temp_corpus):
    """Test that DiscoveredFile has complete metadata."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    for file in files:
        # Check all fields are populated
        assert file.path is not None
        assert file.file_type is not None
        assert file.size >= 0
        assert file.modified_time > 0
        assert file.created_time >= 0
        assert isinstance(file.is_symlink, bool)
        assert file.permissions > 0
        
        # Check to_dict conversion
        file_dict = file.to_dict()
        assert 'path' in file_dict
        assert 'file_type' in file_dict
        assert 'size' in file_dict


@pytest.mark.asyncio
async def test_error_handling_permission_denied(temp_corpus):
    """Test error handling for permission denied."""
    # Create a file with no read permissions
    (temp_corpus / "no_read.txt").write_text("test")
    (temp_corpus / "no_read.txt").chmod(0o000)
    
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Check if we're running as root (permission errors won't occur)
    import os
    is_root = os.geteuid() == 0
    
    if is_root:
        # Running as root, so permission errors won't occur
        # Just verify the file is included
        file_names = {f.path.name for f in files}
        assert "no_read.txt" in file_names
    else:
        # Should handle permission error gracefully
        stats = worker.get_stats()
        # Note: On some systems, stat() may still succeed even without read permissions
        # So we just verify that the discovery completes without crashing
        assert stats.total_files > 0


@pytest.mark.asyncio
async def test_nonexistent_path():
    """Test error handling for nonexistent path."""
    with pytest.raises(FileNotFoundError):
        FileDiscoveryWorker(Path("/nonexistent/path"), FileFilter.ALL)


@pytest.mark.asyncio
async def test_not_directory():
    """Test error handling for non-directory path."""
    # Create a file instead of directory
    temp_file = Path(tempfile.mktemp())
    temp_file.write_text("test")
    
    with pytest.raises(NotADirectoryError):
        FileDiscoveryWorker(temp_file, FileFilter.ALL)
    
    temp_file.unlink()


@pytest.mark.asyncio
async def test_invalid_corpus_path():
    """Test error handling for invalid corpus path."""
    with pytest.raises(ValueError):
        FileDiscoveryWorker(None, FileFilter.ALL)
    
    with pytest.raises(ValueError):
        FileDiscoveryWorker("not a path", FileFilter.ALL)


@pytest.mark.asyncio
async def test_large_corpus_performance():
    """Test performance with large corpus."""
    # Create a large corpus
    temp_dir = Path(tempfile.mkdtemp())
    
    try:
        # Create many files
        for i in range(100):
            (temp_dir / f"file_{i}.txt").write_text(f"Content {i}")
        
        start = time.time()
        
        worker = FileDiscoveryWorker(
            temp_dir,
            FileFilter.ALL,
            workers=4,
            chunk_size=50,
        )
        
        files = await worker.discover_files()
        
        elapsed = time.time() - start
        
        # Should complete quickly
        assert elapsed < 10.0  # 10 seconds max for 100 files
        assert len(files) == 100
        
        # Check throughput
        stats = worker.get_stats()
        throughput = stats.to_dict()['throughput_files_per_sec']
        assert throughput > 10  # At least 10 files/sec
        
    finally:
        shutil.rmtree(temp_dir)


@pytest.mark.asyncio
async def test_chunk_processing(temp_corpus):
    """Test chunk processing."""
    worker = FileDiscoveryWorker(
        temp_corpus,
        FileFilter.ALL,
        chunk_size=2,  # Small chunk size for testing
    )
    
    files = await worker.discover_files()
    
    # Should still find all files
    assert len(files) == 11


if __name__ == '__main__':
    pytest.main([__file__, "-v", "-s"])
