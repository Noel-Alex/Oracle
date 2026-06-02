# Inline Relation Extraction (Extract Phase)

> How ORACLE performs typed relation extraction inline during ingestion — no post-hoc enrichment step.

---

## Overview

Relation extraction now runs **inline during the extract phase** of the ingestion pipeline. **GLiNER-Relex** scores relationships between extracted entities within the same handler that runs pattern-based inference. Results from both sources are merged and flow directly to GraphWorker for writing.

**Key design decisions:**
- **Inline, not post-hoc** — Relex runs inside `ExtractResultHandler`, alongside pattern inference. No separate enrichment step blocks or follows ingestion.
- **Relex runs as a GPU service** (`docker compose --profile gpu up relex`) on port 8004, called synchronously during extraction.
- **No NATS for enrichment** — the `STREAM_ENRICHMENT` stream and `graph_enrichment` capability are deprecated. Merged relationships travel through the same `inferred_relationships` payload field as pattern edges.
- **Single forward pass** — unlike autoregressive models (vLLM/MiniCPM), Relex classifies all relations in parallel, achieving ~8,000x throughput over vLLM.
- **Dual-source merge** — pattern inference and Relex scoring produce independent relationship sets, then `_merge_relationships()` deduplicates before graph write.

### vLLM vs Relex

| Metric | vLLM MiniCPM5-1B (deprecated) | GLiNER-Relex (current) |
|--------|------------------------------|------------------------|
| Architecture | Autoregressive (token-by-token) | Bidirectional encoder |
| Throughput | ~0.04 relations/sec | **317 relations/sec** |
| Latency | 5-30s per batch | **~200ms single, ~1s batch** |
| VRAM | ~3.6GB at 0.30 utilization | **~3GB at fp16** |
| Accuracy | ~70% on known pairs | **68% on known pairs** |
| Output | Unstructured text → JSON parse | **Structured (no parsing needed)** |
| Prompt engineering | Required | **Zero-shot (label names only)** |

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                          INGESTION PIPELINE                                    │
│                                                                               │
│  Raw docs → Parse → Chunk → [Coref] → Embed → Extract → Graph                │
│                                                   │                           │
│                                          ┌────────┴────────┐                  │
│                                          │  ExtractResult   │                  │
│                                          │    Handler       │                  │
│                                          │                  │                  │
│                                          │  ┌─ Pattern      │                  │
│                                          │  │  inference ───┤                  │
│                                          │  │  (rule-based) │                  │
│                                          │  └───────────────┤                  │
│                                          │                  ├── _merge_        │
│                                          │  ┌─ Relex API ───┤   relation-      │
│                                          │  │  entities +    │   ships()       │
│                                          │  │  chunk texts → │                  │
│                                          │  │  scored rels   │                  │
│                                          │  └───────────────┘                  │
│                                          │         │                           │
│                                          │    inferred_relationships          │
│                                          └─────────┬───────────┘              │
│                                                    │                           │
│                                                    ▼                           │
│                                          ┌─────────────────┐                  │
│                                          │  GraphWorker     │                  │
│                                          │                  │                  │
│                                          │  entities +      │                  │
│                                          │  typed relations │                  │
│                                          │  via direct_     │                  │
│                                          │  relationships   │                  │
│                                          │  path in         │                  │
│                                          │  _merge_typed_   │                  │
│                                          │  relations()     │                  │
│                                          └────────┬────────┘                  │
│                                                   │                           │
└───────────────────────────────────────────────────┼───────────────────────────┘
                                                    │
                                                    ▼
                                          ┌─────────────────┐
                                          │   FalkorDB       │
                                          │                  │
                                          │  Typed edges:    │
                                          │  WORKS_FOR,      │
                                          │  FOUNDED,        │
                                          │  LOCATED_IN, ... │
                                          └─────────────────┘
```

### Extract Phase Detail

```
ExtractResultHandler.handle(result):
  1. Extract entities from chunk (GLiNER-bi, already done upstream)
  2. Run pattern inference on entities → candidate relationships
  3. Send entities + chunk texts → Relex API → scored relationships
  4. _merge_relationships(pattern_rels, relex_rels) → deduplicated set
  5. Emit payload with inferred_relationships field → GraphWorker

GraphWorker:
  _merge_typed_relations() → direct_relationships path → FalkorDB typed edges
```

### Full GPU Stack (all --profile gpu)

```
Raw text
  ↓
[coref:8003]  F-COREF pronoun resolution (344 chunks/sec, ~500MB VRAM)
  ↓
[gliner:8001] GLiNER-bi-v2 entity extraction (5,400 ent/sec, ~370MB VRAM)
  ↓
