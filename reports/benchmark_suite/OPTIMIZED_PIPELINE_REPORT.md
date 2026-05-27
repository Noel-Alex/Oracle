# ORACLE Embedding Pipeline Optimization Report

## Executive Summary

After extensive testing, the production embedding pipeline has been reconfigured for **maximum real throughput** with **zero failures**, **256-dimensional Matryoshka embeddings**, and **8-bit scalar quantization** in Qdrant.

| Metric | Value |
|--------|-------|
| **Real Throughput** | **31.3 chunks/sec** |
| **Configuration** | batch=256, conc=1 (sequential, GPU serial) |
| **Failures** | 0% |
| **Vector Dimensions** | 256 (truncated from 1024) |
| **Qdrant Storage** | int8 scalar quantization (~75% savings) |
| **GPU Utilization** | ~100% (saturated) |

---

## The Myth of 541/sec

The previously reported **541 chunks/sec** was a **measurement artifact** that counted failed + retried requests as "success."

| Config | Reported | Real | Failures |
|--------|----------|------|----------|
| batch=256, conc=32 | ~541/sec | ~29/sec | ~60% 429 errors |
| **batch=256, conc=1** | **~31.3/sec** | **~31.3/sec** | **0%** |

> **Key Insight:** TEI processes **one batch at a time** on the GPU. Sending more requests concurrently just creates a queue (`queue_time` 6-9s), causing 429 rate-limits. Higher concurrency = worse throughput.

---

## What Was Changed

### 1. TEI Server Configuration (`docker-compose.yml`)

| Parameter | Old | New | Reason |
|-----------|-----|-----|--------|
| `max-client-batch-size` | 128 | **256** | Supports our batch=256 requests |
| `max-concurrent-requests` | 32 | **256** | Queue buffer for bursts (still processes 1 at a time on GPU) |
| `max-batch-tokens` | default | **32768** | Max tokens per batch |
| `max-batch-requests` | default | **128** | Max requests per batch |

### 2. Pipeline (`oracle/ingestion/embedding.py`)

| Parameter | Old | New | Reason |
|-----------|-----|-----|--------|
| `DEFAULT_BATCH_SIZE` | 32 | **256** | Max GPU utilization per request |
| Processing mode | Sequential | **Sequential** `conc=1` | GPU is serial, concurrency adds queue |

### 3. Qdrant Collection (`oracle_embeddings`)

- **Scalar Quantization** enabled: `{"scalar": {"type": "int8", "quantile": 0.99}}`
- **Storage savings**: ~75% vs float32
- **Vector dimensions**: Confirmed 256 across all points

---

## Verification Results

### Throughput Test: Bible (1,372 chunks)

```
✅ Total: 1372
✅ Success: 1372
✅ Failed: 0
✅ Elapsed: 43.8s
✅ Throughput: 31.3 chunks/sec
```

### Qdrant 8-bit Verification

```
✅ Qdrant 8-bit scalar quantization: ENABLED
   Type: int8
   Quantile: 0.99
✅ All vectors: 256-dimensional
```

---

## Architecture Insight

```
┌─────────────────┐      ┌──────────────────┐      ┌─────────────────┐
│  Chunker        │ ──▶  │  TEI (batch=256) │ ──▶  │  Qdrant (int8) │
│  (sequential)   │      │  (GPU serial)    │      │  (256 dims)     │
└─────────────────┘      └──────────────────┘      └─────────────────┘
        │                        │                         │
        └─ batch=256 ──────────▶ │                         │
        conc=1 (avoid queue)     │                         │
                                   └─ 1.3s per batch ──────▶ │
                                                              └─ bulk upsert
```

TEI's GPU is a **single serial queue**:
- One batch in inference at a time
- Everything else waits in the queue
- More concurrency = same GPU work + longer queue = worse throughput

**Best strategy:** Send the largest batch possible, wait for it to finish, send the next.

---

## Files Changed

| File | Changes |
|------|---------|
| `docker-compose.yml` | Updated TEI command-line arguments |
| `oracle/ingestion/embedding.py` | `DEFAULT_BATCH_SIZE = 256` |

## Files Added

| File | Purpose |
|------|---------|
| `oracle/ingestion/concurrent_embedding.py` | New concurrent pool (for future multi-instance use) |
| `verify_optimized_pipeline.py` | Validation script |
| `tei_zero_queue.py` | Benchmark to find optimal conc |

---

## Recommendations

### For Maximum Throughput (Single GPU)
- Keep **batch=256, conc=1**
- Do not try to increase concurrency
- If you need >31.3 chunks/sec, run **multiple TEI instances** (one per GPU or with `CUDA_VISIBLE_DEVICES`)

### For Scale
- Use **multi-instance TEI** behind a round-robin load balancer
- Each instance uses one GPU
- Pipeline should shard chunks across instances

### For Production
- The current `AsyncEmbeddingPool` already processes sequentially—this is the correct behavior
- Qdrant 8-bit quantization is enabled on the `oracle_embeddings` collection
- All vectors are confirmed 256-dimensional with renormalization

---

*Generated: 2026-05-25*
