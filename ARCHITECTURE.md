# ORACLE Architecture Overview

> How ORACLE fits together: services, data flow, and how things scale.

---

## The 30-second view

ORACLE is a research agent built on a distributed, multi-service stack. It ingests documents, builds a typed knowledge graph, and runs autonomous investigations. Under the hood it is seven Docker services — plus GPU-accelerated inference — talking through a NATS JetStream message bus. A FastAPI + React **Command Center** provides real-time observability, graph visualization, and operational control.

---

## Services and roles

```
┌──────────────────────────────────────────────────────────────────┐
│                      ORACLE Controller                           │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐       │
│  │ Postgres │  │   NATS   │  │FalkorDB  │  │  Qdrant  │       │
│  │(checkpt) │  │(JetStream│  │(kn graph)│  │(vectors) │       │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └────┬─────┘       │
│       │             │            │              │              │
│  ┌──────────┐  ┌──────────┐  ┌──────────────────────────┐     │
│  │ LiteLLM  │  │  Worker  │  │  Command Center          │     │
│  │(routing) │  │ (tasks)  │  │  FastAPI :8010           │     │
│  └──────────┘  └──────────┘  │  React SPA (Vite)        │     │
│                               └──────────────────────────┘     │
│  ┌──────────────────────────────────────────────────┐         │
│  │  GPU Node (optional)                               │         │
│  │  ┌─────────────────┐  ┌─────────────────┐         │         │
│  │  │  tei-emb        │  │  gliner         │         │         │
│  │  │ (embeddings)    │  │ (N.E.R.)        │         │         │
│  │  └─────────────────┘  └─────────────────┘         │         │
│  │  ┌─────────────────┐  ┌─────────────────┐         │         │
│  │  │  coref          │  │  relex          │         │         │
│  │  │ (pronoun res.)  │  │ (inline RE)     │         │         │
│  │  └─────────────────┘  └─────────────────┘         │         │
│  └──────────────────────────────────────────────────┘         │
└──────────────────────────────────────────────────────────────────┘
```

---

## Data flow during ingestion

```
Raw corpus
   │
   ▼
NATS queue "ingestion.workload"
   │
   ▼
┌─────────────────┐
│   ingestion     │  (worker pulls from NATS)
│   pipeline      │
│                 │
│ 1. Parse        │
│ 2. Chunk        │
│ 3. Extract      │──► GLiNER (entity extraction)
│    entities     │
│ 4. Extract      │──► GLiNER-Relex (inline relation extraction)
│    relations    │    joint NER+RE in single forward pass
│ 5. Merge        │──► dispatcher._merge_relationships()
│    relations    │    pattern (27 rules) + Relex typed edges
│ 6. Classify     │──► entity_classifier.py
│    entities     │    (GLiNER label → typed node)
│ 7. Embed        │──► TEI (text embeddings)
│    chunks       │
└────────┬────────┘
         │
   ┌─────┴──────┐
   │            │
   ▼            ▼
Qdrant      FalkorDB
(vectors)  (typed entities,
          typed relationships,
          chunks,
          documents)
```

1. **Worker fetches task** from NATS JetStream.
2. **Parse** the document into text chunks.
3. **Extract** named entities via GLiNER2 on GPU.
4. **Extract relations** inline via GLiNER-Relex — `ExtractResultHandler` sends entity pairs with context to Relex (`:8004`), which performs joint NER+RE in a single encoder forward pass (317 rel/sec, 34 zero-shot relation types mapped to 13 FalkorDB edge types).
5. **Merge relationships** in `dispatcher._merge_relationships()` — pattern-based rules (27 patterns covering all entity pair combinations) are combined with Relex typed edges, with conflicts resolved by confidence.
6. **Classify** entities into typed node labels (`:Entity:Person`, `:Entity:Organization`, etc.) with sub-classification (org_type, loc_type, event_type).
7. **Embed** chunks via TEI (HuggingFace Text Embeddings Inference) running on GPU.
8. **Store** vectors in Qdrant (deterministic UUID5 IDs), typed entities and relationships in FalkorDB (MERGE-based idempotent writes).

### Idempotency guarantees

- Content-hash based file skipping (SHA-256) in the ingestion ledger
- MERGE-based graph writes — re-running ingestion doesn't duplicate entities or relationships
- Deterministic UUID5 embedding IDs from chunk_id
- NATS dead-letter queues (7 companion `_DLQ` streams, 90-day retention)
- Per-stage ledger tracking with retry queue and exponential backoff

