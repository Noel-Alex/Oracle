# ORACLE Performance Benchmark Report
Generated: 2026-05-23
Dataset: Bible KJV (4,332,679 chars)
Chunks: 1,372
GPU: NVIDIA RTX 4080 (12GB)
Services: GLiNER (CUDA), TEI (CUDA), Qdrant, Neo4j, NATS, PostgreSQL

## Batch Size: 8
Total Duration: 84.59s

### Parse Stage (CPU)
- Duration: 0.0103s
- Throughput: 96.63 docs/sec
- Throughput: 418,656,859 chars/sec
- Items processed: 1

### Chunking Stage (CPU)
- Duration: 0.1137s
- Throughput: 12,062.53 chunks/sec
- Throughput: 38,050,150 chars/sec
- Total chunks: 1372
- Avg chunk size: ~3,154 chars/chunk

### Entity Extraction (GLiNER - GPU)
- Duration: 44.325s
- Entities extracted: 15,307
- Throughput: 30.95 chunks/sec
- Throughput: 97,638 chars/sec
- Entities per chunk: 11.16
- Avg batch latency: 257.70ms (P95: 310.20ms)

### Embedding Generation (TEI - GPU)
- Duration: 40.091s
- Vectors generated: 1,372
- Throughput: 34.22 chunks/sec
- Throughput: 107,950 chars/sec
- Avg batch latency: 233.04ms (P95: 413.93ms)

## Batch Size: 16
Total Duration: 86.30s

### Parse Stage (CPU)
- Duration: 0.0104s
- Throughput: 95.78 docs/sec
- Throughput: 414,964,715 chars/sec
- Items processed: 1

### Chunking Stage (CPU)
- Duration: 0.1103s
- Throughput: 12,441.19 chunks/sec
- Throughput: 39,244,605 chars/sec
- Total chunks: 1372
- Avg chunk size: ~3,154 chars/chunk

### Entity Extraction (GLiNER - GPU)
- Duration: 43.065s
- Entities extracted: 15,307
- Throughput: 31.86 chunks/sec
- Throughput: 100,496 chars/sec
- Entities per chunk: 11.16
- Avg batch latency: 500.74ms (P95: 577.23ms)

### Embedding Generation (TEI - GPU)
- Duration: 43.016s
- Vectors generated: 1,372
- Throughput: 31.90 chunks/sec
- Throughput: 100,611 chars/sec
- Avg batch latency: 500.08ms (P95: 779.83ms)

## Batch Size: 32
Total Duration: 89.88s

### Parse Stage (CPU)
- Duration: 0.0106s
- Throughput: 94.21 docs/sec
- Throughput: 408,168,322 chars/sec
- Items processed: 1

### Chunking Stage (CPU)
- Duration: 0.1283s
- Throughput: 10,693.03 chunks/sec
- Throughput: 33,730,193 chars/sec
- Total chunks: 1372
- Avg chunk size: ~3,154 chars/chunk

### Entity Extraction (GLiNER - GPU)
- Duration: 44.338s
- Entities extracted: 15,307
- Throughput: 30.94 chunks/sec
- Throughput: 97,610 chars/sec
- Entities per chunk: 11.16
- Avg batch latency: 1031.10ms (P95: 1176.29ms)

### Embedding Generation (TEI - GPU)
- Duration: 45.350s
- Vectors generated: 1,372
- Throughput: 30.25 chunks/sec
- Throughput: 95,433 chars/sec
- Avg batch latency: 1054.49ms (P95: 1471.51ms)

## GPU Limit Observations
- Batch size 64: **GLiNER OOM (CUDA out of memory)**, TEI 429 Too Many Requests
- Batch size 32: Works, but near GPU memory limit
- Batch size 16: Optimal throughput vs GPU utilization
- Batch size 8: Safe, but underutilizes GPU

## E2E Validation Results
- Docker compose: ✓ All services healthy
- PostgreSQL: ✓ Connected
- Qdrant: ✓ Operations working (create, write, search)
- Neo4j: ✓ Connected
- NATS JetStream: ✓ Working
- Parser: ✓ Multi-format support (txt, md, pdf)
- Chunker: ✓ Semantic chunking
- Entity Extractor: ✓ GLiNER working (CUDA)
- Embedder: ✓ TEI + Qdrant write working
- Overall: **16/16 passed, 0 failed**

## Key Findings
1. GPU is the bottleneck for entity extraction and embedding (~30-32 chunks/sec)
2. CPU stages (parse, chunk) are extremely fast (~10K+ chunks/sec)
3. For a 4.3MB document: total pipeline takes ~84-90 seconds
4. End-to-end throughput: ~0.011 docs/sec for 4.3MB docs, ~16.3 chunks/sec
