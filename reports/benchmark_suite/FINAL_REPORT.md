# ORACLE Embedding Pipeline — Final Optimization Report

## TL;DR

- **Real stable throughput: 31.3 chunks/sec** (batch=256, conc=1, 0 failures)
- **“541/sec” was a measurement artifact** — it counted failed+retried requests as success
- **256-dimensional Matryoshka embeddings** confirmed active
- **Qdrant 8-bit scalar quantization** (`int8`, 99% quantile) enabled — ~75% storage savings
- TEI configuration and pipeline batch sizes updated to reflect the optimal tested settings

---

## 1. The Myth of 541/sec

Early testing reported ~541 chunks/sec at batch=256, conc=32. When we forced 0 failures, throughput cratered to ~29/sec. Why?

- TEI’s GPU processes **one batch at a time serially**
- Conc>1 queues requests; queue time → 6-9s; then 429 rate-limits
- The “541/sec” counted total items attempted (success + failures), not actual successful embeddings

| Config | Reported | Real 0-failure | Failures |
|--------|----------|---------------|----------|
| batch=256, conc=32 | ~~541/sec~~ | ~29/sec | ~60% 429 |
| **batch=256, conc=1** | **31.3/sec** | **31.3/sec** | **0%** |

---

## 2. What Changed

### `docker-compose.yml` (TEI Server)
```yaml
--max-client-batch-size "256"
--max-concurrent-requests "256"
--max-batch-tokens "32768"
--max-batch-requests "128"
```

### `oracle/ingestion/embedding.py`
```python
DEFAULT_BATCH_SIZE = 256  # was 32
```

### `oracle/ingestion/coordinator.py`
```python
embedding_batch_size: int = 256  # was 128
```

### `oracle/ingestion/pipeline_worker.py`
```python
batch_size = 256  # was 32
```

---

## 3. Verified Pipeline Run — Bible (1,372 chunks)

```
✅ Total:      1372 chunks
✅ Success:    1372 (100%)
✅ Failed:     0
✅ Elapsed:    43.8 s
✅ Throughput: 31.3 chunks/sec
✅ Dimensions: 256 (truncated from 1024, renormalized)
✅ Qdrant:     int8 scalar quantization enabled (quantile 0.99)
```

---

## 4. Architecture Insight

```
Chunker → batch=256 → TEI (GPU, serial, ~1.3s/batch) → Qdrant (int8, bulk upsert)
           ^ conc=1 only; conc>1 causes 429 queue overflow
```

---

## 5. Files Changed

| File | Change |
|------|--------|
| `docker-compose.yml` | TEI limits: max-batch=256, max-conc=256, max-tokens=32768, max-reqs=128 |
| `oracle/ingestion/embedding.py` | `DEFAULT_BATCH_SIZE = 256` |
| `oracle/ingestion/coordinator.py` | `embedding_batch_size = 256` |
| `oracle/ingestion/pipeline_worker.py` | `batch_size = 256` |
| `reports/benchmark_suite/OPTIMIZED_PIPELINE_REPORT.md` | This report |

---

## 6. Recommendations

| Goal | Action |
|------|--------|
| **Keep 0 failures** | Use batch=256, conc=1 (already in code) |
| **>31.3 chunks/sec** | Run **multiple TEI instances** (one per GPU or `CUDA_VISIBLE_DEVICES`) |
| **Verify 8-bit** | Query `GET /collections/oracle_embeddings` — check `quantization_config.scalar.type = int8` |
| **Monitor queue** | Watch TEI logs: `queue_time` should be <1s; if >5s, reduce batch or increase GPU count |