---

## Typed Knowledge Graph Schema

ORACLE uses multi-label FalkorDB nodes for type-safe queries:

### Node types

| Label Pattern | Examples | Properties |
|---------------|----------|------------|
| `:Entity:Person` | Individuals | name, aliases, birth_date, nationality |
| `:Entity:Organization` | Companies, agencies | name, aliases, org_type (corp/govt/ngo) |
| `:Entity:Location` | Places, addresses | name, loc_type (city/country/airport) |
| `:Entity:Date` | Temporal points | name, iso_date |
| `:Entity:Event` | Meetings, flights | name, event_type, date |
| `:Entity:Money` | Financial amounts | name, amount, currency |
| `:Entity:Law` | Legal cases, statutes | name, case_number, jurisdiction |
| `:Document` | Source documents | file_path, file_hash, file_type |
| `:Chunk` | Text chunks | chunk_index, chunk_hash, text (truncated) |
| `:Claim` | Assertions | claim_text, confidence, speaker |
| `:Investigation` | Investigation runs | investigation_id, question, status |
| `:Hypothesis` | Working theories | hypothesis_text, confidence, status |

### Relationship types (typed, not generic)

| Relationship | From | To | Example |
|-------------|------|----|---------|
| `KNOWS` | Person | Person | Epstein knew Maxwell |
| `PASSENGER_ON` | Person | Event | Smith was on Flight 123 |
| `LOCATED_IN` | Location | Location | Palm Beach is in Florida |
| `OWNS` | Person/Org | Entity | Epstein owned the jet |
| `EMPLOYS` | Organization | Person | FBI employs Agent X |
| `MENTIONED_IN` | Entity | Chunk | Entity appears in text chunk |
| `CONTAINS` | Document | Chunk | Document contains text chunk |
| `SUPPORTS` | Evidence | Claim/Hypothesis | Evidence supports a claim |
| `REFUTES` | Evidence | Claim/Hypothesis | Evidence refutes a claim |
| `RELATES_TO` | Entity | Entity | Generic fallback relationship |

Key modules:
- **Entity classifier** (`oracle/ingestion/entity_classifier.py`, 645 lines): Maps GLiNER labels to typed node labels with sub-classification
- **Relationship inference** (`oracle/ingestion/relationship_inference.py`, 699 lines): `RelationshipInferenceEngine` with 27 pattern rules
- **Graph writer** (`oracle/knowledge_graph/__init__.py`, 1,070 lines): `_merge_entities_batched()` with FOREACH/CASE dynamic Cypher, `_merge_typed_relations()`, `write_investigation_graph()`

---

## Tool System

ORACLE has 12 typed tools with Pydantic-validated input/output and pluggable backend executors:

### Base tools (8)

| Tool | Backend | Purpose |
|------|---------|---------|
| `graph_search` | FalkorDB (Cypher) | Traverse the knowledge graph |
| `vector_search` | Qdrant | Semantic search over chunks |
| `entity_lookup` | FalkorDB | Look up entities by ID or name |
| `claim_trace` | FalkorDB | Trace claims back to source documents |
| `source_fetch` | Local corpus | Retrieve original document text |
| `contradiction_check` | FalkorDB + rules | Detect conflicting claims |
| `model_call` | LiteLLM | Call LLM models through the gateway |
| `report_note` | Report store | Save investigation notes |

### Domain tools (4)

| Tool | Purpose | Example query |
|------|---------|---------------|
| `temporal_query` | Time-window queries | "What happened between June 2002 and March 2005?" |
| `relationship_path` | Multi-hop path finding | "Find all connections between Epstein and Maxwell" |
| `passenger_list` | Flight manifest queries | "Who was on Flight 42 on 2003-07-15?" |
| `financial_flow` | Money movement tracing | "Trace all payments over $100K in 2004" |

All tools are wired via `wire_all_executors()` (base, in `oracle/tools/executors.py`, 1,568 lines) and `wire_domain_executors()` (domain, in `oracle/tools/new_tools.py`, 970 lines). When backends are unavailable, tools fall back to demo/mock results so the investigation graph can be tested offline.

### Tool execution flow

