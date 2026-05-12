# ORACLE Phase 1 Audit Scratchpad

**Date:** 2026-05-07
**Purpose:** Single source of truth for everything learned during ingestion pipeline development

---

## What We've Built (Completed)

### 1. Core Infrastructure ✅
- Docker services: TEI (port 7997), GLiNER (port 8001), Qdrant (port 16333)
- All services running and healthy
- GPU access working for GLiNER
- Neo4j, Prometheus, Grafana, Alertmanager running

### 2. Ingestion Pipeline Components ✅
- **File Discovery:** `file_discovery_v2.py` - 12,354 files/second
- **Document Parsing:** `parser_v2.py` - 0.0001 seconds/file, Docling preloaded
- **Semantic Chunking:** `chunking.py` - 2,823 documents/second, 512 tokens/64 overlap
- **Embedding Generation:** `embedding.py` - Has batch processing, but coordinator doesn't use it
- **Entity Extraction:** `entity_extraction_optimized.py` - Has batch processing, but coordinator doesn't use it
- **Vector Storage:** `vector_store.py` - Qdrant integration
- **Coordinator:** `coordinator.py` - Orchestrates pipeline, but does sequential processing

### 3. Performance Achievements ✅
- Docling model loading: 2.5-3.4 seconds (down from 300+ seconds)
- Parsing: 12,354 files/second
- Chunking: 2,823 documents/second
- GLiNER on GPU: ~120 chunks/sec (sequential, not batched)
- TEI on GPU: Running but wrong model

---

## Critical Issues Discovered (Need Fixing)

### Issue 1: TEI Wrong Model 🔴 CRITICAL
**Current:** BAAI/bge-small-en-v1.5 (384-dim, float16)
**Required:** jinaai/jina-embeddings-v5-text-small-retrieval (256-dim, 8-bit quantized)

**Impact:**
- Wrong embedding dimension (384 vs 256)
- Not using 8-bit quantization (user requirement)
- Wrong model for retrieval task

**Root Cause:**
- TEI container started with wrong model flag
- docker-compose.yml has correct model but container not restarted

**Fix:**
```bash
# Stop and restart TEI with correct model
docker stop tei-emb-test
docker rm tei-emb-test
docker run -d --gpus all --name tei-emb-test \
  -p 7997:80 \
  ghcr.io/huggingface/text-embeddings-inference:cuda-1.9 \
  --model-id jinaai/jina-embeddings-v5-text-small-retrieval \
  --dtype int8 \
  --max-client-batch-size 128 \
  --max-concurrent-requests 32
```

---

### Issue 2: GLiNER Sequential Processing 🔴 CRITICAL
**Current:** ~120 chunks/second (sequential)
**Target:** 650+ chunks/second (batched)

**Impact:**
- 5.4x slower than target
- Not utilizing GPU batch processing
- Entity extraction bottleneck

**Root Cause:**
- `gliner_service.py` line 112: `for idx, text in enumerate(req.texts):`
- Does sequential `model.predict_entities()` instead of batched `model.inference()`

**Fix:**
Replace sequential loop with batched inference:
```python
# Current (WRONG):
for idx, text in enumerate(req.texts):
    entities_data = model.predict_entities(text, req.labels, ...)

# Fixed (CORRECT):
entities_batch = model.inference(
    texts=req.texts,
    labels=req.labels,
    flat_ner=True,
    threshold=req.threshold,
    batch_size=len(req.texts),
)
```

---

### Issue 3: Coordinator Sequential Processing 🔴 CRITICAL
**Current:** Sequential processing (for chunk in self._chunks)
**Target:** Batched processing

**Impact:**
- Embedding: Not using batch processing in embedding.py
- Entity extraction: Not using batch processing in entity_extraction_optimized.py
- 10-100x slower than potential

**Root Cause:**
- `coordinator.py` lines 520-537: Sequential embedding
- `coordinator.py` lines 556-566: Sequential entity extraction
- Doesn't use batch methods from workers

