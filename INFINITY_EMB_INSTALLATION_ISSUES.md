# ORACLE Phase 1: Infinity-emb Installation Issues

**Date:** 2026-05-05
**Status:** CRITICAL - Embedding Generation Blocked

## Problem Statement

infinity-emb cannot be imported due to complex dependency conflicts between:
- huggingface_hub (needs HfFolder for infinity-emb, but newer versions removed it)
- transformers (needs newer huggingface_hub)
- peft (needs specific transformers version)
- optimum (needs bettertransformer module)

## Attempted Solutions

### 1. Downgrade huggingface_hub to 0.20.0
```bash
uv pip install "huggingface_hub==0.20.0"
```
**Result:** ✅ HfFolder available
**Issue:** transformers requires huggingface_hub>=0.34.0

### 2. Upgrade huggingface_hub to 0.34.0
```bash
uv pip install "huggingface_hub==0.34.0"
```
**Result:** ✅ HfFolder still available
**Issue:** infinity-emb requires optimum.bettertransformer

### 3. Install optimum[transformers]<1.20
```bash
uv pip install "optimum[transformers]<1.20"
```
**Result:** ✅ optimum 1.19.2 installed
**Issue:** Downgraded transformers to 4.40.2, which broke peft (needs EncoderDecoderCache)

### 4. Upgrade peft
```bash
uv pip install --upgrade peft
```
**Result:** ❌ Upgraded too many packages including huggingface_hub back to 1.13.0 (no HfFolder)

## Current State

**Broken Dependencies:**
- huggingface_hub: 1.13.0 (no HfFolder)
- transformers: 5.7.0
- torch: 2.11.0
- peft: 0.19.1
- optimum: 1.19.2

**Error:**
```python
ImportError: cannot import name 'HfFolder' from 'huggingface_hub'
```

## Alternative Approach: HTTP Server

Instead of importing infinity-emb directly, start it as a server and use HTTP API:

```bash
uv run infinity_emb v2 \
  --model-id jinaai/jina-embeddings-v5-text-small \
  --port 7997 \
  --device cuda \
  --batch-size 128
```

Then use via HTTP:
```python
import httpx
response = httpx.post("http://localhost:7997/embeddings", json={
    "input": ["test"],
    "model": "jinaai/jina-embeddings-v5-text-small"
})
embedding = response.json()["data"][0]["embedding"]
print(f"Vector dimension: {len(embedding)}")  # Must print 1024
```

## Next Steps

1. **Wait for infinity-emb server to start** (currently running in background)
2. **Verify vector dimension is 1024**
3. **Update embedding worker to use HTTP API instead of direct import**
4. **Test E2E pipeline with HTTP-based embeddings**

## Critical Requirements

- ✅ Vector dimension must be 1024 (jina-embeddings-v5-text-small)
- ✅ Must use retrieval LoRA adapter
- ✅ Must use CUDA for GPU acceleration
- ✅ Must use dynamic batching (infinity-emb feature)
- ❌ Cannot use sentence-transformers (no dynamic batching)
- ❌ Cannot use vLLM (optimized for generation, not embeddings)

## Status

**Current:** infinity-emb server starting in background (proc_82001a7590a3)
**Blocking:** Dependency conflicts preventing direct import
**Solution:** Use HTTP API instead of direct import
**ETA:** 5-10 minutes for server to download model and start