```
investigation_graph.py
  tool_dispatcher_node
       │
       ▼
  registry.run_tool(name, params)
       │
       ├── Pydantic input validation
       ├── executor(validated_input)
       │     └── partial(dependency, ...)
       └── ToolResult envelope (ok/fail/elapsed_ms)
```

---

## Investigation Pipeline

The investigation system uses a LangGraph state machine with 8 nodes and conditional routing:

```
planner ──► tool_dispatcher ──► evidence_collector ──► hypothesis_generator
                                                             │
                                                        orchestrator
                                                    ┌──────┼──────┐
                                                    ▼      ▼      ▼
                                              challenger  loop  reporter
                                                    │             │
                                                    └─────┬───────┘
                                                          ▼
                                                      completer
```

### Node responsibilities

| Node | Role |
|------|------|
| `planner` | Decompose the investigation question into sub-tasks and select tools |
| `tool_dispatcher` | Execute selected tools via `registry.run_tool()` |
| `evidence_collector` | Aggregate tool results into structured evidence items |
| `hypothesis_generator` | Form/update hypotheses from accumulated evidence |
| `orchestrator` | Decide next step: challenge findings, loop for more evidence, or report |
| `challenger` | Adversarial review — contradiction detection, negation mismatch, devil's advocate |
| `reporter` | Synthesize final report from evidence and hypotheses |
| `completer` | Persist findings to graph, write final report, mark investigation complete |

Key modules:
- **Investigation graph** (`oracle/investigation_graph.py`, 1,019 lines): 8 nodes with conditional `_orchestrator_router()` edges
- **Investigation state** (`oracle/investigation_state.py`, 582 lines): Hypothesis lifecycle, contradiction detection, evidence tracking, merging
- **Investigation writer** (`oracle/knowledge_graph/investigation_writer.py`, 428 lines): MERGE-based persistence of Investigations, Claims, Evidence, Hypotheses, Contradictions, Findings
- **Report engine** (`oracle/reporting/report_engine.py`, 503 lines): Confidence blending with provenance chains, exports to Markdown/HTML/PDF/DOCX

### Checkpointing

LangGraph state is checkpointed to PostgreSQL via `AsyncPostgresSaver` (`oracle/checkpointer.py`, 175 lines). Investigations survive worker restarts. Thread IDs are deterministic from investigation IDs.

---

## Knowledge Graph Visualization Pipeline

The Command Center renders the full knowledge graph using a pre-computed server-side layout:

```
FalkorDB ──► networkx spring_layout ──► viz_x, viz_y, viz_pagerank, viz_community
  (Cypher)    (scripts/precompute_      written back to FalkorDB node properties
               graph_layout.py)
                    │
                    ▼
           GET /api/graph/export
           (FastAPI reads viz_ props,
            returns nodes + edges as JSON)
                    │
                    ▼
           React GraphPage
           (sigma.js WebGL renderer
            with LOD, community colors,
            no client-side physics)
```

**Key design decisions:**
- Layout is computed **once** server-side (`spring_layout`, 50 iterations, ~7 min for 12K nodes) and stored as node properties
- PageRank and Louvain communities are pre-computed for LOD filtering and coloring
- The frontend receives pre-positioned nodes — no force simulation on page load
- Edge endpoints are resolved via FalkorDB internal node IDs, eliminating self-loops
- Graph scales to 100K+ nodes via WebGL rendering (sigma.js + graphology)

**Relevant endpoints:**
| Endpoint | Purpose |
|----------|---------|
| `GET /api/graph/export?limit=N` | Type-proportional graph data with edges |
| `GET /api/graph/summary` | Node/edge counts, top entities |
| `GET /api/graph/health` | Database connectivity status |

**Relevant script:** `scripts/precompute_graph_layout.py [--force] [--iterations N]`

---

## Relation Extraction Pipeline (Inline, Encoder-Based)

Relation extraction now runs **inline** during the extraction phase via `ExtractResultHandler` — not as a separate post-hoc enrichment task. GLiNER-Relex (530M params, bidirectional encoder) performs joint NER+relation extraction in a single forward pass at 317 relations/sec (~8,000x faster than the deprecated vLLM pipeline).

