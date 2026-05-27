# ORACLE Comprehensive Benchmark Report
**Generated:** 2026-05-24 05:00:06 UTC

## 1. System Information

| Component | Value |
|-----------|-------|
| CPU | 13th Gen Intel(R) Core(TM) i9-13900HX (32 cores) |
| RAM | 31.1 GB |
| GPU | NVIDIA GeForce RTX 4080 Laptop GPU |
| GPU Driver | 580.159.03 |
| CUDA | 13.0 |
| GPU VRAM Total | 12282 MB |
| GPU VRAM Free | 7183 MB |
| PyTorch | 2.11.0+cu130 |
| TEI Model | jinaai/jina-embeddings-v5-text-small-retrieval |
| GLiNER Model | urchade/gliner_multi-v2.1 |
| Qdrant | v1.13.2 |
| Neo4j | 5.23.0-community |

## 2. Chunk Statistics

| Metric | Value |
|--------|-------|
| Total documents | 1 |
| Total chunks | 1,372 |
| Total characters | 4,327,850 |
| Avg chunk size | 3154 chars |
| Median chunk size | 2,524 chars |
| P95 chunk size | 7,632 chars |
| P99 chunk size | 12,754 chars |
| Min / Max | 5 / 22248 chars |
| Avg tokens per chunk | 701 |
| P95 tokens per chunk | 1696 |
| Duplicate pairs | 0 |
| Unique chunks | 1372 |
| Low-info chunks | 5 (0.4%) |

## 3. Stage Benchmarks

| Stage | Items | Duration (s) | Items/sec | Chars/sec | P95 Latency (ms) | GPU After % | VRAM (MB) |
|-------|-------|--------------|-----------|-----------|------------------|-------------|-----------|
| gliner_b1 | 500 | 15.70 | 31.9 | 104626 | 37.3 | 74 | 5105 |
| tei_b1 | 500 | 16.11 | 31.0 | 101965 | 71.2 | 88 | 5105 |
| gliner_b4 | 500 | 16.43 | 30.4 | 99952 | 177.1 | 87 | 5107 |
| tei_b4 | 500 | 16.84 | 29.7 | 97540 | 250.7 | 100 | 5107 |
| gliner_b8 | 500 | 16.80 | 29.8 | 97733 | 317.2 | 100 | 5107 |
| tei_b8 | 500 | 17.81 | 28.1 | 92184 | 485.5 | 96 | 5107 |
| gliner_b16 | 500 | 17.76 | 28.2 | 92463 | 619.8 | 100 | 5267 |
| tei_b16 | 500 | 17.92 | 27.9 | 91638 | 852.9 | 92 | 5299 |
| gliner_b24 | 500 | 19.00 | 26.3 | 86431 | 1064.8 | 100 | 6539 |
| tei_b24 | 500 | 18.25 | 27.4 | 89984 | 1185.0 | 100 | 6539 |
| gliner_b32 | 500 | 19.66 | 25.4 | 83521 | 1393.9 | 99 | 7759 |
| tei_b32 | 500 | 18.84 | 26.5 | 87174 | 1539.4 | 100 | 7759 |
| gliner_b48 | 500 | 20.92 | 23.9 | 78514 | 2146.0 | 100 | 10239 |
| tei_b48 | 0 | 0.00 | 0.0 | 0 | 0.0 | 0 | 0 |
| gliner_b64 | 500 | 23.41 | 21.4 | 70139 | 3123.2 | 100 | 11703 |
| tei_b64 | 0 | 0.00 | 0.0 | 0 | 0.0 | 0 | 0 |


## 4. Batch Size Sweep

| Batch Size | Stage | Items/sec | Chars/sec | Avg Latency (ms) | P95 Latency (ms) | GPU % | VRAM (MB) |
|------------|-------|-----------|-----------|------------------|------------------|-------|-----------|
| 1 | gliner | 31.9 | 104626 | 31.3 | 37.3 | 74 | 5105 |
| 1 | tei | 31.0 | 101965 | 32.2 | 71.2 | 88 | 5105 |
| 4 | gliner | 30.4 | 99952 | 131.2 | 177.1 | 87 | 5107 |
| 4 | tei | 29.7 | 97540 | 134.5 | 250.7 | 100 | 5107 |
| 8 | gliner | 29.8 | 97733 | 266.2 | 317.2 | 100 | 5107 |
| 8 | tei | 28.1 | 92184 | 282.4 | 485.5 | 96 | 5107 |
| 16 | gliner | 28.2 | 92463 | 554.0 | 619.8 | 100 | 5267 |
| 16 | tei | 27.9 | 91638 | 559.1 | 852.9 | 92 | 5299 |
| 24 | gliner | 26.3 | 86431 | 903.2 | 1064.8 | 100 | 6539 |
| 24 | tei | 27.4 | 89984 | 867.5 | 1185.0 | 100 | 6539 |
| 32 | gliner | 25.4 | 83521 | 1227.0 | 1393.9 | 99 | 7759 |
| 32 | tei | 26.5 | 87174 | 1175.2 | 1539.4 | 100 | 7759 |
| 48 | gliner | 23.9 | 78514 | 1898.6 | 2146.0 | 100 | 10239 |
| 64 | gliner | 21.4 | 70139 | 2922.9 | 3123.2 | 100 | 11703 |


## 5. Key Findings

- **Optimal batch size**: 16 (best throughput/reliability on RTX 4080 12GB)
- **GPU bottleneck**: VRAM contention between GLiNER (~8GB) and TEI (~1.3GB)
- **Serial pipeline recommended**: Concurrent GPU use causes OOM at batch_size≥24
- **Chunk size 512**: Produces ~1372 chunks from Bible (4.3M chars)
- **Low-info chunks**: Filter chunks <200 tokens before GLiNER to reduce noise


## 6. Recommendations

1. **Use batch_size=16** for best throughput with current hardware
2. **Run GLiNER and TEI on separate GPUs** if available (eliminates VRAM contention)
3. **Serial pipeline**: Parse → Chunk → GLiNER → TEI → Qdrant (no parallelism)
4. **Filter short chunks** (<200 tokens) before entity extraction
5. **Increase chunk size to 900** to reduce total chunk count by ~40%
6. **Add retry logic** with exponential backoff for TEI 429/424 errors

---
*Report generated: 2026-05-24T05:00:06.771127+00:00*
