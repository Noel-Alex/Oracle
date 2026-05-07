"""
Tests for File Discovery Worker
"""

import asyncio
import pytest
from pathlib import Path
import tempfile
import shutil

from oracle.ingestion.file_discovery import (
    FileDiscoveryWorker,
    FileFilter,
    DiscoveredFile,
)


@pytest.fixture
def temp_corpus():
    """Create a temporary corpus directory with test files."""
    temp_dir = Path(tempfile.mkdtemp())
    
    # Create directory structure
    (temp_dir / "docs").mkdir()
    (temp_dir / "images").mkdir()
    (temp_dir / "__pycache__").mkdir()
    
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
    
    yield temp_dir
    
    # Cleanup
    shutil.rmtree(temp_dir)


@pytest.mark.asyncio
async def test_discover_all_files(temp_corpus):
    """Test discovering all files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Should find all files except in __pycache__ and .gitignore
    assert len(files) == 10  # All files except __pycache__/test.py and .gitignore
    
    # Check that we found different file types
    file_types = {f.file_type for f in files}
    assert len(file_types) > 1


@pytest.mark.asyncio
async def test_discover_pdf_only(temp_corpus):
    """Test discovering only PDF files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.PDF)
    files = await worker.discover_files()
    
    assert len(files) == 1
    assert files[0].path.name == "test.pdf"
    assert files[0].file_type.name == "PDF"


@pytest.mark.asyncio
async def test_discover_text_only(temp_corpus):
    """Test discovering only text files."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.TEXT)
    files = await worker.discover_files()
    
    # Should find .md and .txt files
    assert len(files) == 4
    file_names = {f.path.name for f in files}
    assert "README.md" in file_names
    assert "test.txt" in file_names
    assert "doc1.md" in file_names
    assert "doc2.md" in file_names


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
async def test_skip_directories(temp_corpus):
    """Test that certain directories are skipped."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    # Should not find files in __pycache__
    file_names = {f.path.name for f in files}
    assert "test.py" not in file_names  # In __pycache__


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
async def test_stats(temp_corpus):
    """Test statistics tracking."""
    worker = FileDiscoveryWorker(temp_corpus, FileFilter.ALL)
    files = await worker.discover_files()
    
    stats = worker.get_stats()
    
    assert stats['total_files'] == len(files)
    assert stats['filtered_files'] == len(files)
    assert stats['skipped_files'] >= 1  # At least .gitignore
    assert stats['error_files'] == 0


@pytest.mark.asyncio
async def test_nonexistent_path():
    """Test error handling for nonexistent path."""
    worker = FileDiscoveryWorker(Path("/nonexistent/path"), FileFilter.ALL)
    
    with pytest.raises(FileNotFoundError):
        await worker.discover_files()


@pytest.mark.asyncio
async def test_not_directory():
    """Test error handling for non-directory path."""
    # Create a file instead of directory
    temp_file = Path(tempfile.mktemp())
    temp_file.write_text("test")
    
    worker = FileDiscoveryWorker(temp_file, FileFilter.ALL)
    
    with pytest.raises(NotADirectoryError):
        await worker.discover_files()
    
    temp_file.unlink()


if __name__ == '__main__':
    pytest.main([__file__, "-v"])
