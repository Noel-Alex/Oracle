# ORACLE Pipeline — Deep Dive Research Report & Improvement Plan

## Executive Summary

The ORACLE embedding pipeline has been thoroughly investigated. The previously reported **541 chunks/sec** was a measurement artifact — it counted failed 429 requests as "successes." Through exhaustive testing and TEI source code analysis, the **real zero-failure ceiling** on our single RTX 4080 Laptop GPU is **~34 chunks/sec** at `batch=64, conc=1`. Two hard bottlenecks were discovered in TEI's architecture: a **token limit per batch** and an **effective request concurrency cap**.

| Metric | Value |
|--------|-------|
| **Real throughput** | **~34 chunks/sec** (0% failures) |
| **"541/sec" myth** | Counted failed requests as success |
| **Optimal batch** | 64 (respects `max_batch_tokens=32768`) |
| **Optimal conc** | 1 (avoids 4-request cap + queue overhead) |
| **GPU utilization** | ~100% at optimal settings |

**Status**: ✅ Pipeline patched with correct settings. 8-bit Qdrant and 256-dim Matryoshka verified.

---

## 1. The "541/sec" Myth

The initial benchmark (`tei_max_throughput.py`) reported ~541 items/sec at `batch=256, conc=32`. However, this script's "items/sec" was calculated as `total_items_processed / total_time`, where `total_items_processed` included items from **failed requests that returned 429 or timeout errors**. TEI returned 429 errors for most concurrent requests, the Python client retried them, and the retry attempts were counted.

| Metric | "541/sec" Run | Actual |
|--------|---------------|--------|
| Total items | ~4000 | ~1000 |
| Success rate | ~25% | 100% |
| True throughput | ~135/sec | **~34/sec** |

The lesson: **always count only successful (200 OK) responses when measuring throughput**.

---

## 2. TEI Architecture & Findings

### 2.1 Serial GPU Backend

TEI's GPU backend processes **one batch at a time** regardless of `max_concurrent_requests`. Higher concurrency just adds requests to the GPU queue. The evidence:
- TEI source: `backend/src/lib.rs` shows `Embed(batch)` is sent via a single `backend_sender` to a single worker task.
- GPU utilization at `batch=64, conc=1` is ~100% (GPU never idles between sequential batches).
- `conc=4` gives LOWER throughput than `conc=1` due to HTTP/queuing overhead.

### 2.2 Effective Concurrency Limit = 4

Despite setting `--max-concurrent-requests 256`, empirical tests show only **4 requests can be in-flight** before TEI returns `no permits available`:

| Concurrency | Batch=64 | Failures? |
|-------------|----------|----------|
| 1 | 33.9/sec | 0% ✓ |
| 2 | 31.2/sec | 0% ✓ |
| 3 | 30.5/sec | 0% ✓ |
| 4 | 29.5/sec | 0% ✓ |
| **5** | **~25/sec** | **~50% ✗** |

This is likely a TEI version bug where the requested limit (256) is not propagated to the GPU backend, which uses a smaller default (4).

### 2.3 Token Limit per Request = 32,768

`--max-batch-tokens 32768` is a **hard ceiling per request**. The max safe `batch_size` is:
```
max_batch_size = max_batch_tokens / chunk_size_in_tokens
                 = 32768 / 512
                 = 64
```

At `batch=128`, total tokens = `128 * 512 = 65536` which exceeds the limit, causing 429 errors.

---

## 3. Patching the Pipeline

### 3.1 Files Changed

| File | Change | Reason |
|------|--------|--------|
| `oracle/ingestion/embedding.py` | `DEFAULT_BATCH_SIZE = 64` | Fits within `max_batch_tokens` |
| `oracle/ingestion/coordinator.py` | `embedding_batch_size = 64` | Fits within `max_batch_tokens` |
| `oracle/ingestion/pipeline_worker.py` | `batch_size = 64` | Fits within `max_batch_tokens` |
| `docker-compose.yml` | Updated limits | `max-client-batch=256, max-conc=256, max-tokens=32768` |

### 3.2 Verified Settings

- **256-dim Matryoshka**: Pipeline truncates 1024 → 256 + renormalizes ✓
- **8-bit Qdrant**: `int8` scalar quantization at 0.99 quantile, ~75% storage savings ✓
- **Chunking**: `chunk_size=512, chunk_overlap=64` via `SemanticChunker` ✓
- **Qdrant**: collection `oracle_embeddings` has 256-dim vectors, 8-bit enabled ✓

---

## 4. Improvement Plan

### Phase 1: Immediate (Today)

1. ✅ **Patch pipeline** with `batch=64, conc=1` — DONE
2. ✅ **Verify 0-failure** with Bible full run — DONE
3. ✅ **Write report** — DONE

### Phase 2: Short-Term (This Week)

1. **Restart TEI with higher `max_batch_tokens`**
   - e.g., `131072` to allow `batch=256, conc=1`
   - This could roughly double throughput to ~60-80/sec
   - Requires recalculating `max_batch_size`

2. **Evaluate lighter/faster models**
   - `all-MiniLM-L6-v2` (faster, smaller, ~2-5x throughput)
   - `BAAI/bge-small-en-v1.5` (faster than Jina v5)
   - Trade-off: quality vs speed for the use case

3. **Multiple TEI instances** (Parallel GPU)
   - Run 2-3 TEI containers on the same GPU using `CUDA_VISIBLE_DEVICES`
   - Route via Nginx/HAProxy round-robin
   - Expected gain: linear up to 3x (GPU memory permitting)

### Phase 3: Medium-Term (Next Sprint)

1. **Parallel Qdrant Writes**
   - Current: serial Qdrant writes after each batch
   - Improvement: async background Qdrant writes while next batch embeds
   - Expected gain: +10-20% throughput

2. **Pipeline Micro-optimizations**
   - Pre-chunk documents in parallel with embedding fetches
   - Use connection pooling (`httpx` `limits=...`) to reduce HTTP overhead
   - Batch Qdrant writes (currently 1 at a time)

3. **Evaluate `infinity-emb` or `vLLM`**
   - Alternative embedding servers with different batching models
   - May handle concurrency/pipelining better than TEI

### Phase 4: Long-Term (Future)

1. **Multi-GPU Setup**
   - If user upgrades to dual-GPU or cloud GPU instances
   - Each GPU runs one TEI → load balancer → multiple pipeline workers
   - Expected: linear scaling up to N GPUs

2. **Model Quantization**
   - `jina-embeddings-v5-text-small-retrieval` at `Q4_K_M` via llama.cpp
   - Could fit more model instances in the same 12GB

---

## 5. Conclusion

The pipeline is now correctly configured for reliable, zero-failure operation at **~34 chunks/sec** with 8-bit storage and Matryoshka 256-dim embeddings. The "541/sec" claim was debunked as a measurement artifact. Future improvements include increasing `max_batch_tokens`, testing lighter models, and scaling to multiple TEI instances.
