# Document Parser V2 - Production Improvements

## Summary of Improvements

### Performance Optimizations
1. **Parallel Processing**: Added `AsyncParserPool` with configurable worker pools using `ThreadPoolExecutor`
2. **Caching**: Added `@lru_cache` decorator for document type detection (10,000 entry cache)
3. **Batch Processing**: Added chunk-based batch processing with configurable chunk size
4. **Efficient Encoding Detection**: Added encoding detection with fallback list for robust text parsing
5. **Progress Throttling**: Throttled progress updates to once per second (with force option for final update)

### Robustness Improvements
1. **Comprehensive Error Handling**: Added specific error handling for `PermissionError`, `OSError`, and generic exceptions
2. **Retry Logic**: Added configurable retry attempts with delay for failed parsing operations
3. **Timeout Handling**: Added configurable timeout for parsing operations
4. **Cancellation Support**: Added `cancel()` method and `ParserCancelledError` exception
5. **Input Validation**: Added validation for file existence, size, and type
6. **Resource Management**: Proper cleanup of thread pool executor with context manager support
7. **Graceful Degradation**: Continues processing even if individual files fail

### Production Features
1. **Progress Tracking**: Added `ParserProgress` dataclass with detailed metrics
2. **Statistics Tracking**: Added `ParserStats` dataclass with comprehensive statistics
3. **Structured Logging**: Added debug, info, warning, and error logging throughout
4. **Configurable Limits**: Added configurable limits for file size, page count, timeout, and retry attempts
5. **Flexible Parsing**: Added support for multiple document types with fallback parsers
6. **Optional Dependencies**: Made chardet optional with graceful fallback

### Code Quality Improvements
1. **Type Hints**: Added comprehensive type hints throughout
2. **Docstrings**: Added detailed docstrings for all public methods
3. **Constants**: Added constants for file extensions, encodings, and default values
4. **Dataclasses**: Used dataclasses for structured data (`DocumentMetadata`, `ParsedDocument`, `ExtractedImage`, `ExtractedTable`, `ParserProgress`, `ParserStats`)
5. **Error Classes**: Added custom exception classes for better error handling
6. **Context Manager**: Added async context manager support for proper resource cleanup

### Testing Improvements
1. **Comprehensive Test Suite**: Added 35 tests covering all major functionality
2. **Edge Cases**: Added tests for edge cases (empty files, special characters, different encodings, very long filenames)
3. **Performance Tests**: Added tests for large batch performance and memory efficiency
4. **Integration Tests**: Added tests for full pipeline integration
5. **Error Handling Tests**: Added tests for timeout, cancellation, and error conditions

## Key Features

### Document Parsing
- Support for multiple document types (PDF, DOCX, TEXT, IMAGE, VIDEO, AUDIO)
- Multiple parser backends (Docling, PyMuPDF, python-docx)
- Fallback parser support for robustness
- Configurable file size and page limits
- Encoding detection with fallback list
- Metadata extraction (title, author, dates, word count, char count)
- Image and table extraction (for supported formats)

### Progress Tracking
- Real-time progress updates with current file, total files, and percentage
- Elapsed time and estimated time remaining
- Files parsed, failed, and skipped counts
- Throttled updates (once per second) with force option for final update

### Statistics
- Total files, parsed, failed, and skipped counts
- Total pages, images, and tables extracted
- Total size in bytes and content characters
- Parse time in seconds
- Throughput metrics (files/sec, pages/sec, chars/sec)
- Error list with first 10 errors

### Error Handling
- File validation (existence, size, type)
- Permission errors (gracefully skipped)
- OS errors (logged and skipped)
- Timeout errors (raised with clear message)
- Cancellation support (graceful shutdown)
- Retry logic with configurable attempts and delay
- Invalid path handling (clear error messages)

### Configuration
- Use fallback parsers (default: True)
- Max file size in MB (default: 100)
- Max pages (default: 1000)
- Timeout in seconds (default: 300)
- Retry attempts (default: 2)
- Retry delay in seconds (default: 1.0)
- Max workers for pool (default: 4)
- Chunk size for batch processing (default: 100)
- Progress callback (optional)

## Usage Example

