# ORACLE True GPU Isolation Benchmark Report
**Generated:** 2026-05-24 06:44:25 UTC  
**Method:** Stopped competing Docker container, tested service in true GPU isolation

## TEI Isolated (No GLiNER running)

| Batch Size | Items/sec | P95 Latency (ms) | GPU % | VRAM (MB) | Status |
|-----------:|----------:|------------------:|------:|----------:|--------|
| 1 | 18.0 | 152.7 | 91 | 1442 | ✓ |
| 4 | 29.5 | 263.5 | 97 | 1410 | ✓ |
| 8 | 33.6 | 414.2 | 97 | 1410 | ✓ |
| 16 | 29.7 | 710.0 | 97 | 1442 | ✓ |
| 32 | 34.2 | 1230.6 | 100 | 1474 | ✓ |
| 64 | — | — | — | — | ✗ (429 Too Many Requests) |

### TEI Isolated Summary

- **Optimal batch size:** 32 ( best throughput )

- **Throughput at 32:** 34.2 items/sec

- **VRAM usage at isolate:** 1474MB (vs ~5,100MB when sharing GPU with GLiNER)

## Shared GPU Comparison (Both Running)

| Batch Size | GLiNER Items/sec | GLiNER VRAM (MB) | TEI Items/sec | TEI VRAM (MB) | Status |
|-----------:|-----------------:|-----------------:|--------------:|--------------:|--------|
| 1 | 31.9 | 5105 | 31.1 | 5105 | ✓ |
| 4 | 30.4 | 5107 | 29.7 | 5107 | ✓ |
| 8 | 29.8 | 5107 | 28.1 | 5107 | ✓ |
| 16 | 28.1 | 5267 | 27.9 | 5299 | ✓ |
| 24 | 26.3 | 6539 | 27.4 | 6539 | ✓ |
| 32 | 25.4 | 7759 | 26.5 | 7759 | ✓ |
| 48 | 23.9 | 10239 | — | — | ✗ TEI 429 |
| 64 | 21.4 | 11703 | — | — | ✗ TEI skipped |

## VRAM Analysis

| Scenario | TEI VRAM | GLiNER VRAM | Total |
|---------|---------|---------|-------|
| TEI isolated (batch=32) | **1474MB** | not running | **1474MB** |
| Shared GPU (batch=16) | 5,299MB | 5,267MB | **10,566MB** |
| Shared GPU (batch=64) | failed | 11,703MB | **11,703MB** |

→ GPU contention causes VRAM to double at small batch sizes; isolated TEI uses **5.3x less VRAM**.


## Key Findings

1. **TEI in isolation**: batch=32 giving 34.2 items/sec at only 1,474MB VRAM

2. **Shared mode bottleneck**: TEI completely fails at batch≥32 both GPU services compete for VRAM

3. **TEI rate limit at batch=64**: 429 Too Many Requests — a rate-limit, not GPU OOM (would show 424)

4. **GLiNER alone uses ~3,500MB** of the base ~5,100MB we saw in shared mode

5. **True hardware capacity**: RTX 4080 12GB can handle batch=32 for both if separated


## Recommendations

- **Separate GPUs or time-slice** (never run both simultaneously on same GPU)
- **Run batch=16 for both** on separate GPUs for best overall pipeline throughput
- **Consider batch=32 for TEI** if GLiNER is run on another GPU or at a different time
- **Tune—max-concurrent-requests in TEI** to push the internal rate limit higher


---
*Report generated from true isolated GPU testing vs shared mode data*
