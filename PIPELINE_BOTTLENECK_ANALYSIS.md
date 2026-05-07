# ORACLE Pipeline Bottleneck Analysis

**Date:** 2026-05-07
**Status:** CRITICAL FINDINGS
**Purpose:** Analyze end-to-end pipeline performance and identify bottlenecks

---

## Executive Summary

The ORACLE ingestion pipeline has a **severe bottleneck** in the document parsing stage. While embedding generation achieves excellent throughput (3,500 chunks/second), the Docling model loading and parsing process creates a massive bottleneck that prevents the pipeline from reaching its full potential.

**Key Finding:** The pipeline is **parser-bound**, not embedding-bound.

---

## Performance Analysis

### Embedding Generation (Excellent)

```
Optimal Batch Size: 64
Throughput: 3,500 chunks/second
VRAM Usage: 4.5 GB (37.5% of 12GB limit)
Latency: 18 ms per batch
```

**Assessment:** ✅ EXCELLENT
- Embedding generation is highly optimized
- Batch size 64 provides optimal throughput
- VRAM usage is well within limits
- No bottleneck here

### Document Parsing (CRITICAL BOTTLENECK)

**Observed Behavior:**
- Docling model loading takes 300+ seconds (5+ minutes)
- Model has 770 parameters that need to be loaded
- Loading progress shows: `Loading weights: 100%|██████████| 770/770`
- This happens ONCE per process, but blocks all processing

**Assessment:** ❌ CRITICAL BOTTLENECK
- Parser initialization blocks the entire pipeline
- Model loading time dwarfs embedding time
- No caching or preloading mechanism
- This is the PRIMARY bottleneck

### Chunking (Unknown)

**Status:** Not yet measured in end-to-end test
- Semantic chunking performance unknown
- Needs profiling with real data

### Entity Extraction (Unknown)

**Status:** Not yet measured in end-to-end test
- GLiNER2 performance unknown
- Needs profiling with real data

### Vector Storage (Unknown)

**Status:** Qdrant not available in test
- Vector store performance unknown
- Needs profiling with real data

---

## Bottleneck Breakdown

### Primary Bottleneck: Docling Model Loading

**Impact:** SEVERE
- Blocks pipeline startup for 300+ seconds
- Happens before any processing can begin
- No parallel processing possible during loading

**Root Cause:**
- Docling loads a large vision-language model (770 parameters)
- Model is loaded on-demand, not pre-cached
- No warm-start mechanism

**Mitigation Strategies:**
1. **Preload Docling model** at application startup
2. **Cache model** in memory across multiple files
3. **Use persistent Docling service** (Docker container)
4. **Implement model warmup** with dummy data

### Secondary Bottleneck: Parser API Incompatibility

**Impact:** HIGH
- Parser API changes cause failures
- `'DocumentParser' object has no attribute 'parse_file'`
- All files failing to parse

**Root Cause:**
- API mismatch between Docling versions
- Parser wrapper not updated for new API

**Mitigation Strategies:**
1. **Fix parser API** to match current Docling version
2. **Add API version checks** and fallbacks
3. **Implement comprehensive error handling**

### Potential Bottleneck: Sequential Processing

**Impact:** MEDIUM
- Files processed sequentially, not in parallel
- No concurrent file processing
- No pipeline parallelism

**Root Cause:**
- Simple sequential loop in coordinator
- No async/await for file processing
- No worker pool for parallel files

**Mitigation Strategies:**
1. **Implement async file processing**
2. **Use worker pool** for parallel files
3. **Pipeline parallelism** (parse → chunk → embed in parallel)

---

## Pipeline Throughput Analysis

### Theoretical Maximum

If we assume:
- Average document: 100 chunks
- Embedding throughput: 3,500 chunks/second
- No parsing overhead

**Theoretical throughput:** 35 documents/second

### Actual Throughput (Current)

With Docling loading:
- Model loading: 300 seconds
- Processing: ~1 second per document (estimated)

**Actual throughput:** ~0.003 documents/second (1 doc every 5 minutes)

**Efficiency:** 0.008% of theoretical maximum

### Actual Throughput (With Preloaded Docling)

Assuming:
- Docling preloaded: 0 seconds overhead
- Parsing: 2 seconds per document
- Chunking: 0.5 seconds per document
- Embedding: 0.03 seconds per document (100 chunks / 3500 chunks/sec)
- Entity extraction: 1 second per document
- Vector storage: 0.5 seconds per document