**Fix:**
Replace sequential loops with batched calls:
```python
# Current (WRONG):
for chunk in self._chunks:
    result = await self._embedding_worker.embed(chunk.text, chunk.metadata.chunk_id, ...)

# Fixed (CORRECT):
texts = [chunk.text for chunk in self._chunks]
chunk_ids = [chunk.metadata.chunk_id for chunk in self._chunks]
results = await self._embedding_worker.embed_batch(texts, chunk_ids, ...)
```

---

### Issue 4: Config Mismatches 🟡 HIGH
**Issues:**
- `defaults.yaml` has wrong embedding model (BAAI/bge-small-en-v1.5)
- `defaults.yaml` has wrong embedding dimension (384 vs 256)
- `defaults.yaml` has wrong GLiNER port (8001 vs 8000)
- `embedding.py` has wrong default model (jina-embeddings-v5-text-small-retrieval vs jinaai/jina-embeddings-v5-text-small-retrieval)

**Fix:**
Update all config files to match requirements:
- Model: jinaai/jina-embeddings-v5-text-small-retrieval
- Dimension: 256
- Quantization: int8
- GLiNER port: 8001

---

## Performance Targets vs Current

| Stage | Current | Target | Gap | Status |
|-------|---------|--------|-----|--------|
| Parsing | 12,354 files/sec | 10,000 files/sec | ✅ Exceeded | OK |
| Chunking | 2,823 docs/sec | 1,000 docs/sec | ✅ Exceeded | OK |
| Entity Extraction | 120 chunks/sec | 650 chunks/sec | 5.4x slower | 🔴 Fix GLiNER batch |
| Embeddings | Unknown (wrong model) | 3,500 chunks/sec | Unknown | 🔴 Fix TEI model |
| Overall | ~1 doc/sec | 10+ docs/sec | 10x slower | 🔴 Fix batching |

---

## Key Learnings

### 1. Batch Processing is Critical
- GLiNER has `model.inference()` for batch processing
- Embedding worker has `embed_batch()` method
- Entity extraction worker has batch processing
- **But coordinator.py doesn't use any of them**

### 2. Docker Services Need Correct Configuration
- TEI model must be specified at container start
- Can't change model without restarting container
- Need to verify model after starting

### 3. GPU is Working, But Not Utilized
- GLiNER on GPU but doing sequential processing
- TEI on GPU but wrong model
- GPU access is fine, code is the bottleneck

### 4. Config Drift is Dangerous
- Multiple config files (defaults.yaml, dev.yaml, staging.yaml, production.yaml)
- Code has hardcoded defaults
- Need single source of truth

---

## Next Steps (Priority Order)

### Step 1: Fix TEI Model (5 minutes)
1. Stop current TEI container
2. Start new TEI container with correct model
3. Verify model and dimension
4. Test embedding generation

### Step 2: Fix GLiNER Batch Processing (10 minutes)
1. Update `gliner_service.py` to use `model.inference()`
2. Rebuild GLiNER Docker image
3. Restart GLiNER service
4. Test throughput (target: 650+ chunks/sec)

### Step 3: Fix Coordinator Batch Processing (20 minutes)
1. Add `embed_batch()` method to `embedding.py` if missing
2. Add batch entity extraction method to `entity_extraction_optimized.py` if missing
3. Update `coordinator.py` to use batch processing
4. Test end-to-end pipeline

### Step 4: Update Config Files (5 minutes)
1. Update `defaults.yaml` with correct model and dimension
2. Update other config files
3. Verify consistency

### Step 5: Comprehensive Testing (15 minutes)
1. Run full pipeline on test corpus
2. Measure throughput for each stage
3. Validate all targets met
4. Document results

### Step 6: Commit (5 minutes)
1. Review all changes
2. Update urgent_tasks.md
3. Commit with clear message
4. Push to feature branch

---

## Code Changes Needed

### File: docker-compose.yml
```yaml
tei-emb:
  command:
    - --model-id
    - jinaai/jina-embeddings-v5-text-small-retrieval  # Changed from jinaai/jina-embeddings-v5-text-small
    - --dtype
    - int8  # Changed from float16
```

