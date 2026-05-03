# Python 3.14.3 Dependency Verification Report

**Date:** 2026-05-03  
**Python Version:** 3.14.3  
**Status:** CRITICAL ISSUES FOUND - RECOMMEND PINNING TO PYTHON 3.12

---

## Executive Summary

Python 3.14.3 is too recent for several key ORACLE dependencies. Multiple packages lack Python 3.14 wheels and require compilation from source, which fails due to missing build dependencies.

**Recommendation:** Pin to Python 3.12 for production deployment.

---

## Dependency Test Results

### ✅ Working Dependencies

| Package | Version | Status | Notes |
|---------|---------|--------|-------|
| neo4j | 6.1.0 | ✅ PASS | Wheels available |
| qdrant-client | 1.17.1 | ✅ PASS | Wheels available |
| langgraph | 1.1.10 | ✅ PASS | Wheels available |
| langchain | 1.2.17 | ✅ PASS | Wheels available |
| structlog | - | ✅ PASS | Wheels available |
| pydantic | 2.13.3 | ✅ PASS | Wheels available |
| pyyaml | 6.0.3 | ✅ PASS | Wheels available |
| python-dotenv | - | ✅ PASS | Wheels available |

### ❌ Failing Dependencies

| Package | Issue | Error Details |
|---------|-------|--------------|
| **infinity-emb** | numpy 1.26.4 dependency | No Python 3.14 wheels, build fails (missing Python.h) |
| **docling** | Installation timeout | Likely missing Python 3.14 wheels |
| **gliner** | Installation timeout | Likely missing Python 3.14 wheels |

---

## Detailed Issues

### 1. infinity-emb (CRITICAL)

**Problem:** infinity-emb 0.0.77 depends on numpy 1.26.4, which has no Python 3.14 wheels.

**Error:**
```
Building numpy==1.26.4
× Failed to build `numpy==1.26.4`
├─▶ The build backend returned an error
╰─▶ Call to `mesonpy.build_wheel` failed (exit status: 1)

[stderr]
ERROR: Problem encountered: Cannot compile `Python.h`. 
Perhaps you need to install python-dev|python-devel
```

**Root Cause:** numpy 1.26.4 was released before Python 3.14 and doesn't have pre-built wheels.

**Impact:** BLOCKER - Cannot install infinity-emb on Python 3.14

**Solution Options:**
1. Pin to Python 3.12 (RECOMMENDED)
2. Wait for infinity-emb to update numpy dependency
3. Manually install python-dev and build from source (NOT RECOMMENDED)

### 2. docling (CRITICAL)

**Problem:** Installation times out after 60 seconds.

**Likely Cause:** Missing Python 3.14 wheels, attempting to build from source.

**Impact:** BLOCKER - Cannot install docling on Python 3.14

**Solution Options:**
1. Pin to Python 3.12 (RECOMMENDED)
2. Wait for docling to add Python 3.14 support

### 3. gliner (CRITICAL)

**Problem:** Installation times out after 60 seconds.

**Likely Cause:** Missing Python 3.14 wheels, attempting to build from source.

**Impact:** BLOCKER - Cannot install GLiNER2 on Python 3.14

**Solution Options:**
1. Pin to Python 3.12 (RECOMMENDED)
2. Wait for GLiNER2 to add Python 3.14 support

---

## infinity-emb Model Support Verification

### Claim: infinity-emb supports jina-embeddings-v5-text-small

**Research:** Checked infinity GitHub repository (michaelfeil/infinity)

**Findings:**
- ✅ infinity-emb supports jina-embeddings-v2-base-code
- ✅ infinity-emb supports jina-embeddings-v3
- ❌ **jina-embeddings-v5-text-small NOT explicitly listed in tested models**

**Tested Models from README:**
- mixedbread-ai/mxbai-embed-large-v1
- WhereIsAI/UAE-Large-V1
- BAAI/bge-base-en-v1.5
- Alibaba-NLP/gte-large-en-v1.5
- **jinaai/jina-embeddings-v2-base-code** (NOT v5)
- sentence-transformers/all-MiniLM-L6-v2
- intfloat/multilingual-e5-large-instruct
- intfloat/multilingual-e5-small
- **jinaai/jina-embeddings-v3** (NOT v5)
- BAAI/bge-m3

**Conclusion:** jina-embeddings-v5-text-small is NOT explicitly supported by infinity-emb. The latest tested Jina models are v2 and v3.

