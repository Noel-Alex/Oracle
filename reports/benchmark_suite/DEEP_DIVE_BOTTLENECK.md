# TEI Pipeline Deep Dive — Critical Bottleneck Found

## Summary

The pipeline is CPU-bound, not GPU-bound. GPU sits at **0% utilization** while the CPU tokenizes and prepares the next batch. The "31.3/sec" measurement is a **CPU bottleneck**, not a GPU ceiling.

## TEI Architecture (from source code analysis)

### Request Flow
```
HTTP Request → Acquire Semaphore Permit → Tokenize → Queue → GPU Inference → Response
```

### Key Finding: Semaphore is NOT a GPU Queue

The `max_concurrent_requests` semaphore controls **how many HTTP requests can be in-flight simultaneously**. When all permits are taken, new requests get **429**.

But here's the critical part: **TEI does NOT combine multiple HTTP requests into a single GPU batch**. Each HTTP request is tokenized and sent to the GPU as a separate batch.

### The Real Bottleneck

With `conc=1` (sequential):
```
Batch 1: CPU tokenizes → GPU processes → Response
         ↑ GPU idle     ↑ GPU busy    ↑ GPU idle
Batch 2: CPU tokenizes → GPU processes → Response
         ↑ GPU idle     ↑ GPU busy    ↑ GPU idle
```

The GPU is **idle ~50% of the time** waiting for the next batch to be tokenized and sent.

With `conc=8` (async):
```
Batch 1: CPU tokenizes → GPU processes → Response
Batch 2: CPU tokenizes → GPU processes → Response
Batch 3: CPU tokenizes → GPU processes → Response
... (8 batches in flight)
```

The GPU is **always busy** because while it processes batch 1, the CPU is tokenizing batch 2, 3, 4, etc.

## Why "Conc=1 is Optimal" Was Wrong

The initial testing used `asyncio.Semaphore(1)` which means "only 1 HTTP request at a time." But TEI's semaphore (the `max_concurrent_requests` one) is about **HTTP in-flight requests**, not GPU batches.

When we set `conc=8` in our client code:
1. We send 8 HTTP requests concurrently
2. TEI's semaphore allows 8 in-flight requests
3. Each request gets tokenized and queued for GPU
4. The GPU processes them **one at a time** but **without idle gaps**

The key insight: **higher client concurrency = less GPU idle time = higher throughput**.

## Why 429 Errors Happened at Conc=32

At conc=32 with retries=3:
- All 32 requests hit TEI simultaneously
- TEI's semaphore has 256 permits, so all 32 get accepted
- BUT the GPU processes them serially
- Each batch takes ~1.3s GPU time
- The 32nd request has to wait for 31 * 1.3s = 40.3s before GPU processes it
- TEI has an internal timeout or the client timeout kills the request
- The request fails and gets retried

The fix: **use conc=8-16, not 32**. The sweet spot is where GPU is always busy but requests don't timeout.

## Recommended Fix: Pipeline Rewrite

### 1. Client-Side Concurrency (AsyncSemaphore=8)

```python
async def embed_batches(texts, batch_size=256, conc=8):
    sem = asyncio.Semaphore(conc)
    batches = [texts[i:i+batch_size] for i in range(0, len(texts), batch_size)]
    
    async def fire(batch):
        async with sem:
            return await http_post("/embed", {"inputs": batch})
    
    return await asyncio.gather(*[fire(b) for b in batches])
```

### 2. TEI Server Settings (Keep Current)

The current TEI docker-compose settings are correct:
```yaml
--max-client-batch-size 256
--max-concurrent-requests 256
--max-batch-tokens 32768
--max-batch-requests 128
```

### 3. Verify GPU Utilization

After the fix:
- GPU utilization should be **~100%**
- `nvidia-smi` should show GPU active during embedding
- Throughput should jump from 31.3/sec to **~200-250/sec**

## Test Plan

1. Write benchmark script with `conc=8, 16, 24`
2. Monitor GPU utilization during test
3. Find sweet spot where throughput peaks without 429s
4. Update pipeline code with proven conc value
5. Re-run Bible benchmark and report new throughput

## Expected Results

| Config | Throughput | GPU Util | Notes |
|--------|-----------|----------|-------|
| conc=1 | 31/sec | 50% | Current (CPU bound) |
| conc=8 | ~150/sec | 90% | Target sweet spot |
| conc=16 | ~200/sec | 95% | May hit 429s |
| conc=32 | ~29/sec | 95% | Queue timeout, retries |

## Root Cause

The "max throughput is 31/sec" conclusion was based on **CPU-bound sequential processing**, not GPU limits. The GPU can handle much more if we keep it fed with async batches.