### File: docker/gliner/gliner_service.py
```python
# Line 112-131: Replace sequential with batched
@app.post("/extract", response_model=EntityExtractionResponse)
async def extract_entities(req: EntityExtractionRequest):
    if model is None:
        raise HTTPException(status_code=503, detail="Model not loaded")

    t0 = time.time()

    # Use batched inference instead of sequential
    entities_batch = model.inference(
        texts=req.texts,
        labels=req.labels,
        flat_ner=req.flat_ner,
        threshold=req.threshold,
        batch_size=len(req.texts),
    )

    results: List[ExtractionResult] = []
    for idx, entities_data in enumerate(entities_batch):
        entities = []
        for e in entities_data:
            entities.append(
                Entity(
                    text=e["text"],
                    label=e["label"],
                    score=e["score"],
                    start=e["start"],
                    end=e["end"],
                )
            )
        results.append(ExtractionResult(text_index=idx, entities=entities))

    total_ms = (time.time() - t0) * 1000
    return EntityExtractionResponse(
        results=results,
        model=os.environ.get("GLINER_MODEL", "urchade/gliner_multi-v2.1"),
        device="cuda" if torch.cuda.is_available() else "cpu",
        total_time_ms=total_ms,
    )
```

### File: oracle/config/defaults.yaml
```yaml
embedding:
  host: localhost
  port: 7997
  model: jinaai/jina-embeddings-v5-text-small-retrieval  # Changed
  dimension: 256  # Changed from 384
  batch_size: 128
  timeout: 120
```

### File: oracle/ingestion/coordinator.py
```python
# Lines 512-546: Replace sequential with batched
async def _run_embedding(self) -> None:
    logger.info("embedding_stage_started")
    self._stage = IngestionStage.EMBEDDING

    start_time = time.time()

    # Batch process embeddings
    texts = [chunk.text for chunk in self._chunks]
    chunk_ids = [chunk.metadata.chunk_id for chunk in self._chunks]
    metadatas = [
        {
            "document_id": chunk.metadata.source_document,
            "chunk_index": chunk.metadata.chunk_index,
        }
        for chunk in self._chunks
    ]

    results = await self._embedding_worker.embed_batch(texts, chunk_ids, metadatas)
    self._embeddings.extend(results)
    self._stats.chunks_embedded += len(results)

    elapsed = time.time() - start_time
    self._stats.embedding_time_seconds = elapsed

    logger.info(
        "embedding_stage_completed",
        chunks_embedded=self._stats.chunks_embedded,
        elapsed_time_seconds=elapsed,
    )

# Lines 548-575: Replace sequential with batched
async def _run_entity_extraction(self) -> None:
    logger.info("entity_extraction_stage_started")
    self._stage = IngestionStage.ENTITY_EXTRACTION

    start_time = time.time()

    # Batch process entity extraction
    texts = [chunk.text for chunk in self._chunks]
    chunk_ids = [chunk.metadata.chunk_id for chunk in self._chunks]

    results = await self._entity_worker.extract_batch(texts, chunk_ids)
    for result in results:
        self._entities.extend(result.entities)
        self._stats.entities_extracted += len(result.entities)

    elapsed = time.time() - start_time
    self._stats.entity_extraction_time_seconds = elapsed

    logger.info(
        "entity_extraction_stage_completed",
        entities_extracted=self._stats.entities_extracted,
        elapsed_time_seconds=elapsed,
    )
```

---

## Testing Checklist

- [ ] TEI running with jinaai/jina-embeddings-v5-text-small-retrieval
- [ ] TEI generating 256-dim embeddings
- [ ] TEI using int8 quantization
- [ ] GLiNER using batched inference
- [ ] GLiNER throughput ≥ 650 chunks/sec
- [ ] Coordinator using batched embedding
- [ ] Coordinator using batched entity extraction
- [ ] End-to-end pipeline working
- [ ] Overall throughput ≥ 10 docs/sec
- [ ] All config files consistent
- [ ] Code committed
- [ ] urgent_tasks.md updated

---

## Notes

- User wants 256-dim, 8-bit quantized embeddings
- User wants GLiNER on GPU (already done, just needs batch processing)
- User wants maximum throughput and quality
- User wants well-maintained, well-written code
- User wants commits with no junk files
- User wants one urgent_tasks.md file for planning
- User wants reports subfolder for phase reports

---

**Last Updated:** 2026-05-07
**Status:** Ready to fix issues
