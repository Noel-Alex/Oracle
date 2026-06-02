# ORACLE Ingestion Pipeline — Complete Technical Report

*Generated: 2026-06-03*

This document describes the ORACLE ingestion pipeline end-to-end: every service,
every file, every data structure, every environment variable, and every known
issue. It is written so that a different AI (or developer) can understand the
entire system without reading the codebase.

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Docker Services](#2-docker-services)
3. [NATS JetStream Message Bus](#3-nats-jetstream-message-bus)
4. [Pipeline Stages (End-to-End Flow)](#4-pipeline-stages)
5. [Worker Architecture](#5-worker-architecture)
6. [GPU Inference Servers](#6-gpu-inference-servers)
7. [Knowledge Graph / FalkorDB](#7-knowledge-graph--falkordb)
8. [Entity Classification & Relationship Inference](#8-entity-classification--relationship-inference)
9. [Chunking Module](#9-chunking-module)
10. [Embedding & Qdrant](#10-embedding--qdrant)
11. [Dispatcher / PipelineRouter](#11-dispatcher--pipelinerouter)
12. [Benchmark Infrastructure](#12-benchmark-infrastructure)
13. [Complete Environment Variable Reference](#13-complete-environment-variable-reference)
14. [Known Issues & Edge Cases](#14-known-issues--edge-cases)
15. [How to Run the Pipeline](#15-how-to-run-the-pipeline)

---

## 1. System Overview

ORACLE ingests documents, extracts entities and relationships, embeds text into
a vector database, and writes everything into a knowledge graph. The pipeline is
distributed across NATS JetStream with per-stage work queues.

### Architecture at a Glance

```
Controller Layer:
  postgres:15432   nats:4222   litellm:4000   falkordb:17379   qdrant:16333

GPU Layer (--profile gpu):
  tei-emb:7997     gliner:8001    coref:8003     relex:8004

Application Layer:
  worker (NATS subscriber, CPU + GPU stages)
  PipelineRouter (NATS results → next-stage fan-out)
  Command Center (FastAPI :8010 + Vite :5173)
```

### Key Architectural Decisions

1. **NATS JetStream as message bus**: All inter-stage communication uses
   JetStream work-queue streams with at-least-once delivery, 30s ack wait,
   24h max age, 50k max messages. This provides reliable fan-out/fan-in
   without a central orchestrator.

2. **Idempotent MERGE writes**: Every graph write and Qdrant upsert uses
   deterministic SHA-256 IDs. Replaying the same input produces the same
   state — the pipeline is replay-safe.

3. **CPU/GPU split**: CPU-bound stages (parse, chunk) run in a
   `ThreadPoolExecutor` (24 threads by default). GPU stages (embed, extract)
   use shared singleton workers with `asyncio.Semaphore` concurrency control.

4. **Parallel embedding + extraction**: After chunking, embedding and
   extraction tasks are published independently and run concurrently.

5. **Inline relationship extraction**: Entity classification, pattern
   inference, and Relex scoring all happen inside `ExtractResultHandler`
   during the extraction phase — not as a separate post-hoc enrichment stage.

6. **Matryoshka embeddings**: The Jina model produces 1024-dim vectors.
   ORACLE truncates to 256d and renormalizes (Matryoshka representation
   learning), trading minimal accuracy loss for 4× storage/query speedup.

---

## 2. Docker Services

Defined in `docker-compose.yml`. All services on bridge network `oracle-swarm`.
All host ports bind to `127.0.0.1` (localhost only).

### 2.1 Always-On Infrastructure

| Service | Image | Purpose | Port |
|---------|-------|---------|------|
| **postgres** | `postgres:17-alpine` | LangGraph checkpoints, ingestion ledger, domain tables | `15432:5432` |
| **nats** | `nats:2.11-alpine` | JetStream message bus with auth token | `4222:4222`, `8222:8222` (monitoring) |
| **litellm** | `ghcr.io/berriai/litellm:main-stable` | Multi-model LLM proxy (Groq, Gemini, OpenRouter, Ollama) | `4000:4000` |
| **falkordb** | `falkordb/falkordb:latest` | Knowledge graph database (Redis-compatible, Cypher support) | `17379:6379` |
| **falkordb-browser** | `falkordb/falkordb-browser:latest` | Web UI for FalkorDB | `13500:3000` |
| **qdrant** | `qdrant/qdrant:v1.13.2` | Vector database for semantic search | `16333:6333` (HTTP), `16334:6334` (gRPC) |
| **worker** | Built from `Dockerfile.worker` | Pipeline worker (NATS subscriber) | `18080:8080` |
| **prometheus** | `prom/prometheus:latest` | Metrics scraper, 7d retention | `9090:9090` |
| **grafana** | `grafana/grafana-oss:latest` | Dashboards with Prometheus data source | `3000:3000` |

### 2.2 GPU Services (`--profile gpu`)

| Service | Image Source | Purpose | Port | VRAM |
|---------|-------------|---------|------|------|
| **tei-emb** | `ghcr.io/huggingface/text-embeddings-inference:cuda-1.9` | GPU embeddings via `jinaai/jina-embeddings-v5-text-small-retrieval` | `7997:80` | ~2.5 GB fp16 |
| **gliner** | Built from `docker/gliner/Dockerfile` | GLiNER entity extraction, 304M params | `8001:8001` | ~600 MB fp16 |
| **coref** | Built from `docker/coref/Dockerfile` | F-COREF coreference resolution | `8003:8003` | ~500 MB |
| **relex** | Built from `docker/relex/Dockerfile` | GLiNER-Relex joint NER+RE, 530M params | `8004:8004` | ~3 GB fp16 |
| **vllm** | Built from `docker/vllm/Dockerfile` | **DEPRECATED** — MiniCPM5-1B inference | `8002:8002` | varies |

**GPU contention note**: On a 12 GB card, TEI (~2.5 GB) + GLiNER (~0.6 GB) +
Relex (~3 GB) fit together (~6.1 GB). The sequential benchmark runs them one at
a time to measure per-stage throughput without contention.

### 2.3 Utility Services

| Service | Purpose |
|---------|---------|
| **nats-init** | One-shot JetStream stream creation (manual start) |
| **tailscale** | Sidecar VPN for worker Tailnet access, SOCKS5 proxy on :1055 |

### 2.4 Dockerfiles

- `docker/gliner/Dockerfile` — `pytorch/pytorch:2.5.1-cuda12.4-cudnn9-runtime`; model `urchade/gliner_multi-v2.1`; port 8001
- `docker/coref/Dockerfile` — Same PyTorch base; model `biu-nlp/f-coref`; pin `transformers==4.48.3`
- `docker/relex/Dockerfile` — Same PyTorch base; model `knowledgator/gliner-relex-large-v1.0` (530M params)
- `docker/vllm/Dockerfile` — `vllm/vllm-openai:latest`; model `openbmb/MiniCPM5-1B`; **DEPRECATED**
- `Dockerfile.worker` — Multi-stage build with `uv`; CPU and GPU variants via `--build-arg VARIANT=gpu`

---

## 3. NATS JetStream Message Bus

### 3.1 Stream Architecture

Each pipeline stage has its own JetStream stream, configured as work queues:

| Stream | Subjects | Retention | Purpose |
|--------|----------|-----------|---------|
| `oracle_ingestion` | `tasks.ingestion.parse` | Work queue, 24h, 50k msgs | Parse tasks |
| `oracle_chunking` | `tasks.chunking` | Work queue, 24h, 50k msgs | Chunk tasks |
| `oracle_embedding` | `tasks.embedding` | Work queue, 24h, 50k msgs | Embed tasks |
| `oracle_extraction` | `tasks.extraction` | Work queue, 24h, 50k msgs | Extract tasks |
| `oracle_graph_writes` | `tasks.graph_writes` | Work queue, 24h, 50k msgs | Graph write tasks |
| `oracle_results` | `oracle.results.*` | Interest, 24h | Results from all stages |
| `oracle_enrichment` | `tasks.enrichment.graph` | Work queue, 24h | **DEPRECATED** |

### 3.2 Message Types

**TaskCommandMessage** — published by dispatcher to start work:
```python
{
    "message_id": str,          # 16-char hex UUID
    "correlation_id": str,      # Links task→result across stages
    "investigation_id": str,
    "capability": str,          # "ingestion.parse" | "chunking" | "embedding" | "extraction" | "graph_writes"
    "action": "CREATE",
    "payload": dict,            # Stage-specific data (file_path, chunks, entities, etc.)
    "metadata": {
        "source_stage": str,    # "parse" | "chunk" | "embed" | "extract" | "graph"
        "timestamp": str,       # ISO-8601
        "retry_count": int,
    }
}
```

**TaskResultMessage** — published by worker after completion:
```python
{
    "message_id": str,
    "correlation_id": str,
    "investigation_id": str,
    "capability": str,
    "status": "SUCCESS" | "FAILURE" | "SKIP",
    "payload": dict,
    "metadata": {
        "source_stage": str,
        "worker_id": str,
        "elapsed_ms": float,
        "timestamp": str,
    },
    "error": Optional[str],
}
```

### 3.3 Context Tracking (`PipelineContext`)

A dataclass that travels through every stage, serialized/deserialized in message
payloads:

```python
PipelineContext(
    file_path: str,
    file_hash: str,       # SHA-256 of file contents
    file_size: int,
    file_type: str,       # "pdf" | "txt" | "md" | etc.
    investigation_id: str,
    ledger_id: Optional[str],
    correlation_id: str,  # Auto-generated 16-char hex
)
```

---

## 4. Pipeline Stages (End-to-End Flow)

### 4.1 Stage 0: File Discovery and Dispatch

**Module**: `oracle/ingestion/file_discovery.py` + `FileDiscoveryDispatcher` in `dispatcher.py`

1. `FileDiscoveryWorker.discover()` walks the corpus directory, finding files
   matching configured filters (extension, max size, max depth).
2. `FileDiscoveryDispatcher.dispatch()`:
   - Hashes each file (SHA-256, 8 KB chunk size).
   - Checks PostgreSQL `ingestion_ledger` for prior successful ingestion with
     same hash → **skips already-ingested files** (idempotency).
   - Publishes a `TaskCommandMessage(capability="ingestion.parse")` to the
     `oracle_ingestion` NATS stream for each new/changed file.
   - Updates `ingestion_ledger` with `stage=parse, status=PENDING`.

### 4.2 Stage 1: Parsing

**Module**: `oracle/ingestion/parser.py`
**Worker**: `ParseWorker` / `CapabilityExecutor._exec_parsing()`

1. Receives `file_path`, opens the file.
2. Uses **PyMuPDF (fitz)** for PDFs, **Docling** as fallback, native
   `open()` for text files.
3. Extracts: `content` (full text), `pages` (per-page text), `tables`,
   `images` metadata.
4. Returns `ParsedDocument(content, pages, tables, images, metadata)`.
5. On success: ledger `parse=COMPLETE`, publishes chunk task.
6. On empty content (common for image-only PDF scans): skips with warning,
   no downstream tasks.

**Thread model**: Runs in `ThreadPoolExecutor` with `ORACLE_PARSE_CONCURRENT=16`.

### 4.3 Stage 2: Chunking

**Module**: `oracle/ingestion/chunking.py`
**Worker**: `ChunkWorker` / `CapabilityExecutor._exec_chunking()`

1. Receives parsed document text.
2. `SemanticChunker` tries 5 strategies in order:
   - **HEADER_BASED**: Splits at Markdown-style headers. If < 2 chunks → fallback.
   - **PARAGRAPH_BASED**: Splits on `\n\s*\n`. If fails → fallback.
   - **SENTENCE_BASED**: Splits on `(?<=[.!?])\s+(?=[A-Z])`.
   - **FIXED_SIZE**: Sliding window, `chunk_size * 7` char estimate.
   - **SEMANTIC** (default): Header → paragraph → sentence cascade.
3. Config: `chunk_size=512` tokens, `chunk_overlap=128` tokens, max 50,000 chunks/doc.
4. Token estimation: HuggingFace `AutoTokenizer` from `jinaai/jina-embeddings-v5-text-small-retrieval`
   for accurate counts; `_fast_token_estimate()` (1 token ≈ 7 chars) for inner loops.
5. Returns `[{chunk_id, text, metadata, sequence}]`.

**Thread model**: Runs in `ThreadPoolExecutor` with `ORACLE_CHUNK_CONCURRENT=8`.

### 4.4 Stage 3a: Embedding → Qdrant (parallel with 3b)

**Module**: `oracle/ingestion/embedding.py`
**Worker**: `EmbedWorker` / `CapabilityExecutor._exec_embedding()`

1. Receives chunk texts and IDs.
2. Prefixes each text with `"Document: "` (triggers task-specific embeddings in the Jina model).
3. Sends batch to TEI: `POST {tei_url}/embeddings` with `{"input": [...], "model": "..."}`.
4. TEI returns 1024-dim vectors. ORACLE truncates to 256d and renormalizes:
   ```python
   truncated = emb[:256]
   norm = sqrt(sum(x**2 for x in truncated))
   result = [x / norm for x in truncated]
   ```
5. Builds `PointStruct` objects with deterministic UUIDs: `uuid.uuid5(namespace, chunk_id)`.
6. Upserts to Qdrant collection `oracle_embeddings` (Cosine distance, 256 dims).
7. On failure: retries up to 3 times with exponential backoff (1s, 2s, 4s).

**Concurrency**: `ORACLE_EMBED_CONCURRENT=4` (semaphore). TEI calls use shared
`httpx.AsyncClient` for connection reuse. Qdrant gRPC writes are offloaded to
a thread pool via `loop.run_in_executor()` to avoid blocking the event loop.

**Historical throughput target**: 400+ chunks/sec (batch 12, GPU 67%).

### 4.5 Stage 3b: Entity Extraction (parallel with 3a)

**Module**: `oracle/ingestion/entity_extraction.py`
**Worker**: `ExtractWorker` / `CapabilityExecutor._exec_extraction()`

1. Receives chunk texts and IDs.
2. Splits long texts into overlapping windows (1400 chars ≈ 350 tokens,
   200 char overlap) to fit GLiNER's 384-token max context.
3. Sends batch to GLiNER: `POST {gliner_url}/extract` with
   `{"texts": [...], "labels": [...], "threshold": 0.3}`.
4. GLiNER returns `{"results": [{"entities": [{text, label, start, end, score}]}]}`.
5. Filters noise spans (single punctuation, whitespace, single letters).
6. Deduplicates entities within each chunk by `(text.strip().lower(), entity_type)`.
7. Uses a global LRU-bounded dedup cache (50,000 entries) for cross-chunk dedup.

**Model**: `urchade/gliner_multi-v2.1` (joint-encoder, 304M params, ~600 MB VRAM fp16).
Uses 14 entity labels: person, organization, location, event, date, time, money,
percent, product, work_of_art, law, language, facility, norp, gpe.

**Historical throughput target**: 800+ chunks/sec (batch 256, GPU 63%).

### 4.6 Stage 3c: Entity Classification & Relationship Inference

**Happens inside** `ExtractResultHandler.handle_result()` in `dispatcher.py`
— NOT as a separate NATS stage.

#### Entity Classification
**Module**: `oracle/ingestion/entity_classifier.py` (672 lines)

Maps 14 GLiNER coarse labels to 9 typed FalkorDB node labels:

| GLiNER Label | FalkorDB Label | Sub-classification |
|---|---|---|
| person | `:Entity:Person` | role |
| organization, norp, language | `:Entity:Organization` | org_type (law_firm, bank, shell_company, charity, government_agency, other) |
| location, gpe, facility | `:Entity:Location` | loc_type (island, city, country, property, facility) |
| date | `:Entity:Date` | ISO 8601 normalization |
| event | `:Entity:Event` | event_type (deposition, meeting, arrest, settlement, filing) |
| money | `:Entity:FinancialRecord` | amount, currency parsing |
| law (case number) | `:Entity:LegalCase` | case_number regex match (`08-1234-CV`, `2:09-cv-00023`) |
| law (not case number) | `:Entity:Organization` | org_type=law_firm |
| product, work_of_art | `:Entity` | Generic fallback |

Entities are enriched with type-specific default properties via `get_entity_properties()`.

#### Pattern-Based Relationship Inference
**Module**: `oracle/ingestion/relationship_inference.py` (772 lines)

A **pure pattern-based rule engine** (no LLM) with 27 pattern rule groups.
For each chunk with `n` entities, it processes all `n*(n-1)/2` unordered pairs
and applies keyword phrase patterns (compiled as word-boundary regex).

**Relationship types** (20+, with confidence scores 0.60–0.90):

| Source → Target | Edge Types |
|---|---|
| Person → Person | KNOWS (0.60), ASSOCIATE_OF (0.70), EMPLOYED_BY (0.75), REPRESENTED_BY (0.85), TRAVELED_WITH (0.80), CORRESPONDED_WITH (0.70), INVESTIGATOR_OF (0.82), CUSTODY_OF (0.78) |
| Person → Org | WORKS_FOR (0.80), DIRECTED (0.85), REPRESENTED (0.80), UNDER_CUSTODY_OF (0.88), INVESTIGATED_BY (0.82) |
| Person → Location | RESIDES_AT (0.75), VISITED (0.65), OWNS (0.70), INCARCERATED_AT (0.88) |
| Person → Flight | PASSENGER_ON (0.90), PILOTED (0.85) |
| Person → Event | ATTENDED (0.70), TESTIFIED_AT (0.85), ORGANIZED (0.75), VICTIM_OF (0.88), SUBJECT_OF (0.80) |
| Org → Org | SUBSIDIARY_OF (0.80), FUNDED_BY (0.75) |
| Org → Location | BASED_IN (0.80), OWNS (0.70), FACILITY_AT (0.82) |
| Event → Location | OCCURRED_AT (0.75) |
| Event → Date | OCCURRED_ON (0.80) |
| FinancialRecord → Person/Org | FROM_ENTITY (0.70), TO_ENTITY (0.70) |

#### Relex Inline Scoring
**Module**: `oracle/ingestion/relex_inline.py`

Sends chunk text + entities to GLiNER-Relex API (port 8004) for joint NER+RE
scoring. 34 relation types mapped to FalkorDB edge types. Disabled when
`ORACLE_DISABLE_RELEX=1`.

#### Relationship Merging
**Function**: `_merge_relationships()` in `dispatcher.py`

Deduplicates pattern and Relex relationships by `(source_entity_id, target_entity_id, type)`:
- Pattern wins above confidence 0.7
- Relex wins below confidence 0.5
- Both included for different types

#### Edge Explosion Problem
The relationship inference uses **O(n²) per chunk** — for every unique entity
pair in a chunk that doesn't match a typed pattern, a generic `:RELATES_TO`
edge (confidence 0.3) is created. A chunk with 50 entities generates ~1,225
edges. With 17,824 entities across ~170 chunks with real content, this produces
tens of thousands of edges. **This is a known issue that needs investigation.**

### 4.7 Stage 4: Graph Writes → FalkorDB

**Module**: `oracle/knowledge_graph/__init__.py` (1091 lines)
**Worker**: `GraphWorker` / `CapabilityExecutor._exec_graph_writes()`

Called with batched entities and relationships (max 20 chunks per NATS message
to stay under ~1 MB message size).

`write_graph()` orchestrates:

1. **`_merge_document()`**: MERGE `:Document` node with deterministic ID
   `sha256(file_path)[:16]`.

2. **`_merge_chunks_batched()`**: MERGE `:Chunk` nodes (batched in groups of 100)
   with `:CONTAINS` edges from Document. Chunk ID: `"chk_" + chunk_id`.

3. **`_merge_entities_batched()`**: MERGE `:Entity` nodes (batched in groups of 100)
   with `:MENTIONED_IN` edges to Chunks. Entity ID: `"ent_" + sha256(name || type || chunk_id)[:16]`.

4. **`_merge_entity_relations()`**: Create symmetric `:RELATES_TO` edges between
   all co-occurring entity pairs in the same chunk (pairs deduplicated by sorted
   entity_id).

5. **`_merge_typed_relations()`**: Create typed relationships from pattern inference
   + Relex data using dynamic Cypher (variable edge type labels).

**All writes are MERGE-based** — idempotent, replay-safe.

**Graph database adapter**: `FalkorDBAdapter` in `adapter.py`. Connects via
`falkordb.asyncio.FalkorDB`, selects graph by name (default `"oracle"`).

**Concurrency**: `ORACLE_GRAPH_CONCURRENT=8`.

### 4.8 Complete Data Flow Diagram

```
[File on disk]
    │
    ▼
FileDiscoveryDispatcher
  ├─ Hash file (SHA-256)
  ├─ Check PostgreSQL ledger → skip if already ingested with same hash
  └─ Publish TaskCommandMessage(capability="ingestion.parse")
    │
    ▼ NATS oracle_ingestion stream
    │
ParseWorker (CPU, thread pool)
  ├─ PyMuPDF/Docling parse
  └─ Publish TaskResultMessage
    │
    ▼ NATS oracle.results.*
    │
PipelineRouter → ParseResultHandler
  └─ Publish TaskCommandMessage(capability="chunking")
    │
    ▼ NATS oracle_chunking stream
    │
ChunkWorker (CPU, thread pool)
  ├─ SemanticChunker (5-strategy cascade)
  └─ Publish TaskResultMessage with chunks
    │
    ▼ NATS oracle.results.*
    │
PipelineRouter → ChunkResultHandler
  ├─ Publish TaskCommandMessage(capability="embedding")    ──┐
  └─ Publish TaskCommandMessage(capability="extraction")   ──┤
    │                                                        │
    ▼ NATS oracle_embedding stream                           │
    │                                                        │
EmbedWorker (GPU: TEI)                                       │
  ├─ TEI /embeddings → 1024d vectors                         │
  ├─ Truncate to 256d, renormalize                           │
  ├─ Qdrant upsert (gRPC, thread pool)                       │
  └─ Publish TaskResultMessage                               │
    │                                                        │
    ▼ NATS oracle.results.*                                  │
    │                                                        │
PipelineRouter → EmbedResultHandler                          │
  └─ Mark embed=COMPLETE, qdrant=COMPLETE (terminal)         │
                                                             │
                                                             ▼ NATS oracle_extraction stream
                                                             │
                                           ExtractWorker (GPU: GLiNER)
                                             ├─ GLiNER /extract → entities
                                             ├─ Window splitting (1400 char, 200 overlap)
                                             └─ Publish TaskResultMessage with entities
                                                               │
                                                               ▼ NATS oracle.results.*
                                                               │
                                           PipelineRouter → ExtractResultHandler
                                             ├─ Entity classification (enrich_entities_for_graph)
                                             ├─ Pattern-based relationship inference (27 rules, O(n²))
                                             ├─ Relex inline scoring (optional, port 8004)
                                             ├─ Merge pattern + Relex relationships
                                             └─ Publish batched TaskCommandMessage(capability="graph_writes")
                                                               │
                                                               ▼ NATS oracle_graph_writes stream
                                                               │
                                           GraphWorker (FalkorDB)
                                             ├─ MERGE Document node
                                             ├─ MERGE Chunk nodes + CONTAINS edges
                                             ├─ MERGE Entity nodes + MENTIONED_IN edges
                                             ├─ MERGE RELATES_TO edges (co-occurrence)
                                             ├─ MERGE typed relationships (pattern + Relex)
                                             └─ Publish TaskResultMessage
                                                               │
                                                               ▼ NATS oracle.results.*
                                                               │
                                           PipelineRouter → GraphResultHandler
                                             └─ Mark graph=COMPLETE → PIPELINE COMPLETE
```

---

## 5. Worker Architecture

**File**: `oracle/worker.py` (1619 lines)

### 5.1 `IngestionWorker` Class

The main worker process — a long-lived asyncio application.

```python
IngestionWorker(
    nats_url: str,           # "nats://localhost:4222"
    capabilities: List[str], # ["parsing", "chunking", "embedding", "extraction", "graph_writes"]
    worker_id: str,          # "{hostname}-{pid}"
    health_port: int,        # 8080
    qdrant_url: str,         # "http://localhost:16333"
    tei_url: str,            # "http://localhost:7997"
)
```

**Lifecycle**: `connect()` → `run()` → `shutdown()`

- `connect()`: Opens NATS with infinite reconnect, creates JetStream context,
  ensures per-capability streams exist, creates durable pull consumers.
- `run()`: Infinite fetch loop from all subscriptions concurrently (1s timeouts),
  processes messages with per-stage semaphores, publishes results.
- `shutdown()`: Cancels background tasks (10s timeout), drains subscriptions.

**Stage semaphores** (configurable via env vars):

| Stage | Default Concurrency | Semaphore |
|-------|-------------------|-----------|
| Parsing | 16 | `_parse_sem` |
| Chunking | 8 | `_chunk_sem` |
| Embedding | 4 | `_embed_sem` |
| Extraction | 4 | `_extract_sem` |
| Graph writes | 8 | `_graph_sem` |

### 5.2 `CapabilityExecutor`

Routes capability names to async callables:

- **`_exec_parsing`** / **`_exec_chunking`**: CPU-bound, run in `ThreadPoolExecutor`
  (24 threads default) with **thread-local cache** for parser/chunker instances.
- **`_exec_embedding`**: GPU-bound. Uses singleton `EmbeddingWorker` shared across
  all tasks. TEI calls via shared `httpx.AsyncClient`. Semaphore `_tei_sem(16)`.
- **`_exec_extraction`**: GPU-bound. Uses singleton `EntityExtractionWorker`.
- **`_exec_graph_writes`**: FalkorDB writes. Creates FalkorDB adapter per call.

### 5.3 Health Check Server

`HealthHandler(BaseHTTPRequestHandler)` running in a daemon thread:

| Endpoint | Response |
|----------|----------|
| `/health` | `{"status": "ok"}` |
| `/ready` | 200 if NATS connected, 503 otherwise |
| `/stats` | `WorkerStats` as JSON |
| `/metrics` | Prometheus or text fallback |

### 5.4 NATS Stream → Capability Mapping

```python
CAPABILITY_JETSTREAM = {
    "parsing":          ("oracle_ingestion",     ["tasks.ingestion.parse"]),
    "chunking":         ("oracle_chunking",      ["tasks.chunking"]),
    "embedding":        ("oracle_embedding",     ["tasks.embedding"]),
    "extraction":       ("oracle_extraction",    ["tasks.extraction"]),
    "graph_writes":     ("oracle_graph_writes",  ["tasks.graph_writes"]),
    "graph_enrichment": ("oracle_enrichment",    ["tasks.enrichment.graph"]),  # DEPRECATED
}
```

---

## 6. GPU Inference Servers

### 6.1 TEI Embeddings (port 7997)

**Image**: `ghcr.io/huggingface/text-embeddings-inference:cuda-1.9`
**Model**: `jinaai/jina-embeddings-v5-text-small-retrieval`
**No custom Dockerfile** — uses pre-built HuggingFace image.

**API**:
```
POST /embeddings
{"input": ["text1", "text2", ...], "model": "jinaai/jina-embeddings-v5-text-small-retrieval"}
→ {"data": [{"embedding": [0.1, 0.2, ...]}, ...]}
```

ORACLE truncates the 1024-dim output to 256d (Matryoshka) and renormalizes.

### 6.2 GLiNER Entity Extraction (port 8001)

**File**: `docker/gliner/server.py` (240 lines)
**Model**: `urchade/gliner_multi-v2.1` (joint-encoder, 304M params, ~600 MB VRAM)
**API**:

| Endpoint | Description |
|----------|-------------|
| `GET /health` | Health check |
| `GET /model/info` | Model name, device, available labels |
| `POST /predict` | Single-text extraction |
| `POST /predict_batch` | Batch extraction (sub-batches of 64) |
| `POST /extract` | Unified endpoint (single or batch) |

**Request format** (`/extract`):
```json
{
    "texts": ["text1", "text2", ...],
    "labels": ["person", "organization", ...],
    "threshold": 0.3
}
```

**Response format**:
```json
{
    "results": [
        {"entities": [
            {"text": "John Doe", "label": "person", "start": 0, "end": 8, "score": 0.95}
        ]}
    ]
}
```

Uses `model.inference()` unified API (compatible with both joint-encoder and
bi-encoder models). Tries Flash Attention 2 first, falls back to standard
attention. fp16 by default, fp32 fallback. Noise span filtering removes single
punctuation, whitespace, single letters, and all-punctuation strings.

### 6.3 F-COREF Coreference Resolution (port 8003)

**File**: `docker/coref/server.py`
**Model**: `biu-nlp/f-coref` (~500 MB VRAM)
**API**: `POST /resolve` (single), `POST /resolve_batch`

Replaces detected pronoun clusters with antecedent text.

### 6.4 GLiNER-Relex (port 8004)

**File**: `docker/relex/server.py`
**Model**: `knowledgator/gliner-relex-large-v1.0` (530M params, ~3 GB VRAM)
**API**: `POST /score_relations`, `POST /score_batch`, `POST /relations_only`

Performs joint NER+RE in a single encoder forward pass. 34 relation types.

---

## 7. Knowledge Graph / FalkorDB

### 7.1 Database

**FalkorDB** (Redis-compatible wire protocol, supports Cypher).
Backend selected via `GRAPH_DATABASE_BACKEND` env var (default: `falkordb`).
Neo4j is commented out in docker-compose.yml but the adapter exists.

### 7.2 Node Schema

| Label | ID Property | Key Properties |
|-------|------------|----------------|
| `:Document` | `document_id` | `title`, `file_type`, `file_size`, `source_id`, `ingested_at`, `summary` |
| `:Chunk` | `graph_id` (`chk_` prefix) | `chunk_id`, `document_id`, `sequence`, `text` |
| `:Entity` | `entity_id` (`ent_` prefix) | `name`, `entity_type`, `type`, `confidence`, `first_seen`, `graph_labels` |
| `:Entity:Person` | (inherits) | `aliases`, `dob`, `nationality` |
| `:Entity:Organization` | (inherits) | `aliases`, `jurisdiction`, `org_type` |
| `:Entity:Location` | (inherits) | `aliases`, `loc_type` |
| `:Entity:Date` | (inherits) | `date_value` (ISO 8601), `date_precision` |
| `:Entity:Event` | (inherits) | `participants`, `description`, `event_type` |
| `:Entity:FinancialRecord` | (inherits) | `amount`, `currency`, `record_type` |
| `:Entity:LegalCase` | (inherits) | `case_number`, `court`, `jurisdiction`, `filing_date`, `parties` |
| `:Flight` | (not from GLiNER) | `flight_number`, `tail_number`, `departure_location`, `arrival_location` |

### 7.3 Edge Types

**Structural (always created)**:
- `(:Document)-[:CONTAINS {sequence}]→(:Chunk)`
- `(:Entity)-[:MENTIONED_IN]→(:Chunk)`
- `(:Entity)-[:RELATES_TO]→(:Entity)` — generic co-occurrence (all pairs in chunk)

**Typed (pattern inference + Relex)**:
- Person/Org/Location/Event/Date/Financial edges (see Section 4.6 above)

**Investigation subgraph**:
- `(:Investigation)-[:HAS_FINDING]→(:Finding)`
- `(:Finding)-[:DERIVED_CLAIM]→(:Claim)`
- `(:Claim)-[:SUPPORTED_BY]→(:Evidence)` / `[:CONTRADICTED_BY]→(:Evidence)`
- `(:Evidence)-[:SOURCE_IS]→(:Chunk)`
- `(:Investigation)-[:HAS_HYPOTHESIS]→(:Hypothesis)`

### 7.4 Deterministic IDs

- Document: `sha256(file_path)[:16]`
- Chunk: `"chk_" + chunk_id`
- Entity: `"ent_" + sha256(name || entity_type || chunk_id)[:16]`
- Every write uses Cypher `MERGE` → idempotent, replay-safe.

---

## 8. Entity Classification & Relationship Inference

### 8.1 Entity Classifier (`entity_classifier.py`, 672 lines)

**Entry point**: `enrich_entities_for_graph(entities) → List[dict]`

Pipeline:
1. `classify_entities_batch()` — maps GLiNER labels to graph labels.
2. Sub-classification heuristics:
   - **Organization types** (priority-ordered): law_firm (matches `\bllp\b`, `\blaw\b`),
     government_agency (`\bdepartment\b`, `\bfbi\b`), charity (`\bfoundation\b`),
     shell_company (`\binc\b`, `\bllc\b`), bank (`\bbank\b`)
   - **Location types**: island, city, country, property, facility
   - **Event types**: deposition, meeting, arrest, settlement, filing
   - **LegalCase**: Regex patterns for docket-style case numbers (`08-1234-CV`, `2:09-cv-00023`)
3. Property attachment via `get_entity_properties()`.

### 8.2 Relationship Inference (`relationship_inference.py`, 772 lines)

**Class**: `RelationshipInferenceEngine`

- **27 pattern rule groups** in `_build_rules()`, indexed bidirectionally
  by `(source_label, target_label)`.
- **Keyword matching**: Single-word phrases 4+ chars use **left-anchored prefix**
  matching (`\bphrase` → matches "knows", "knowing", "known"). Multi-word and
  short words use full word boundaries (`\bphrase\b`).
- **First-match-wins** within each label group, but highest confidence across all
  matching rules is selected.
- **`infer_all_from_chunk()`**: O(n²) all-pairs. Typed edges for matched pairs,
  generic `:RELATES_TO` (confidence 0.3) for ALL remaining pairs.

### 8.3 Relex Inline Scoring (`relex_inline.py`)

**Function**: `score_relations_inline(entities, chunk_texts) → List[dict]`

Sends chunk texts to Relex API, matches returned relations to entity pairs via
fuzzy name matching. 34 relation types mapped to FalkorDB edge types. Source
provenance: `method: "gliner_relex"`.

---

## 9. Chunking Module

**File**: `oracle/ingestion/chunking.py` (1112 lines)

### 9.1 Configuration

| Parameter | Default | Description |
|-----------|---------|-------------|
| `chunk_size` | 512 tokens | Target tokens per chunk (~3500 chars) |
| `chunk_overlap` | 128 tokens | Overlap between chunks |
| `max_chunks` | 50,000 | Per-document limit |
| `min_chunk_size` | 50 tokens | Skip chunks below this |
| `max_chunk_size` | 1024 tokens | Hard upper limit |
| `workers` | 4 | Thread pool for concurrent document chunking |
| `timeout` | 300s | Per-document timeout |

### 9.2 Five Strategies (`ChunkingStrategy` enum)

1. **SEMANTIC** (default) — Cascade: header → paragraph → sentence.
2. **HEADER_BASED** — Splits at Markdown headers (`^(#{1,6}\s+.+|.+[=:]\s*$)`).
   Tiny sections merged into previous; large sections further split.
3. **PARAGRAPH_BASED** — Splits on `\n\s*\n`, accumulates paragraphs until
   reaching chunk_size, with overlap from previous chunk end.
4. **SENTENCE_BASED** — Splits on `(?<=[.!?])\s+(?=[A-Z])` with overlap.
5. **FIXED_SIZE** — Simple sliding window with `chunk_size * 7` char estimate.

### 9.3 Token Estimation

- **Accurate**: HuggingFace `AutoTokenizer` from `jinaai/jina-embeddings-v5-text-small-retrieval`
  (used for final metadata).
- **Fast**: `_fast_token_estimate()` uses 1 token ≈ 7 chars heuristic
  (used in inner assembly loops to avoid tokenizer overhead).

### 9.4 AsyncChunkingPool

Wraps `SemanticChunker` with `ThreadPoolExecutor` for concurrent document
chunking. Supports progress callbacks, cancellation, and `chunk_batch()`.

---

## 10. Embedding & Qdrant

**File**: `oracle/ingestion/embedding.py`

### 10.1 EmbeddingWorker

```python
EmbeddingWorker(
    model_name="jinaai/jina-embeddings-v5-text-small-retrieval",
    embedding_dim=256,           # Truncated from 1024 via Matryoshka
    batch_size=32,
    max_retries=3,
    retry_delay_seconds=1.0,
    timeout_seconds=300,
    tei_url="http://localhost:7997",
    qdrant_url="http://localhost:16333",
    qdrant_collection="oracle_embeddings",
)
```

### 10.2 TEI Call Flow

1. Prefix text with `"Document: "` (task-specific embedding trigger).
2. POST to `{tei_url}/embeddings`.
3. Extract `[item["embedding"] for item in response["data"]]`.
4. Truncate to 256d, renormalize to unit length.
5. Retry up to 5 times with exponential backoff (`0.5 * 2^attempt + jitter`).

### 10.3 Qdrant Write Path

- **Client**: `QdrantClient(host, grpc_port, prefer_grpc=True)`, lazily initialized
  with double-checked locking + `threading.Lock()`.
- **Port derivation**: HTTP → gRPC: `parsed.port + 1` (e.g., 16333 → 16334).
- **Batch upsert**: `client.upsert(points, wait=True)` offloaded to thread pool
  via `loop.run_in_executor()` to avoid blocking the asyncio event loop.
- **Point IDs**: `uuid.uuid5(namespace, chunk_id)` — deterministic, idempotent.

### 10.4 AsyncEmbeddingPool

Partitions chunks into batches of `batch_size`, processes each batch concurrently
under an `asyncio.Semaphore(max_workers)`. Each batch:
1. Acquires GPU mutex.
2. Sends all prefixed texts in one TEI request.
3. Builds `PointStruct` list and batch-upserts to Qdrant.

---

## 11. Dispatcher / PipelineRouter

**File**: `oracle/ingestion/dispatcher.py` (1271 lines)

### 11.1 PipelineRouter

Central orchestrator that subscribes to `oracle.results.<investigation_id>` and
routes results to stage-specific handlers:

```python
STAGE_HANDLERS = {
    "parse":  ParseResultHandler,
    "chunk":  ChunkResultHandler,
    "embed":  EmbedResultHandler,
    "extract": ExtractResultHandler,
    "graph":  GraphResultHandler,
}
```

Each handler's `handle_result()` returns `List[TaskCommandMessage]` for the next
stage(s). The router publishes them via `bus.publish_task_command()`.

### 11.2 Handler Summary

| Handler | Input | Output Tasks |
|---------|-------|-------------|
| `ParseResultHandler` | Parsed text | 1 chunk task |
| `ChunkResultHandler` | Chunks | **2 tasks** (embed + extract, parallel) |
| `EmbedResultHandler` | Embeddings | None (terminal) |
| `ExtractResultHandler` | Entities | Batched graph tasks (max 20 chunks/msg) |
| `GraphResultHandler` | Graph results | None (terminal) |

### 11.3 ExtractResultHandler Detail

The most complex handler. Pipeline:
1. Entity classification via `enrich_entities_for_graph()`.
2. Pattern-based relationship inference via `RelationshipInferenceEngine.infer_all_from_chunk()`.
3. Relex inline scoring via `score_relations_inline()` (unless `ORACLE_DISABLE_RELEX=1`).
4. Merge pattern + Relex relationships via `_merge_relationships()`.
5. Batch entities/relationships by chunk_id (max 20 chunks per NATS message).
6. Publish graph write tasks.

### 11.4 PostgreSQL Ingestion Ledger

Tracks per-stage status for every file:
```sql
ingestion_ledger: file_path, file_hash, investigation_id, status, created_at
ledger_stage_status: ledger_id, stage (parse/chunk/embed/extract/qdrant/graph),
                     status (PENDING/COMPLETE/FAILED), timestamp
```

---

## 12. Benchmark Infrastructure

### 12.1 Sequential GPU Benchmark

**File**: `benchmarks/benchmark_sequential_gpu.py` (783 lines)

Runs the pipeline in 4 sequential phases to measure per-stage throughput without
GPU resource contention:

| Phase | GPU Service | Worker Capabilities | Stages |
|-------|------------|---------------------|--------|
| 1 | None | `parsing,chunking` | Parse + Chunk |
| 2 | TEI only | `embedding` (concurrent=16) | Embed → Qdrant |
| 3 | GLiNER only, Relex disabled | `extraction,graph_writes` (concurrent=16) | Extract → Graph |
| 4 | None | None | FalkorDB verification |

**Usage**:
```bash
python benchmarks/benchmark_sequential_gpu.py [--docs N]
```

**Measurement**: Polls NATS JetStream stream depths every 5s with adaptive idle
detection. A stage is "done" when both `pending == 0` and `ack_pending == 0`
for 8 consecutive checks (40s idle → covers 30s NATS redelivery window).

**Pass/fail thresholds**:
- Parse: ≥ 94% of input docs (6% allowance for image-only PDFs)
- Embed: ≥ 95% of queued tasks
- Extract: ≥ 90% of queued tasks
- FalkorDB: ≥ 80% of input docs present in graph

**Between runs**: `purge_all_state()` deletes all NATS streams+consumers, wipes
PostgreSQL ledger tables, deletes FalkorDB graph, recreates Qdrant collection.

### 12.2 Other Benchmarks

```bash
# Quality checks (7 categories, 30 individual checks)
python -m oracle.benchmarks.quality_checks

# Stress tests (6 scenarios)
python -m oracle.benchmarks.stress_test --quick

# Throughput benchmarks (parse, chunk, embed, extract, graph write, full pipeline)
python -m oracle.benchmarks.throughput_benchmarks --iterations 5
```

---

## 13. Complete Environment Variable Reference

### 13.1 Worker Configuration

| Variable | Default | Module |
|----------|---------|--------|
| `ORACLE_NATS_URL` | `nats://localhost:4222` | `worker.py` |
| `ORACLE_WORKER_CAPABILITIES` / `ORACLE_CAPABILITIES` | `"parsing,chunking,embedding,extraction,graph_writes"` | `worker.py` |
| `ORACLE_WORKER_ID` | `{hostname}-{pid}` | `worker.py` |
| `ORACLE_HEALTH_PORT` | `8080` | `worker.py` |
| `ORACLE_MAX_BACKGROUND_TASKS` | `200` | `worker.py` |
| `ORACLE_THREAD_POOL_SIZE` | `24` | `worker.py` |
| `ORACLE_COORDINATOR_URL` | (none) | `worker.py` |

### 13.2 Per-Stage Concurrency

| Variable | Default | Stage |
|----------|---------|-------|
| `ORACLE_PARSE_CONCURRENT` | `16` | Parsing |
| `ORACLE_CHUNK_CONCURRENT` | `8` | Chunking |
| `ORACLE_EMBED_CONCURRENT` | `4` | Embedding |
| `ORACLE_EXTRACT_CONCURRENT` | `4` | Extraction |
| `ORACLE_GRAPH_CONCURRENT` | `8` | Graph writes |

### 13.3 GPU Services

| Variable | Default | Module |
|----------|---------|--------|
| `ORACLE_TEI_URL` | `http://localhost:7997` | `worker.py`, `embedding.py` |
| `ORACLE_GLINER_URL` | (none) | `entity_extraction.py` |
| `ORACLE_GLINER_MODEL` | `urchade/gliner_multi-v2.1` | `worker.py` |
| `ORACLE_GLINER_THRESHOLD` | `0.3` | `worker.py`, `entity_extraction.py` |
| `ORACLE_RELEX_URL` | `http://localhost:8004` | `relex_inline.py` |
| `ORACLE_DISABLE_RELEX` | (not set) | `dispatcher.py`, benchmark |
| `ORACLE_RELEX_ENTITY_THRESHOLD` | `0.3` | `relex_inline.py` |
| `ORACLE_RELEX_RELATION_THRESHOLD` | `0.5` | `relex_inline.py` |
| `ORACLE_ENABLE_COREF` | (not set) | pipeline |

### 13.4 Databases

| Variable | Default | Module |
|----------|---------|--------|
| `ORACLE_QDRANT_URL` | `http://localhost:16333` | `worker.py`, `embedding.py` |
| `QDRANT_API_KEY` | (none) | `embedding.py` |
| `ORACLE_VECTOR_STORE` | `""` (Qdrant) | `embedding.py` |
| `FALKORDB_HOST` | `localhost` | `worker.py` |
| `FALKORDB_PORT` | `17379` | `worker.py` |
| `FALKORDB_PASSWORD` | (none) | `worker.py` |
| `GRAPH_DATABASE_BACKEND` | `falkordb` | `pipeline_worker.py` |
| `POSTGRES_HOST` | `localhost` | ledger |
| `POSTGRES_PORT` | `15432` | ledger |
| `POSTGRES_USER` | `oracle` | ledger |
| `POSTGRES_PASSWORD` | `oracle_pass_2026` | ledger |
| `POSTGRES_DB` | `oracle` | ledger |

### 13.5 LiteLLM / LLM

| Variable | Default | Module |
|----------|---------|--------|
| `ORACLE_LITELLM_URL` | (none) | `llm_client.py` |
| `ORACLE_LITELLM_MASTER_KEY` | (none) | `llm_client.py` |
| `ORACLE_LITELLM_TIMEOUT` | (none) | `llm_client.py` |

### 13.6 Deprecated

| Variable | Default | Purpose |
|----------|---------|---------|
| `ORACLE_ENABLE_DEPRECATED_ENRICHMENT` | `0` | Gate for old graph_enrichment capability |
| `ORACLE_ENRICHMENT_BACKEND` | `"relex"` | "relex" or "vllm" |

---

## 14. Known Issues & Edge Cases

### 14.1 Edge Explosion (O(n²) RELATES_TO)

**Severity**: HIGH — For chunks with many entities, the `RELATES_TO` edge
count grows as `n*(n-1)/2`. A chunk with 50 entities generates over 1,200 edges.
Across ~170 chunks with 17,824 entities, this produced 89,309 edges.

**Cause**: `_merge_entity_relations()` in `knowledge_graph/__init__.py` creates
a `:RELATES_TO` edge for EVERY unique unordered entity pair in a chunk.
`infer_all_from_chunk()` also creates fallback `:RELATES_TO` edges for all pairs
that don't match typed patterns.

**Impact**: FalkorDB write bottleneck — 110/347 graph writes complete, 237 stall
indefinitely under the load.

### 14.2 Image-Only PDFs (Zero Chunks)

**Severity**: MEDIUM — ~519 of 1000 EFTA PDFs are image-only scans with zero
extractable text. These produce `chunk_empty` results (expected, not a bug).

**Impact**: Historical benchmarks measured "chunks/sec" while the current
benchmark measures "docs/sec" — most of which have 0 chunks. This makes
throughput comparisons invalid.

### 14.3 Qdrant gRPC Blocking

**Severity**: FIXED — Synchronous `client.upsert()` was blocking the asyncio
event loop under concurrent load. Fixed by offloading to thread pool via
`loop.run_in_executor()` and adding `threading.Lock` for singleton client.

### 14.4 GLiNER Model Mismatch

**Severity**: FIXED — Bi-encoder model (`knowledgator/gliner-bi-base-v2.0`)
produces cosine similarity scores 0.01–0.17 but the threshold was set to 0.3
(joint-encoder range). This filtered ALL entities. Fixed by switching back to
joint-encoder `urchade/gliner_multi-v2.1`.

### 14.5 GLiNER Startup Time

**Severity**: FIXED — Joint-encoder model download and loading takes 3-5 minutes.
Health check start period was 120s (too short), causing container restarts.
Fixed by extending to 600s and pre-copying model files from host HF cache.

### 14.6 Entity Dedup Cache Saturation

**Severity**: MITIGATED — The shared worker's global dedup cache (LRU, 50k entries)
accumulates entity names across all documents. With the joint-encoder finding
many entities, the cache can saturate and filter legitimate cross-document
entities. A per-document `reset_dedup_cache()` call was added then removed
(as it's destructive for joint-encoder). Current approach: LRU eviction at
50k entries is the compromise.

### 14.7 FalkorDB Write Bottleneck

**Severity**: UNRESOLVED — Under heavy concurrent write load (8 graph workers),
FalkorDB struggles with the volume of MERGE operations, especially with the
O(n²) RELATES_TO edges. Only 110/347 graph tasks complete; 237 stall.

### 14.8 NATS Redelivery During Drain Detection

**Severity**: HANDLED — The benchmark's `wait_for_stage_drain()` distinguishes
"truly idle" (pending=0, ack_pending=0) from "stuck in redelivery" (pending > 0
but no progress). Uses 40s idle threshold (8 checks at 5s) to cover 30s NATS
redelivery window.

---

## 15. How to Run the Pipeline

### 15.1 Starting the Stack

```bash
# 1. Start core infrastructure
docker compose up -d postgres nats litellm falkordb qdrant prometheus grafana

# 2. Initialize NATS streams
docker compose up nats-init

# 3. Start GPU services (12 GB+ VRAM recommended)
docker compose --profile gpu up -d tei-emb gliner

# 4. Optional: Start Relex for typed relationship extraction
docker compose --profile gpu up -d relex

# 5. Optional: Start coref for pronoun resolution
docker compose --profile gpu up -d coref

# 6. Start worker
docker compose up -d worker
```

### 15.2 Running Ingestion

```bash
# Via the dispatcher script
.venv/bin/python scripts/dispatch_ingestion.py --corpus /path/to/corpus

# Or run the router directly
.venv/bin/python scripts/run_router.py --investigation-id <uuid>
```

### 15.3 Running the Sequential GPU Benchmark

```bash
# With 1000 docs (default)
python benchmarks/benchmark_sequential_gpu.py

# With custom doc count
python benchmarks/benchmark_sequential_gpu.py --docs 250

# Benchmark writes results to reports/benchmarks/
```

### 15.4 Smoke Test (Verifies End-to-End)

```bash
mkdir -p tmp/oracle-smoke-corpus
cat <<'EOF' > tmp/oracle-smoke-corpus/sample_text.txt
ORACLE smoke test input.
This file verifies local file discovery and text parsing.
EOF

.venv/bin/python tests/test_complete_e2e.py \
  --corpus tmp/oracle-smoke-corpus \
  --output tmp/oracle-smoke-output
```

Expected: `Overall: PASS`

### 15.5 E2E Without LiteLLM

```bash
ORACLE_E2E_SKIP_LITELLM=1 .venv/bin/python tests/test_e2e_without_litellm.py
```

Writes report to `reports/e2e-without-litellm-report.md`.

### 15.6 Accessing Dashboards

- Qdrant: `http://localhost:16333/dashboard`
- FalkorDB Browser: `http://localhost:13500`
- Grafana: `http://localhost:13000`
- Prometheus: `http://localhost:19090`
- NATS Monitoring: `http://localhost:8222`
- Worker Health: `http://localhost:18080/health`

### 15.7 Graph Visualization

```bash
# Pre-compute graph layout, PageRank, and Louvain communities
.venv/bin/python scripts/precompute_graph_layout.py [--force] [--iterations 50]
```

### 15.8 Corpus Profiles

```python
from oracle.profiles import get_profile_for_corpus

profile = get_profile_for_corpus("epstein_files")  # or "bible_kjv", "default"
```

Profiles configured in `oracle/profiles.py`.

---

## Appendix A: File Map

| File | Lines | Purpose |
|------|-------|---------|
| `oracle/worker.py` | 1619 | Main worker process (NATS subscriber) |
| `oracle/ingestion/dispatcher.py` | 1271 | PipelineRouter + all StageHandlers |
| `oracle/ingestion/chunking.py` | 1112 | SemanticChunker + AsyncChunkingPool |
| `oracle/knowledge_graph/__init__.py` | 1091 | write_graph() + all MERGE operations |
| `oracle/ingestion/embedding.py` | ~1100 | EmbeddingWorker + TEI + Qdrant |
| `oracle/ingestion/entity_extraction.py` | ~900 | EntityExtractionWorker + GLiNER |
| `oracle/ingestion/relationship_inference.py` | 772 | Pattern engine, 27 rule groups |
| `oracle/ingestion/entity_classifier.py` | 672 | GLiNER label → graph node typing |
| `oracle/ingestion/pipeline_worker.py` | ~950 | Per-stage NATS worker classes |
| `oracle/ingestion/parser.py` | ~500 | DocumentParser (PyMuPDF/Docling) |
| `oracle/ingestion/file_discovery.py` | ~300 | FileDiscoveryWorker |
| `oracle/ingestion/relex_inline.py` | ~150 | Inline Relex scoring during extraction |
| `benchmarks/benchmark_sequential_gpu.py` | 783 | Sequential GPU benchmark |
| `docker/gliner/server.py` | 240 | GLiNER REST API server |
| `docker/gliner/Dockerfile` | 31 | GLiNER container build |

## Appendix B: Historical Throughput Targets

From a previous benchmark run (before the bi-encoder regression):

| Stage | Throughput | Configuration |
|-------|-----------|---------------|
| TEI Embedding | **466 chunks/sec** | Batch 12, GPU 67% |
| GLiNER Extraction | **803 chunks/sec** | Batch 256, GPU 63% |

**Current status**: These targets have NOT been re-achieved after the model
switch and subsequent fixes. The sequential benchmark measures `docs/sec`
(many with zero chunks from image-only PDFs), making direct comparison
invalid. Re-benchmarking with a text-rich corpus is needed.

---

*End of technical report.*