[relex:8004]  GLiNER-Relex relation scoring (317 rel/sec, ~3GB VRAM)  ← called inline during extract
  ↓
FalkorDB graph with typed edges (WORKS_FOR, FOUNDED, LOCATED_IN, etc.)
```

---

## Relationship Types

34 zero-shot Relex relation labels mapped to 13 FalkorDB edge types via `RELATION_LABEL_MAP`:

| Relex Label | FalkorDB Edge | Example |
|-------------|---------------|---------|
| `works for`, `employed by` | `WORKS_FOR` | "Satya Nadella" → "Microsoft" |
| `CEO of`, `CEO` | `CEO_OF` | "Elon Musk" → "Tesla" |
| `founded by`, `founded`, `founder of` | `FOUNDED` | "Jeff Bezos" → "Amazon" |
| `headquartered in`, `located in`, `based in` | `LOCATED_IN` | "Microsoft" → "Redmond" |
| `acquired by`, `acquired` | `ACQUIRED` | "Meta" → "Instagram" |
| `subsidiary of`, `part of`, `member of` | `PART_OF` | "iPhone" → "Apple" |
| `invested in`, `funded by` | `INVESTED_IN` | "Microsoft" → "OpenAI" |
| `competitor of`, `rival of` | `COMPETITOR` | "Coca-Cola" → "Pepsi" |
| `partnered with`, `collaborates with` | `COLLABORATES_WITH` | Joint ventures |
| `manufactures`, `produces` | `PRODUCES` | "TSMC" → "NVIDIA" |
| `develops` | `DEVELOPS` | R&D relationships |
| `owns` | `OWNS` | Parent-subsidiary |
| `regulated by` | `REGULATED_BY` | "Meta" → "EU" |

**Fallback**: `FALLBACK_EDGE_TYPE = "RELATED_TO"` for any Relex label not in `RELATION_LABEL_MAP`.

---

## Merge Strategy

Pattern inference and Relex scoring produce independent relationship sets for the same entity pairs. `_merge_relationships()` resolves conflicts with a confidence-tiered strategy:

| Condition | Winner |
|-----------|--------|
| Pattern confidence >= 0.7 | Pattern wins |
| Pattern confidence < 0.5 | Relex wins |
| Pattern confidence in [0.5, 0.7) | Higher confidence wins |

This ensures high-confidence rule-based patterns (e.g., regex-matches for "CEO of") are trusted, while low-confidence/unclear patterns defer to the Relex encoder's judgment. The middle range is a tie-break by raw score.

Merged relationships are emitted in the `inferred_relationships` payload field and flow to GraphWorker, where `_merge_typed_relations()` writes them to FalkorDB via the `direct_relationships` path.

### Deprecated: Post-Hoc Target Selection

The old post-hoc pipeline used three Cypher queries to find enrichment targets after graph writes completed:

1. **Ambiguous Pattern Relationships** — `RELATES_TO` edges with confidence below threshold
2. **High-Degree Entity Pairs** — entities with many connections, likely to have untyped relationships
3. **Person-Organization Pairs** — cross-type pairs with potential employment/founding/board relationships

These queries are no longer needed — all relationships are scored inline during extraction. They remain available only behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`.

---

## Configuration

### Environment Variables

| Variable | Default | Purpose |
|----------|---------|---------|
| `ORACLE_RELEX_URL` | `http://localhost:8004` | Relex REST API endpoint |
| `ORACLE_CAPABILITIES` | `parsing,embedding,extraction` | No special capability needed — Relex runs inline during `extraction` |
| `ORACLE_ENABLE_DEPRECATED_ENRICHMENT` | `0` | Set to `1` to enable the old post-hoc `graph_enrichment` capability and `STREAM_ENRICHMENT` NATS stream |
| `FALKORDB_HOST` | `localhost` | FalkorDB host |
| `FALKORDB_PORT` | `17379` | FalkorDB port |
| `FALKORDB_GRAPH_NAME` | `oracle` | Graph database name |
| `RELEX_THRESHOLD` | `0.3` | Entity confidence threshold for Relex |
| `RELEX_REL_THRESHOLD` | `0.5` | Relation confidence threshold for Relex |
| `RELEX_BATCH_SIZE` | `8` | Texts per Relex call |
| `GLINER_THRESHOLD` | `0.05` | Bi-encoder entity threshold (cosine scale) |

### Deprecated Variables

| Variable | Status |
|----------|--------|
| `ORACLE_ENRICHMENT_BACKEND` | Removed. Relex is the only backend, called inline. |
| `STREAM_ENRICHMENT` | Deprecated. Gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`. |
| `graph_enrichment` capability | Deprecated. Gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`. |

### Python Config

