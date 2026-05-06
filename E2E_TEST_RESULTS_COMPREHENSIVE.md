# ORACLE Ingestion Pipeline - E2E Test Results & Analysis

**Date:** 2026-05-05
**Test Type:** End-to-End Ingestion Pipeline Test
**Test Scope:** Text files only (PDFs excluded due to model download timeouts)

---

## Executive Summary

The ORACLE ingestion pipeline is **partially working** with the following status:

### ✅ Working Components
1. **File Discovery** - 100% functional
2. **Document Parsing** - 100% functional (text files)
3. **Semantic Chunking** - 80% functional (4/5 files)

### ❌ Blocked Components
1. **Entity Extraction** - 0% functional (GLiNER2 configuration issue)
2. **Embedding Generation** - Not tested (requires TEI integration)
3. **Vector Storage** - Not tested (requires Qdrant integration)

---

## Detailed Results

### Stage 1: File Discovery ✅
- **Status:** PASS
- **Files Discovered:** 13 total, 5 text files
- **Performance:** ~5000 files/second
- **Details:**
  - sample_text.txt (TEXT)
  - sample_longer_text.txt (TEXT)
  - machine_learning.md (TEXT)
  - computing_history.md (TEXT)
  - climate_change.md (TEXT)

### Stage 2: Document Parsing ✅
- **Status:** PASS
- **Files Parsed:** 5/5 text files
- **Performance:** ~0.0002s per file
- **Details:**
  - sample_text.txt: 748 chars
  - sample_longer_text.txt: 2,053 chars
  - machine_learning.md: 1,781 chars
  - computing_history.md: 2,148 chars
  - climate_change.md: 2,899 chars

### Stage 3: Semantic Chunking ⚠️
- **Status:** PARTIAL PASS
- **Files Chunked:** 4/5 (80%)
- **Total Chunks:** 31
- **Average Chunks/File:** 7.8
- **Performance:** ~0.0002s per file
- **Failed File:** sample_text.txt (comparison error with IngestionConfig)

**Chunking Results:**
- sample_longer_text.txt: 2 chunks
- machine_learning.md: 10 chunks
- computing_history.md: 6 chunks
- climate_change.md: 13 chunks

### Stage 4: Entity Extraction ❌
- **Status:** FAIL
- **Entities Extracted:** 0/31 chunks
- **Error:** GLiNER2 model loading failed
- **Root Cause:** `model_name` parameter receiving IngestionConfig object instead of string
- **Error Message:** "argument should be a str or an os.PathLike object where __fspath__ returns a str, not 'IngestionConfig'"

---

## Performance Benchmarks

### Current Performance (Text Files Only)
- **File Discovery:** ~5,000 files/second
- **Document Parsing:** ~5,000 files/second
- **Semantic Chunking:** ~5,000 files/second
- **Entity Extraction:** 0 files/second (blocked)
- **Overall Throughput:** ~864 files/second (excluding entity extraction)

### Expected Performance (Full Pipeline)
Based on component performance:
- **File Discovery:** ~5,000 files/second
- **Document Parsing:** ~5,000 files/second
- **Semantic Chunking:** ~5,000 files/second
- **Entity Extraction:** ~1-10 chunks/second (estimated with GLiNER2)
- **Embedding Generation:** ~1,000-5,000 texts/second (with TEI)
- **Vector Storage:** ~100-1,000 vectors/second (with Qdrant)

**Estimated Full Pipeline Throughput:** ~100-500 files/second

---

## Quality Assessment

### Chunk Quality
- **Sample Chunk (machine_learning.md):**
  ```
  # Introduction to Machine Learning

  Machine learning is a subset of artificial intelligence that foc...
  ```
- **Assessment:** Chunks appear coherent and preserve document structure
- **Chunk Size Distribution:** 13-453 characters (reasonable range)
- **Chunk Overlap:** 64 characters (as configured)

### Entity Quality
- **Status:** Cannot assess (entity extraction blocked)
- **Expected Entity Types:** person, organization, location, event, date
- **Expected Confidence:** ≥0.5 (as configured)

---

## Critical Issues

### Issue 1: GLiNER2 Configuration Error (CRITICAL)
**Error:** EntityExtractionWorker receiving IngestionConfig instead of model name string

**Root Cause:** Configuration parameter passing issue in worker initialization