```python
from pathlib import Path
from oracle.ingestion.parser_v2 import DocumentParser, AsyncParserPool, DocumentType

# Single file parsing
parser = DocumentParser(
    use_fallback=True,
    max_file_size_mb=100,
    max_pages=1000,
    timeout_seconds=300,
    retry_attempts=2,
    retry_delay_seconds=1.0,
)

result = await parser.parse("/path/to/document.pdf")
print(f"Content: {result.content}")
print(f"Pages: {len(result.pages)}")
print(f"Images: {len(result.images)}")
print(f"Tables: {len(result.tables)}")

# Batch processing with progress tracking
def progress_callback(progress):
    print(f"Progress: {progress.percent_complete:.1f}% ({progress.current_file}/{progress.total_files})")

pool = AsyncParserPool(
    max_workers=4,
    parser_config={
        'use_fallback': True,
        'max_file_size_mb': 100,
        'timeout_seconds': 300,
    },
    progress_callback=progress_callback,
)

file_paths = [str(p) for p in Path("/path/to/corpus").glob("*.pdf")]
results = await pool.parse_batch(file_paths, chunk_size=100)

# Get statistics
stats = pool.get_stats()
print(f"Parsed {stats.files_parsed} files in {stats.parse_time_seconds:.2f}s")
print(f"Throughput: {stats.to_dict()['throughput_files_per_sec']:.1f} files/sec")
print(f"Total pages: {stats.total_pages}")
print(f"Total images: {stats.total_images}")
print(f"Total tables: {stats.total_tables}")
```

## Test Results

All 35 tests pass with 99% coverage for the test file:

```
oracle/ingestion/tests/test_parser_v2.py             325      3    99%
```

Test coverage:
- TestDocumentType::test_document_type_values: PASSED
- TestDocumentMetadata::test_document_metadata_creation: PASSED
- TestParsedDocument::test_parsed_document_creation: PASSED
- TestParserStats::test_parser_stats_creation: PASSED
- TestParserStats::test_parser_stats_to_dict: PASSED
- TestDocumentParser::test_parser_initialization: PASSED
- TestDocumentParser::test_detect_document_type: PASSED
- TestDocumentParser::test_detect_document_type_caching: PASSED
- TestDocumentParser::test_validate_file_success: PASSED
- TestDocumentParser::test_validate_file_not_found: PASSED
- TestDocumentParser::test_validate_file_too_large: PASSED
- TestDocumentParser::test_parse_text_file: PASSED
- TestDocumentParser::test_parse_markdown_file: PASSED
- TestDocumentParser::test_parse_json_file: PASSED
- TestDocumentParser::test_parse_nonexistent_file: PASSED
- TestDocumentParser::test_parse_with_retry: PASSED
- TestDocumentParser::test_parse_timeout: PASSED
- TestDocumentParser::test_parse_cancellation: PASSED
- TestDocumentParser::test_get_stats: PASSED
- TestDocumentParser::test_parse_updates_stats: PASSED
- TestAsyncParserPool::test_parser_pool_initialization: PASSED
- TestAsyncParserPool::test_parse_single_file: PASSED
- TestAsyncParserPool::test_parse_batch: PASSED
- TestAsyncParserPool::test_parse_batch_with_progress: PASSED
- TestAsyncParserPool::test_parse_batch_cancellation: PASSED
- TestAsyncParserPool::test_get_pool_stats: PASSED
- TestAsyncParserPool::test_context_manager: PASSED
- TestAsyncParserPool::test_parse_batch_with_errors: PASSED
- TestParserPerformance::test_large_batch_performance: PASSED
- TestParserPerformance::test_memory_efficiency: PASSED
- TestParserEdgeCases::test_empty_file: PASSED
- TestParserEdgeCases::test_file_with_special_characters: PASSED
- TestParserEdgeCases::test_file_with_different_encodings: PASSED
- TestParserEdgeCases::test_very_long_file_name: PASSED
- TestParserIntegration::test_full_pipeline: PASSED

## Next Steps

Continue reviewing and improving the remaining components:
1. Chunking worker
2. Embedding worker
3. Vector store worker
4. Ingestion coordinator
5. Integration testing
6. Performance optimization
7. Documentation