```
ExtractResultHandler (extraction phase)
  │
  ├── GLiNER extracts entities from chunk
  │
  ├── Send entity pairs + context to Relex API (:8004)
  │     └── Single encoder forward pass
  │         returns {entities: [...], relations: [{head, tail, relation, score}]}
  │
  ├── dispatcher._merge_relationships()
  │     ├── Pattern-based relationships (27 rules, relationship_inference.py)
  │     ├── Relex typed relationships (34 zero-shot types → 13 FalkorDB edge types)
  │     └── Conflict resolution by confidence score
  │
  └── FalkorDB MERGE write
        └── properties: source:gliner_relex | source:pattern, confidence
```

### Relationship types classified

34 zero-shot Relex relations mapped to 13 FalkorDB edge types:

| FalkorDB Type | Relex Labels | Example |
|--------------|-------------|---------|
| WORKS_FOR | works for, employed by, CEO of | Satya Nadella → Microsoft |
| FOUNDED | founded by, founded, founder of | Elon Musk → Tesla |
| LOCATED_IN | located in, headquartered in, based in | Microsoft → Redmond |
| PART_OF | part of, subsidiary of, member of | iPhone → Apple |
| ACQUIRED | acquired by, acquired | Meta → Instagram |
| INVESTED_IN | invested in, funded by | Microsoft → OpenAI |
| COMPETITOR | competitor of, rival of | Coca-Cola → Pepsi |
| COLLABORATES_WITH | partnered with, collaborates with | Joint ventures |
| PRODUCES | manufactures, produces | TSMC → NVIDIA |
| DEVELOPS | develops | R&D relationships |
| OWNS | owns | Parent-subsidiary |
| REGULATED_BY | regulated by | Meta → EU |
| ANNOUNCED | announced, launched, released | Product launches |

Fallback: unrecognized types → `RELATED_TO`. Direct mapping in `oracle/enrichment/relex_enricher.py` → `RELATION_LABEL_MAP`.

### Configuration

| Env Var | Default | Purpose |
|---------|---------|---------|
| `ORACLE_RELEX_URL` | `http://localhost:8004` | Relex API endpoint |
| `ORACLE_RELEX_ENTITY_THRESHOLD` | `0.3` | Minimum entity confidence |
| `ORACLE_RELEX_RELATION_THRESHOLD` | `0.5` | Minimum relation confidence |

### Deprecated: post-hoc enrichment (STREAM_ENRICHMENT)

The old post-hoc pipeline (NATS `oracle.tasks.enrichment.graph` stream, `graph_enrichment` worker capability, separate `GraphResultHandler` enrichment pass with FalkorDB target selection queries) is **deprecated** and gated behind `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`. Do not use in new deployments — all relationship extraction now happens inline.

### Testing

```bash
python tests/test_relex_enrichment.py                   # Full suite (health, accuracy, throughput, no-hallucination)
python tests/test_vllm_enrichment.py --smoke             # Legacy vLLM test (only with ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1)
```

See [docs/ENRICHMENT_PIPELINE.md](docs/ENRICHMENT_PIPELINE.md) for full enrichment documentation.

## Corpus Profiles

Named profiles configure entity types, chunk sizes, and relationship rules per dataset. Defined in `oracle/profiles.py`:

| Profile | Entity types | Description |
|---------|-------------|-------------|
| `epstein_files` | Person, Organization, Location, Date, Event, Money, Law | Financial crimes investigation corpus |
| `bible_kjv` | Person, Location, Date, Event | Historical/religious text with different chunking |
| `default` | Person, Organization, Location, Date, Event | General-purpose profile |

---

## Component details

### PostgreSQL — persistent state

Stores LangGraph checkpoints and ingestion ledgers. Your investigations survive restarts because of this.

| Data | Storage |
|------|---------|
| Investigation state | `checkpoints` table (via AsyncPostgresSaver) |
| Ingestion ledger | `ingestion_ledger` + `ledger_stage_status` + `ledger_retry_queue` tables |
| Worker registry | `workers` table |

### NATS JetStream — message backbone

Self-healing, at-least-once delivery. If a worker crashes mid-task, the task stays in the stream and another worker will pick it up. 6 primary streams + 7 DLQ companion streams.

| Stream | Purpose | Max Messages | Max Msg Size |
|--------|---------|-------------|--------------|
| `ORACLE_INGESTION` | Document ingestion pipeline | 500K | 2MB |
| `ORACLE_EXTRACTION` | Entity extraction tasks | 500K | 2MB |
| `ORACLE_EMBEDDING` | Embedding generation tasks | 500K | 2MB |
| `ORACLE_GRAPH_WRITES` | Graph write operations | 500K | 2MB |
| `ORACLE_RESULTS` | Task results | 1M | 10MB |
| `ORACLE_EXTRACTION_RESULTS` | Extraction results | 1M | 10MB |