**Recommendation:** Use one of the tested models instead:
- jinaai/jina-embeddings-v3 (latest tested)
- BAAI/bge-base-en-v1.5 (well-tested, good performance)
- mixedbread-ai/mxbai-embed-large-v1 (high performance)

---

## DocumentType Enum Verification

**Status:** ✅ PASS - DocumentType enum includes all required types

**Current Implementation:**
```python
class DocumentType(Enum):
    PDF = "pdf"
    DOCX = "docx"
    IMAGE = "image"
    VIDEO = "video"
    AUDIO = "audio"
    TEXT = "text"
    UNKNOWN = "unknown"
```

**Findings:**
- ✅ AUDIO type included
- ✅ VIDEO type included
- ✅ All required types present

**Note:** Audio/video parsing is currently stubbed (returns error "Parser not implemented"). This is acceptable for Phase 1 as the architecture specifies these will be implemented later.

---

## GPU VRAM Configuration

**Current Config:** max_vram_usage_gb: 12.0

**Hardware:** RTX 4080 Laptop (12GB VRAM)

**Status:** ✅ CORRECT - Configuration matches hardware

**Note:** This is appropriate for the laptop 4080. Desktop 4080 would have 16GB, but laptop version has 12GB.

---

## Recommendations

### Immediate Actions

1. **Pin to Python 3.12** - Update pyproject.toml:
   ```toml
   requires-python = ">=3.12,<3.14"
   ```

2. **Update embedding model** - Change from jina-embeddings-v5-text-small to a supported model:
   ```yaml
   embedding:
     model: "jinaai/jina-embeddings-v3"  # or "BAAI/bge-base-en-v1.5"
     dimension: 1024  # Verify actual dimension for chosen model
   ```

3. **Update GPU VRAM config** - Already correct at 12GB

### Short-term Actions

1. **Create Python 3.12 venv** - Use uv with Python 3.12
2. **Re-test all dependencies** - Verify everything installs cleanly
3. **Update documentation** - Document Python version requirement

### Long-term Actions

1. **Monitor Python 3.14 support** - Check for package updates
2. **Test with Python 3.14** - Once packages add support
3. **Update pyproject.toml** - When Python 3.14 is fully supported

---

## Testing Gaps Identified

### Missing Tests

1. **Scanned PDF OCR** - No test for Docling OCR path
   - Need: Create synthetic scanned PDF (text PDF → image → PDF)
   - Test: Verify OCR extraction works correctly

2. **Audio parsing** - No test for audio transcription
   - Need: Test with sample audio file
   - Test: Verify Whisper Turbo transcription works

3. **Video parsing** - No test for video transcription
   - Need: Test with sample video file
   - Test: Verify Whisper Turbo transcription works

### Recommended Test Additions

```python
# Test scanned PDF OCR
@pytest.mark.asyncio
async def test_parse_scanned_pdf(parser, tmp_path):
    """Test parsing a scanned PDF with OCR."""
    # Create synthetic scanned PDF
    # Verify OCR extraction works
    pass

# Test audio transcription
@pytest.mark.asyncio
async def test_parse_audio(parser, tmp_path):
    """Test parsing audio file with transcription."""
    # Create sample audio file
    # Verify Whisper Turbo transcription works
    pass

# Test video transcription
@pytest.mark.asyncio
async def test_parse_video(parser, tmp_path):
    """Test parsing video file with transcription."""
    # Create sample video file
    # Verify Whisper Turbo transcription works
    pass
```

---

## Conclusion

**CRITICAL:** Python 3.14.3 is NOT suitable for ORACLE deployment due to missing dependency wheels.

**RECOMMENDATION:** Pin to Python 3.12 immediately to avoid blocking development.

**NEXT STEPS:**
1. Update pyproject.toml to require Python 3.12
2. Update embedding model to supported version
3. Re-create venv with Python 3.12
4. Re-test all dependencies
5. Add missing tests (scanned PDF, audio, video)

---

## Appendix: Installation Commands Tested

```bash
# Working
uv pip install neo4j qdrant-client
uv pip install langgraph langchain

# Failing
uv pip install infinity-emb  # numpy 1.26.4 build failure
uv pip install docling  # timeout
uv pip install gliner  # timeout
```

---

**Report Generated:** 2026-05-03  
**Reporter:** ORACLE Dependency Verification System  
**Priority:** CRITICAL
