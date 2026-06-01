# ORACLE Architecture Overview

> How ORACLE fits together: services, data flow, and how things scale.

---

## The 30-second view

ORACLE is a research agent built on a distributed, multi-service stack. It ingests documents, builds a knowledge graph, and runs autonomous investigations. Under the hood it is seven Docker services — plus GPU-accelerated inference — talking through a NATS JetStream message bus.

---

## Services and roles

```
┌──────────────────────────────────────────────────────────┐
│                     ORACLE Controller                    │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐                │
│  │ Postgres │  │  NATS    │  │   Neo4j  │                │
│  │ (checkpt)│  │(JetStream│  │(kn graph)│                │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘                │
│       │             │            │                       │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐                │
│  │ LiteLLM  │  │  Qdrant  │  │  Worker  │                │
│  │(routing) │  │(vectors) │  │(tasks)   │                │
│  └──────────┘  └──────────┘  └──────────┘                │
│                                                          │
│  ┌──────────────────────────────────────────┐            │
│  │  GPU Node (optional)                     │            │
│  │  ┌─────────────────┐  ┌─────────────────┐│            │
│  │  │  tei-emb        │  │  gliner         ││            │
│  │  │ (embeddings)    │  │ (N.E.R.)        ││            │
│  │  └─────────────────┘  └─────────────────┘│            │
│  └──────────────────────────────────────────┘            │
└──────────────────────────────────────────────────────────┘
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
└────────┬────────┘
         │
   ┌─────┴──────┐
   │            │
   ▼            ▼
Qdrant      Neo4j
(vectors)  (entities,
          relationships)
```

1. **Worker fetches task** from NATS JetStream.
2. **Parse** the document into text chunks.
3. **Embed** chunks via TEI (HuggingFace Text Embeddings Inference) running on GPU.
4. **Extract** named entities via GLiNER2, also on GPU.
5. **Store** vectors in Qdrant, entities and relationships in Neo4j.

---

## Component details

### PostgreSQL — persistent state

Stores LangGraph checkpoints and investigation ledgers. Your investigations survive restarts because of this.

| Data | Storage |
|------|---------|
| Investigation state | `checkpoints` table |
| Task ledger | `ingestion_tasks` table |
| Worker registry | `workers` table |

### NATS JetStream — message backbone

Self-healing, at-least-once delivery. If a worker crashes mid-task, the task stays in the stream and another worker will pick it up.

| Stream | Purpose |
|--------|---------|
| `ORACLE_INGESTION` | Document ingestion pipeline |
| `ORACLE_WORKERS` | Worker task dispatch |
| `ORACLE_AGENT` | Agent task dispatch |

### Neo4j — knowledge graph

Stores entities, documents, claims, and the relationships between them. Cypher queries power investigation graph traversal.

### Qdrant — vector store

Holds chunk embeddings for semantic search. Hybrid sparse/dense queries used during investigation recall.

### LiteLLM — model gateway

Routes LLM requests across Groq, Gemini, OpenRouter, and local Ollama. Handles retries, rate limiting, and failover. The worker does not know which provider is answering — it just sends requests to LiteLLM.

### Worker — capability-based execution

Python process in Docker. Registers with NATS, pulls tasks matching its capabilities, executes, and reports back.

---

## Scalability model

| Bottleneck | Scale strategy |
|------------|---------------|
| Ingestion throughput | Add CPU workers, scale TEI GPU if embedding heavy |
| Entity extraction | Add GPU workers with `extraction` capability |
| Graph query | Neo4j read replicas (Enterprise), or shard by subgraph |
| LLM rate limits | LiteLLM rotates providers, add more provider keys |
| GPU memory | Separate TEI and GLiNER onto different GPU nodes |

---

## Security model

- All inter-service traffic happens inside a Docker bridge network (`oracle-swarm`).
- Services bind to `127.0.0.1` externally — nothing is exposed outside the host unless you explicitly change it.
- Secrets live in `.env` and are injected at container start. Never hardcoded.
- The NATS token is shared; in a production deployment, move to per-client credentials.

---

*Last updated: 2026-05-17*
