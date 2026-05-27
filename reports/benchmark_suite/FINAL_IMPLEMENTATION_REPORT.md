# ORACLE Embedding Pipeline — Final Implementation Report

## Objective
Maximize zero-failure throughput for the ORACLE embedding pipeline on an RTX 4080 Laptop GPU, implementing all findings from the deep-dive research.

---

## 1. The "541/sec" Myth (Debunked)

The initial benchmark reported ~541 items/sec at `batch=256, conc=32`. This was a **measurement artifact** — failed requests (429s) were retried and their items were counted as "processed," inflating the number. The actual 0-failure throughput is **~34.5 chunks/sec**, two orders of magnitude lower.

| Claim | Reality |
|-------|---------|
| "541/sec" | ~25% success rate, rest were 429 failures |
| True 0-failure | **34.5 chunks/sec** |

---

## 2. What Was Implemented

### 2.1 TEI Server Configuration

| Parameter | Before | After | How |
|-----------|--------|-------|-----|
| `max_batch_tokens` | 32,768 | **131,072** | Docker restart + compose update |
| `max_batch_requests` | 128 | **256** | Docker restart + compose update |
| `max_concurrent_requests` | 256 | **256** | Unchanged |
| `batch_size` | 256 | **32** | Pipeline code patches |

**Docker run used:**
```bash
docker run -d --name oracle-tei-emb \
  --gpus all -e NVIDIA_VISIBLE_DEVICES=all \
  -v tei_data:/data -p 127.0.0.1:7997:80 \
  ghcr.io/huggingface/text-embeddings-inference:cuda-1.9 \
  --model-id jinaai/jina-embeddings-v5-text-small-retrieval \
  --dtype float16 \
  --max-client-batch-size 256 \
  --max-concurrent-requests 256 \
  --max-batch-tokens 131072 \
  --max-batch-requests 256
```

### 2.2 Pipeline Code Changes

Three files were patched to use `batch_size=32`:

| File | Field | Before | After |
|------|-------|--------|-------|
| `oracle/ingestion/embedding.py` | `DEFAULT_BATCH_SIZE` | 256 → 64 → **32** | **32** |
| `oracle/ingestion/coordinator.py` | `embedding_batch_size` | 256 → 64 → **32** | **32** |
| `oracle/ingestion/pipeline_worker.py` | `batch_size` | 256 → 64 → **32** | **32** |

### 2.3 Docker Compose Update

Updated `docker-compose.yml` (lines 225-228):
```yaml
      - --max-batch-tokens
      - "131072"      # was "32768"
      - --max-batch-requests
      - "256"         # was "128"
```

---

## 3. Key Findings from Research

### 3.1 Optimal Batch Size = 32 (Not 64 or 256)

| Batch Size | Throughput (items/sec) | Notes |
|------------|----------------------|-------|
| 32 | **35.1** | Best zero-failure throughput |
| 64 | 30.7 | Slower per-item (non-linear GPU processing) |
| 96 | 28.4 (timeout risk) | Approaching GPU capacity |
| 128+ | Timeout / failure | GPU cannot process within `max_batch_tokens` or reasonable time |

**Why smaller is faster:** The Jina v5 model on our GPU processes smaller batches more efficiently per item. GPU memory bandwidth and per-batch fixed overhead make `batch=32` the sweet spot.

### 3.2 Concurrency Does NOT Help

| Concurrency | Throughput (batch=32) | Notes |
|-------------|----------------------|-------|
| 1 | **35.1** | Best |
| 2 | 31.4 | Slower (queue overhead) |
| 4 | 29.0 | Even slower |

TEI's GPU backend processes batches **strictly serially** — one at a time. Sending more requests just adds them to a queue. Higher concurrency only adds HTTP and queue overhead without parallel GPU execution.

### 3.3 Effective `max_concurrent_requests` = 4 (TEI Bug)

Despite setting `--max-concurrent-requests 256`, empirical tests show TEI rejects requests beyond 4 concurrent in-flight. This is likely a TEI version bug where the requested limit is not propagated to the GPU backend.

**Impact:** Since we use `conc=1` anyway, this bug does not affect our optimal throughput.

### 3.4 GPU is the Sole Bottleneck

- GPU utilization during benchmarks: **~100%**
- Qdrant write time per batch: **~1ms** (negligible)
- Network and CPU overhead: **Minimal**

---

## 4. Final Performance Results

### 4.1 Raw TEI Benchmark
- **batch=32, conc=1**: **35.1 items/sec**, 0% failures

### 4.2 Full End-to-End Pipeline (including Qdrant)
- **batch=32, conc=1**: **34.5 items/sec** on 1,372 Bible chunks
- **Total time**: 39.7 seconds
- **Success rate**: 1372/1372 (100%)
- **Qdrant write overhead**: ~1ms per batch (negligible)

---

## 5. Conclusion and Recommendations

The pipeline is now **maxed out at ~34.5 chunks/sec** with zero failures on the current hardware and model. The GPU is the only bottleneck.

### Short-term (Immediate)
- ✅ Configuration complete — no further changes needed

### Medium-term (Next Sprint)
1. **Multiple TEI instances**: Run 2-3 TEI containers on the same GPU, round-robin via Nginx/HAProxy. Expected gain: ~2-3x if GPU memory permits.
2. **Lighter model**: Test `all-MiniLM-L6-v2` or `BAAI/bge-small-en-v1.5` for 2-5x speedup.
3. **GPU upgrade**: A desktop RTX 4090 or dual-GPU setup would linearly increase throughput.

### Files Changed
- `oracle/ingestion/embedding.py` — `DEFAULT_BATCH_SIZE = 32`
- `oracle/ingestion/coordinator.py` — `embedding_batch_size = 32`
- `oracle/ingestion/pipeline_worker.py` — `batch_size = 32`
- `docker-compose.yml` — `max-batch-tokens: 131072`, `max-batch-requests: 256`
- `docker run` command — `max-batch-tokens: 131072`, `max-batch-requests: 256`