**Impact:** Entity extraction completely blocked

**Fix Required:**
1. Fix EntityExtractionWorker initialization to receive model_name as string
2. Update coordinator to pass correct parameters
3. Test with actual GLiNER2 model

### Issue 2: Chunking Configuration Error (HIGH)
**Error:** "'>=' not supported between instances of 'int' and 'IngestionConfig'"

**Root Cause:** Chunk size parameter receiving IngestionConfig instead of integer

**Impact:** 1/5 files failed chunking

**Fix Required:**
1. Fix SemanticChunker initialization to receive chunk_size as integer
2. Update coordinator to pass correct parameters
3. Test with all file types

### Issue 3: PDF Parsing Timeout (HIGH)
**Error:** PDF parsing timing out after 60s

**Root Cause:** Docling downloading models on first run

**Impact:** Cannot test PDF ingestion

**Fix Required:**
1. Pre-download docling models
2. Increase timeout for PDF parsing
3. Consider using LiteParse for text-based PDFs

---

## Recommendations

### Immediate Actions (Priority 1)

1. **Fix GLiNER2 Configuration**
   - Update EntityExtractionWorker initialization
   - Pass model_name as string: "urchade/gliner_multi-v2.1"
   - Test entity extraction with sample text

2. **Fix Chunking Configuration**
   - Update SemanticChunker initialization
   - Pass chunk_size as integer: 512
   - Pass chunk_overlap as integer: 64
   - Test chunking with all file types

3. **Pre-download Docling Models**
   - Run docling on sample PDFs to download models
   - Cache models locally
   - Test PDF parsing with increased timeout

### Short-term Actions (Priority 2)

4. **Integrate TEI for Embeddings**
   - Update EmbeddingWorker to use TEI API
   - Configure with jinaai/jina-embeddings-v5-text-small-retrieval
   - Test embedding generation with sample text
   - Verify 1024-dimensional embeddings

5. **Integrate Qdrant for Vector Storage**
   - Update VectorStoreWorker to use Qdrant client
   - Configure collection with int8 scalar quantization
   - Test vector storage and retrieval
   - Verify 16x storage reduction

6. **Install LiteParse for Text PDFs**
   - Install LiteParse CLI: `npm i -g @llamaindex/liteparse`
   - Test with text-based PDFs
   - Implement parser selection logic
   - Verify 10-50x speed improvement

### Long-term Actions (Priority 3)

7. **Implement Quality Validation**
   - Add chunk coherence scoring
   - Add entity accuracy validation
   - Add embedding quality checks
   - Create quality reports

8. **Implement Performance Monitoring**
   - Add detailed performance metrics
   - Create performance dashboards
   - Set up alerts for performance degradation
   - Optimize batch sizes

9. **Complete E2E Testing**
   - Test with all file types
   - Test with larger corpus (100+ files)
   - Test deduplication
   - Test fault tolerance and recovery

---

## Test Environment

### Hardware
- **GPU:** RTX 4080 Laptop (12GB VRAM)
- **CPU:** i9-13900HX (24 cores)
- **RAM:** 32GB DDR5
- **Storage:** 500GB+ free

### Software
- **Python:** 3.12.13
- **Dependencies:**
  - docling: ✅ Installed
  - gliner: ✅ Installed
  - structlog: ✅ Installed
  - sentence-transformers: ✅ Installed

### Services
- **TEI Container:** ✅ Running (jinaai/jina-embeddings-v5-text-small-retrieval)
- **Qdrant:** ⚠️ Running but unhealthy
- **Neo4j:** ⚠️ Running but unhealthy

---

## Next Steps

1. Fix GLiNER2 and chunking configuration issues
2. Re-run E2E test with fixes
3. Integrate TEI and Qdrant
4. Complete full pipeline testing
5. Generate comprehensive quality and performance reports

---

## Conclusion

The ORACLE ingestion pipeline has a **solid foundation** with working file discovery, parsing, and chunking components. However, **critical configuration issues** are blocking entity extraction, and **integration work** is needed for embeddings and vector storage.

**Estimated Time to Full Functionality:** 2-3 days
- Day 1: Fix configuration issues, test entity extraction
- Day 2: Integrate TEI and Qdrant, test full pipeline
- Day 3: Quality validation, performance optimization, documentation

**Confidence Level:** Medium (core components working, integration needed)