```python
@dataclass
class RelexConfig:
    relex_url: str               # Relex REST endpoint
    entity_threshold: float = 0.3
    relation_threshold: float = 0.5
    batch_size: int = 8          # Texts per Relex call
    max_context_chars: int = 1024
    concurrent_requests: int = 4
```

---

## Docker Deployment

### All GPU services

```bash
# Start all encoder-based services
docker compose --profile gpu up -d tei-emb gliner coref relex

# No extra capability needed — Relex is called inline during extraction
```

### GPU Memory Budget (12GB VRAM — RTX 4080)

| Service | Model | VRAM |
|---------|-------|------|
| TEI-emb | jina-embeddings-v5-text-small | ~2GB |
| GLiNER-bi | gliner-bi-base-v2.0 (194M) | ~370MB |
| F-COREF | biu-nlp/f-coref (90M) | ~500MB |
| GLiNER-Relex | gliner-relex-large-v1.0 (530M) | ~3GB |
| **Total** | | **~7.8GB** |

All four services co-exist on 12GB with ~4GB headroom. Relex is called synchronously by `ExtractResultHandler` during the extract phase — no separate enrichment worker process is needed.

---

## Testing

### Relex integration tests

```bash
python tests/test_relex_enrichment.py
```

Six test cases:
1. Service health check
2. Model loaded on GPU
3. Single text NER+RE extraction correctness
4. Accuracy on 25 known test pairs (target: >=60%)
5. Throughput benchmark (target: >=50 relations/sec)
6. No-hallucination test (unrelated text -> 0 relations)

**Current results:** 68% accuracy, 317 relations/sec, 0 hallucination on generic text.

Relex is called inline by `ExtractResultHandler` during normal pipeline runs — no separate enrichment test harness is required for end-to-end validation.

### Legacy vLLM tests (deprecated)

```bash
python tests/test_vllm_enrichment.py --smoke
```

Only works if vLLM is running (`docker compose --profile gpu up vllm`) and `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`.

---

## Edge Properties

Typed edges written to FalkorDB via `_merge_typed_relations()` carry:

```json
{
  "confidence": 0.85,
  "evidence": "Elon Musk --[CEO of]--> Tesla Inc.",
  "raw_relation": "CEO of",
  "direction": "forward",
  "source": "relex",
  "edge_type": "CEO_OF",
  "merged": true
}
```

When a pattern rule supplies the winning confidence, `source` is `"pattern"`. When Relex wins, `source` is `"relex"`. The `merged` flag indicates `_merge_relationships()` resolved a conflict between the two sources.

---

## Performance

### Benchmarks (RTX 4080, all 4 GPU services co-existing)

| Stage | Throughput | Latency (single) |
|-------|-----------|-----------------|
| F-COREF resolution | 344 chunks/sec | 93ms |
| GLiNER-bi entity extraction | 5,400 ent/sec, 300 chunks/sec | 55ms |
| GLiNER-Relex relation scoring | 317 rel/sec, 32 chunks/sec | 204ms |

### Comparison: vLLM → Relex

| Metric | vLLM MiniCPM5 | Relex | Speedup |
|--------|--------------|-------|---------|
| Relations/sec | 0.04 | 317 | **~8,000x** |
| End-to-end (1000 docs) | Days | Minutes | **~100x** |
| Accuracy | ~70% | 68% | Comparable |
| VRAM | 3.6GB | 3GB | Similar |

---

## Related Files

| File | Purpose |
|------|---------|
| `oracle/extraction/extract_result_handler.py` | `ExtractResultHandler` — runs pattern inference + Relex inline, calls `_merge_relationships()` |
| `oracle/graph/graph_worker.py` | `GraphWorker` — receives `inferred_relationships`, writes typed edges via `_merge_typed_relations()` |
| `oracle/enrichment/relex_enricher.py` | Relex API client and scoring (called inline, not as a separate worker) |
| `oracle/enrichment/graph_enricher_vllm_deprecated.py` | vLLM enrichment worker (deprecated, gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`) |
| `docker/relex/` | GLiNER-Relex Docker service |
| `docker/coref/` | F-COREF Docker service |
| `docker/gliner/` | GLiNER-bi-v2 Docker service |
| `docker/vllm/` | vLLM MiniCPM5 service (deprecated, kept optional) |
| `tests/test_relex_enrichment.py` | Relex integration tests + throughput benchmark |
| `tests/enrichment_test_pairs.json` | 25 known entity pairs for accuracy testing |
| `tests/test_vllm_enrichment.py` | Legacy vLLM test suite |
| `docker-compose.yml` | Service definitions (profiles: gpu) |

---

*Last updated: 2026-06-01 — Inline extraction architecture, Relex + pattern merge in ExtractResultHandler*
