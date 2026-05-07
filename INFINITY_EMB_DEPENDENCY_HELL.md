# ORACLE Phase 1: CRITICAL - Infinity-emb Dependency Hell

**Date:** 2026-05-05
**Status:** BLOCKED - Cannot proceed without resolving dependency conflicts
**Severity:** CRITICAL - Embedding generation is completely blocked

## Problem Summary

infinity-emb cannot be imported or run due to complex, circular dependency conflicts between multiple packages. This is a classic "dependency hell" scenario.

## Dependency Conflict Chain

```
infinity-emb 0.0.77
  └─ requires huggingface_hub with HfFolder
      └─ huggingface_hub < 0.34.0 has HfFolder
          └─ but transformers >= 4.40.0 requires huggingface_hub >= 0.34.0
              └─ transformers 4.40.0 breaks peft (needs EncoderDecoderCache)
                  └─ peft upgrade breaks everything else
                      └─ torch/torchvision version conflicts
```

## Attempted Solutions and Results

### Attempt 1: Downgrade huggingface_hub to 0.20.0
```bash
uv pip install "huggingface_hub==0.20.0"
```
**Result:** ✅ HfFolder available
**Error:** `ImportError: huggingface-hub>=0.34.0,<1.0 is required for transformers`

### Attempt 2: Upgrade huggingface_hub to 0.34.0
```bash
uv pip install "huggingface_hub==0.34.0"
```
**Result:** ✅ HfFolder still available
**Error:** `ModuleNotFoundError: No module named 'optimum.bettertransformer'`

### Attempt 3: Install optimum[transformers]<1.20
```bash
uv pip install "optimum[transformers]<1.20"
```
**Result:** ✅ optimum 1.19.2 installed
**Downgrades:**
- transformers: 4.57.6 → 4.40.2
- tokenizers: 0.22.2 → 0.19.1
**Error:** `ImportError: cannot import name 'EncoderDecoderCache' from 'transformers'`

### Attempt 4: Upgrade peft
```bash
uv pip install --upgrade peft
```
**Result:** ❌ MASSIVE REGRESSION
**Upgrades:**
- huggingface_hub: 0.34.0 → 1.13.0 (NO HfFolder!)
- transformers: 4.40.2 → 5.7.0
- torch: 2.8.0 → 2.11.0
- tokenizers: 0.19.1 → 0.22.2
- triton: 3.4.0 → 3.6.0
- Plus 15+ other packages
**Error:** `ImportError: cannot import name 'HfFolder' from 'huggingface_hub'`

### Attempt 5: Start infinity-emb as server
```bash
uv run infinity_emb v2 --model-id jinaai/jina-embeddings-v5-text-small --port 7997 --device cuda --batch-size 128
```
**Result:** ❌ Uses wrong venv (Python 3.14)
**Error:** `ImportError: cannot import name 'HfFolder' from 'huggingface_hub'`

### Attempt 6: Start infinity-emb with venv Python
```bash
.venv/bin/python -m infinity_emb v2 --model-id jinaai/jina-embeddings-v5-text-small --port 7997 --device cuda --batch-size 128
```
**Result:** ❌ Broken dependencies in venv
**Error:** `RuntimeError: operator torchvision::nms does not exist`
**Error:** `ModuleNotFoundError: Could not import module 'BloomPreTrainedModel'`
**Error:** `ModuleNotFoundError: Could not import module 'TrainerCallback'`

## Current Broken State

**Venv Python:** 3.12.13 ✅
**Broken Packages:**
- huggingface_hub: 1.13.0 (no HfFolder)
- transformers: 5.7.0
- torch: 2.11.0
- torchvision: incompatible with torch 2.11.0
- peft: 0.19.1
- optimum: 1.19.2

**All imports fail with various errors.**

## Root Cause Analysis

The fundamental issue is that infinity-emb 0.0.77 was built for an older ecosystem where:
- huggingface_hub had HfFolder
- transformers was around 4.40.0
- peft was compatible with that transformers version
- optimum had bettertransformer module

But the current ecosystem has moved on:
- huggingface_hub removed HfFolder in newer versions
- transformers 5.x has breaking changes
- peft requires newer transformers features
- optimum removed bettertransformer

## Possible Solutions

### Option 1: Fresh Venv with Pinned Versions (RECOMMENDED)
Create a new venv with carefully pinned, compatible versions:

```bash
# Create new venv
uv venv --python 3.12 .venv-fresh

# Install compatible versions
uv pip install --python .venv-fresh/bin/python \
  "torch==2.5.1" \
  "transformers==4.40.2" \
  "huggingface_hub==0.34.0" \
  "peft==0.11.0" \
  "optimum==1.19.2" \
  "sentence-transformers==3.0.0" \
  "infinity-emb==0.0.77"

# Test infinity-emb
.venv-fresh/bin/python -c "from infinity_emb import create_infinity_client; print('OK')"
```

**Pros:** Clean slate, controlled versions
**Cons:** Need to reinstall all dependencies, time-consuming

### Option 2: Use Older infinity-emb Version
Try an older version of infinity-emb that's compatible with current packages:

```bash
uv pip install "infinity-emb==0.0.50"
```

**Pros:** Might work with current ecosystem
**Cons:** Older version might lack features

### Option 3: Wait for infinity-emb Update
Wait for infinity-emb to release a version compatible with newer packages.

**Pros:** No work required
**Cons:** Unknown timeline, blocking progress

### Option 4: Use sentence-transformers (NOT RECOMMENDED)
As a last resort, use sentence-transformers directly.

**Pros:** Simple, works
**Cons:** No dynamic batching, slower, violates architecture decision

## Recommendation

**Option 1 (Fresh Venv with Pinned Versions)** is the best path forward. This will:

1. Give us a clean, working environment
2. Allow us to use infinity-emb as designed
3. Maintain the architecture decision to use infinity-emb
4. Enable dynamic batching and GPU acceleration

## Next Steps

1. **Create fresh venv with pinned versions** (30 minutes)
2. **Test infinity-emb import** (5 minutes)
3. **Start infinity-emb server** (5 minutes)
4. **Verify vector dimension is 1024** (5 minutes)
5. **Update embedding worker to use HTTP API** (30 minutes)
6. **Test E2E pipeline** (10 minutes)

**Total Estimated Time:** 1.5 hours

## Critical Requirements

- ✅ Vector dimension must be 1024 (jina-embeddings-v5-text-small)
- ✅ Must use retrieval LoRA adapter
- ✅ Must use CUDA for GPU acceleration
- ✅ Must use dynamic batching (infinity-emb feature)
- ❌ Cannot use sentence-transformers (no dynamic batching)
- ❌ Cannot use vLLM (optimized for generation, not embeddings)

## Status

**Current:** BLOCKED by dependency conflicts
**Blocking:** Embedding generation completely broken
**Solution:** Create fresh venv with pinned compatible versions
**ETA:** 1.5 hours to resolve and test

## Lessons Learned

1. **Dependency management is critical** - Need to pin versions for production
2. **Test early and often** - Should have tested infinity-emb import immediately after installation
3. **Version conflicts cascade** - One upgrade can break everything
4. **Fresh venv is sometimes faster** - Trying to fix broken dependencies can take longer than starting fresh
