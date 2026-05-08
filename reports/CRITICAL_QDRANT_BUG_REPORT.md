# CRITICAL BUG REPORT: Qdrant Data Loss

**Date:** 2026-05-08
**Severity:** 🔴 CRITICAL
**Status:** 🔴 NOT FIXED

## Issue Summary

The ORACLE ingestion pipeline is experiencing **76% data loss** during Qdrant storage. Despite successful Qdrant writes (status: "acknowledged"), only 702 out of 2948 points are being stored in Qdrant.

## Test Results

**Test:** test_complete_e2e.py
**Date:** 2026-05-08
**Status:** ❌ FAILED

**Results:**
- Files processed: 21/26
- Total chunks: 2948
- Total entities: 6737 (GLiNER2)
- **Total embeddings created: 2948** ✅
- **Chunks embedded: 2948** ✅
- **Vectors in Qdrant: 702** ❌
- **Data loss: 76%** ❌

**Throughput:**
- Entity extraction: Working (GLiNER on GPU)
- Embedding generation: Working (TEI)
- Qdrant storage: **FAILING** (76% data loss)

## Root Cause Analysis

### Issue 1: Qdrant Write Acknowledged But Not Stored 🔴 CRITICAL

**Problem:** Qdrant writes are succeeding (status: "acknowledged") but points are not being stored in Qdrant.

**Evidence:**
- Logs show "qdrant_write_success" for all writes
- HTTP response shows status: "ok", result: {"operation_id": 2950, "status": "acknowledged"}
- But only 702 points are stored out of 2948
- Manual test confirms: write acknowledged, but point not found in scroll

**Test:**
```python
# Write point
response = httpx.put(
    'http://localhost:16333/collections/oracle_embeddings/points',
    json={'points': [{'id': str(point_uuid), 'vector': [0.1, 0.2, 0.3], 'payload': {'chunk_id': chunk_id}}]},
)
# Response: {'result': {'operation_id': 2950, 'status': 'acknowledged'}, 'status': 'ok'}

# Check if point was stored
response = httpx.post(
    'http://localhost:16333/collections/oracle_embeddings/points/scroll',
    json={'filter': {'must': [{'key': 'chunk_id', 'match': {'value': chunk_id}}]}},
)
# Response: {'result': {'points': []}}  # Point NOT found!
```

**Impact:**
- 76% of embeddings are lost
- Data integrity severely compromised
- System not production-ready

### Issue 2: Logging Bug 🟡 MEDIUM

**Problem:** Log message shows incorrect total_embeddings count.

**Evidence:**
```
batch_embedding_completed total_chunks=2948 total_embeddings=93
```

**Root Cause:**
```python
logger.info(
    "batch_embedding_completed",
    total_chunks=len(results),
    total_embeddings=self._total_batches,  # BUG: Should be actual embeddings count
    embedding_time_seconds=time.time() - self._start_time,
)
```

**Impact:**
- Misleading log messages
- Difficult to debug issues
- Does not affect actual functionality

## Affected Code

**File:** `oracle/ingestion/embedding.py`

**Issue 1: Qdrant Write Logic**
- Location: `_write_to_qdrant` method
- Lines: 348-445
- Problem: Points not being stored despite successful writes

**Issue 2: Logging Bug**
- Location: `embed_batch` method
- Lines: ~820-825
- Problem: Incorrect total_embeddings in log message

## Next Steps

1. **CRITICAL:** Fix Qdrant write logic to ensure points are actually stored
2. **HIGH:** Add verification after each Qdrant write
3. **MEDIUM:** Fix logging bug to show correct total_embeddings
4. **HIGH:** Add data integrity checks to detect data loss
5. **HIGH:** Add retry logic for failed Qdrant writes

## Recommendations

1. **Do NOT deploy to production** until this bug is fixed
2. **Add comprehensive testing** for Qdrant storage
3. **Add monitoring** to detect data loss in production
4. **Investigate Qdrant configuration** to understand why writes are acknowledged but not stored
5. **Consider using Qdrant client library** instead of raw HTTP calls

## Conclusion

The ORACLE ingestion pipeline has a **critical data integrity bug** that causes 76% data loss during Qdrant storage. This bug must be fixed before the system can be considered production-ready.

**Status:** 🔴 CRITICAL BUG - NOT FIXED
**Priority:** 🔴 CRITICAL - FIX IMMEDIATELY