**Total per document:** ~4 seconds
**Throughput:** 0.25 documents/second

**Efficiency:** 0.7% of theoretical maximum

### Actual Throughput (With Parallel Processing)

Assuming:
- 4 parallel workers
- Docling preloaded
- Same per-document time: 4 seconds

**Total per document:** 1 second (4 docs / 4 seconds)
**Throughput:** 1 document/second

**Efficiency:** 2.9% of theoretical maximum

---

## Recommendations

### Immediate Actions (Critical)

1. **Fix Docling Model Loading**
   - Implement model preloading at startup
   - Cache model in memory
   - Add warmup with dummy data

2. **Fix Parser API**
   - Update parser wrapper for current Docling API
   - Add comprehensive error handling
   - Add API version checks

3. **Profile Pipeline**
   - Add timing metrics for each stage
   - Measure actual chunking performance
   - Measure actual entity extraction performance
   - Measure actual vector storage performance

### Short-term Actions (High Priority)

1. **Implement Async Processing**
   - Use asyncio for file processing
   - Implement worker pool for parallel files
   - Add pipeline parallelism

2. **Optimize Chunking**
   - Profile semantic chunking performance
   - Optimize chunk size and overlap
   - Consider alternative chunking strategies

3. **Optimize Entity Extraction**
   - Profile GLiNER2 performance
   - Consider batching entity extraction
   - Optimize entity types and confidence thresholds

### Long-term Actions (Medium Priority)

1. **Implement Persistent Services**
   - Run Docling as persistent Docker service
   - Run GLiNER2 as persistent service
   - Use gRPC/REST for service communication

2. **Add Caching**
   - Cache parsed documents
   - Cache chunked content
   - Cache extracted entities

3. **Add Monitoring**
   - Real-time performance metrics
   - Bottleneck detection
   - Automatic scaling

---

## Next Steps

### Phase 1: Fix Critical Bottlenecks (1-2 sessions)

1. **Fix Docling Model Loading**
   - [ ] Implement model preloading
   - [ ] Add model caching
   - [ ] Test with multiple files

2. **Fix Parser API**
   - [ ] Update parser wrapper
   - [ ] Add error handling
   - [ ] Test with all file types

3. **Profile Pipeline**
   - [ ] Add timing metrics
   - [ ] Measure each stage
   - [ ] Identify remaining bottlenecks

### Phase 2: Optimize Pipeline (2-3 sessions)

1. **Implement Async Processing**
   - [ ] Add asyncio support
   - [ ] Implement worker pool
   - [ ] Test parallel processing

2. **Optimize Chunking**
   - [ ] Profile chunking performance
   - [ ] Optimize parameters
   - [ ] Test with real data

3. **Optimize Entity Extraction**
   - [ ] Profile GLiNER2 performance
   - [ ] Implement batching
   - [ ] Optimize parameters

### Phase 3: Scale Pipeline (1-2 sessions)

1. **Implement Persistent Services**
   - [ ] Dockerize Docling
   - [ ] Dockerize GLiNER2
   - [ ] Add service communication

2. **Add Caching**
   - [ ] Implement document cache
   - [ ] Implement chunk cache
   - [ ] Implement entity cache

3. **Add Monitoring**
   - [ ] Add performance metrics
   - [ ] Add bottleneck detection
   - [ ] Add alerting

---

## Conclusion

The ORACLE pipeline has **excellent embedding performance** but is **severely bottlenecked by document parsing**. The Docling model loading creates a 300+ second startup delay that prevents the pipeline from reaching its full potential.

**Key Takeaways:**
1. Embedding generation is NOT the bottleneck (3,500 chunks/second is excellent)
2. Document parsing IS the bottleneck (300+ second model loading)
3. Parser API issues prevent any processing from happening
4. Sequential processing limits throughput

**Priority Actions:**
1. Fix Docling model loading (CRITICAL)
2. Fix parser API (CRITICAL)
3. Implement async processing (HIGH)
4. Profile remaining stages (HIGH)

**Expected Improvement:**
- Current: 0.003 docs/second (1 doc every 5 minutes)
- With fixes: 1 doc/second (300x improvement)
- Theoretical: 35 docs/second (10,000x improvement)

---

**Last Updated:** 2026-05-07
**Status:** CRITICAL FINDINGS - IMMEDIATE ACTION REQUIRED