Each stream has an `_DLQ` companion for messages exceeding `max_deliver` (interest-based retention, 90 days).

### FalkorDB — knowledge graph

Redis-based graph database with Cypher query support. Stores typed entities, documents, chunks, claims, investigations, and the relationships between them. Powering graph traversal during investigations and the Command Center graph visualization.

**Node labels are multi-label** (`:Entity:Person`, `:Entity:Organization`, etc.) enabling type-specific queries with Cypher `FOREACH`/`CASE` patterns.

**All writes are MERGE-based** for idempotency — re-running ingestion produces the same graph.

### Qdrant — vector store

Holds chunk embeddings for semantic search. Hybrid sparse/dense queries used during investigation recall. Embedding point IDs are deterministic UUID5 from chunk_id for idempotency.

### LiteLLM — model gateway

Routes LLM requests across Groq, Gemini, OpenRouter, and local Ollama. Handles retries, rate limiting, and failover. The worker does not know which provider is answering — it just sends requests to LiteLLM.

### Worker — capability-based execution

Python process in Docker. Registers with NATS, pulls tasks matching its capabilities, executes, and reports back. Supports per-capability routing:
- `parsing` — Document parsing
- `extraction` — GLiNER entity extraction + inline Relex relation extraction
- `embedding` — TEI embedding generation
- `graph-writer` — Graph write operations

### Command Center — observability and control

FastAPI backend (`:8010`) + Vite/React frontend. Provides:

- **System Dashboard** — live CPU, memory, GPU, disk metrics via WebSocket
- **Ingestion Pipeline** — document ledger, per-stage throughput, bottleneck analysis
- **Knowledge Graph** — interactive WebGL visualization with LOD, filters, search
- **Worker Pool** — worker health, capabilities, task distribution, topology heatmap
- **LLM Routing** — provider status, model metrics, cost tracking
- **Investigations** — hypothesis board, evidence viewer, agent activity feed
- **Analytics** — historical trends (60s ring-buffer snapshots)

---

## Scalability model

| Bottleneck | Scale strategy |
|------------|---------------|
| Ingestion throughput | Add CPU workers, scale TEI GPU if embedding heavy |
| Entity extraction | Add GPU workers with `extraction` capability |
| Graph query | FalkorDB scales vertically (in-memory); shard by graph name for horizontal |
| Graph visualization | Pre-computed layout + WebGL rendering handles 100K+ nodes |
| LLM rate limits | LiteLLM rotates providers, add more provider keys |
| GPU memory | Separate TEI and GLiNER onto different GPU nodes |

---

## Security model

- All inter-service traffic happens inside a Docker bridge network (`oracle-swarm`).
- Services bind to `127.0.0.1` externally — nothing is exposed outside the host unless you explicitly change it.
- Secrets live in `.env` and are injected at container start. Never hardcoded.
- The NATS token is shared; in a production deployment, move to per-client credentials.

---

## Documentation map

| Document | Purpose |
|----------|---------|
| [README.md](README.md) | Project overview, quick start, verified commands |
| [INSTALL.md](INSTALL.md) | Full bring-up runbook |
| [DEVELOPMENT.md](DEVELOPMENT.md) | Local development workflow |
| [ENV_REFERENCE.md](ENV_REFERENCE.md) | Every environment variable |
| [WORKER_GUIDE.md](WORKER_GUIDE.md) | Multi-node worker deployment |
| [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md) | Honest audit of production gaps |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common failures and fixes |
| [docs/DECISION_LOG.md](docs/DECISION_LOG.md) | Architectural decision records |
| [docs/COMMAND_CENTER_PRODUCT_SPEC.md](docs/COMMAND_CENTER_PRODUCT_SPEC.md) | Command Center vision and design |
| [docs/ENGINEERING_DEFINITION_OF_DONE.md](docs/ENGINEERING_DEFINITION_OF_DONE.md) | Completion criteria |
| [docs/ENRICHMENT_PIPELINE.md](docs/ENRICHMENT_PIPELINE.md) | Graph enrichment pipeline (encoder-based, GLiNER-Relex) |
| [monitoring/README.md](monitoring/README.md) | Prometheus + Grafana stack |

---

*Last updated: 2026-05-31*
