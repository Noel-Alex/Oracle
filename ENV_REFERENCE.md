# ORACLE Environment Variable Reference

Every variable ORACLE reads, what it does, and what values are accepted.

---

## Formatting

- **Required** — you must set it or the system will not start.
- **Optional** — has a sensible default.
- **Secret** — never commit to version control.

---

## Database and messaging

### `POSTGRES_USER`
- **Required.** PostgreSQL user for the application and LangGraph checkpoints.
- **Default:** `oracle`
- **Example:** `oracle`

### `POSTGRES_PASSWORD`
- **Required (secret).** PostgreSQL password.
- **Example:** `oracle_pass_2026`

### `POSTGRES_DB`
- **Optional.** Name of the database to create.
- **Default:** `oracle`

### `NATS_AUTH_TOKEN`
- **Required (secret).** Shared secret for NATS client authentication.
- **Example:** `nats_auth_oracle`

---

## LLM and model serving

### `GROQ_API_KEY`
- **Optional.** API key for Groq provider (reads from `os.environ/OPENROUTER_API_KEY` in the LiteLLM config).
- **Example:** `gsk_...`

### `GOOGLE_API_KEY`
- **Optional.** API key for Gemini provider.
- **Example:** `AIza...`

### `OPENROUTER_API_KEY`
- **Optional (free tier available).** API key for OpenRouter provider (recommended).
- **Example:** `sk-or-v1-...`

### `OPENAI_API_KEY`
- **Optional.** For Ollama or local vLLM providers.
- **Example:** `ollama` (Ollama does not need a real key)

### `ORACLE_RELEX_URL`
- **Optional.** URL for the GLiNER-Relex inline relation extraction service. Relex is called during the extraction phase (ExtractResultHandler) to extract typed relationships between entities detected by GLiNER. These relationships are merged with pattern-based relationships before writing to FalkorDB.
- **Default:** `http://localhost:8004`
- **Docker:** `http://relex:8004` (service name on oracle-swarm network)

### `ORACLE_RELEX_ENTITY_THRESHOLD`
- **Optional.** Minimum confidence score for Relex to accept an entity span. Entities below this threshold are discarded.
- **Default:** `0.3`
- **Range:** `0.0` – `1.0`

### `ORACLE_RELEX_RELATION_THRESHOLD`
- **Optional.** Minimum confidence score for Relex to accept a relation between two entities. Relations below this threshold are discarded before merging with pattern relationships.
- **Default:** `0.5`
- **Range:** `0.0` – `1.0`

### `ORACLE_COREF_URL`
- **Optional.** URL for the F-COREF pronoun resolution service.
- **Default:** `http://localhost:8003`
- **Docker:** `http://coref:8003` (service name on oracle-swarm network)

### `ORACLE_ENRICHMENT_BACKEND`
- **Optional (deprecated).** Which enrichment backend to use. This only takes effect when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1` is set (post-hoc enrichment pipeline). The inline Relex path ignores this variable — it always uses the Relex encoder backend.
- **Default:** `relex`
- **Allowed:** `relex` (GLiNER-Relex encoder-based), `vllm` (deprecated MiniCPM5-1B autoregressive)

### `LITELLM_MASTER_KEY`
- **Required (secret).** Generate with `openssl rand -hex 32`.
- **Example:** `a1b2c3d4...`

### `LITELLM_LOG`
- **Optional.** Verbosity of the LiteLLM proxy logger.
- **Default:** `ERROR`
- **Allowed:** `DEBUG`, `INFO`, `WARN`, `ERROR`

### `OLLAMA_API_BASE`
- **Optional.** URL of your local Ollama instance when running outside Docker.
- **Example:** `http://host.docker.internal:11434/v1`

---

## FalkorDB

FalkorDB is the active graph database. It is Redis-based with Cypher query support.

### `FALKORDB_HOST`
- **Optional.** FalkorDB server hostname.
- **Default:** `localhost`
- **Example:** `192.168.1.100`

### `FALKORDB_PORT`
- **Optional.** FalkorDB server port.
- **Default:** `17379`

### `FALKORDB_PASSWORD`
- **Optional (secret).** FalkorDB password (if authentication is enabled).
- **Default:** (empty — no password)

### `FALKORDB_GRAPH_NAME`
- **Optional.** Name of the graph database within FalkorDB.
- **Default:** `oracle`

## Neo4j (legacy / optional fallback)

Neo4j is no longer the default graph database. It remains supported as an optional fallback for existing deployments.

### `NEO4J_PASSWORD`
- **Optional (secret).** Password for Neo4j `neo4j` user.
- **Example:** `neo4j_oracle_commit`
- **Note:** The username is hardcoded to `neo4j`. Only used if FalkorDB is unavailable.

---

## Qdrant

### `QDRANT_API_KEY`
- **Optional.** API key for Qdrant authentication.
- **Example:** `oracle_qdrant_key_2026`

### `QDRANT_URL`
- **Optional.** Full Qdrant endpoint (internal use in the worker).
- **Default:** `http://qdrant:6333`

---

## External inference services

### `TEI_EMBEDDINGS_URL`
- **Optional.** URL for the HuggingFace Text Embeddings Inference (TEI) service.
- **Default:** `http://tei-emb:80`

### `GLINER_URL`
- **Optional.** URL for the GLiNER2 entity extraction service.
- **Default:** `http://oracle-gliner:8001`

### `VLLM_URL`
- **Optional (deprecated).** URL for the vLLM OpenAI-compatible API endpoint hosting MiniCPM5-1B. Only used when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1` is set AND `ORACLE_ENRICHMENT_BACKEND=vllm`. The vLLM pipeline is superseded by inline GLiNER-Relex (317 rel/sec vs ~0.04 pairs/sec). Do not use in new deployments.
- **Default:** `http://localhost:8002/v1`
- **Docker:** `http://vllm:8002/v1` (service name on oracle-swarm network)
- **Example:** `http://localhost:8002/v1`

---

## Worker configuration

### `ORACLE_WORKER_ID`
- **Optional.** Unique identifier for the worker in the NATS pool.
- **Default:** `worker-1`

### `ORACLE_CAPABILITIES`
- **Optional.** Comma-separated list of what this worker can do.
- **Default:** `extraction,embedding,parsing`
- **Allowed:** `parsing`, `embedding`, `extraction`, `graph_writes`, `reporting`, `gpu_extraction`
- **Deprecated:** `graph_enrichment` — only honored when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1`. Relation extraction now runs inline during the extraction phase; a separate enrichment worker is no longer needed.
- **Example:** `parsing,embedding,extraction,graph_writes,reporting`

### `ORACLE_NATS_URL`
- **Optional.** NATS connection string. On non-Docker, set to the controller IP.
- **Default:** `nats://nats:4222`
- **Example:** `nats://192.168.1.100:4222`

### `ORACLE_QDRANT_URL`
- **Optional.** Qdrant endpoint for embedding uploads.
- **Default:** `http://qdrant:6333`

### `ORACLE_TEI_URL`
- **Optional.** TEI endpoint for embedding generation.
- **Default:** `http://tei-emb:80`

### `ORACLE_HEALTH_PORT`
- **Optional.** Port for the worker's health HTTP server.
- **Default:** `8080`

### `LITELLM_URL`
- **Optional.** LiteLLM proxy for model routing.
- **Default:** `http://litellm:4000`

### `NEO4J_URI`
- **Optional.** Neo4j Bolt connection (internal worker use).
- **Default:** `bolt://neo4j:7687`

### `POSTGRES_DSN`
- **Optional.** PostgreSQL connection string (internal worker use).
- **Default:** `postgresql://oracle:***@postgres:5432/oracle`

### `ORACLE_LITELLM_URL`
- **Optional.** Override for LiteLLM when running outside Docker.
- **Default:** `http://localhost:4000`

### `ORACLE_LITELLM_MAX_RETRIES`
- **Optional.** Number of retries for failed LiteLLM requests.
- **Default:** `3`

### `ORACLE_LITELLM_RETRY_DELAY`
- **Optional.** Seconds between retries (exponential backoff).
- **Default:** `2.0`

---

## Complete example `.env`

```bash
# --- Required secrets ---
POSTGRES_PASSWORD=oracle_pass_2026
NATS_AUTH_TOKEN=nats_auth_oracle
LITELLM_MASTER_KEY=sk-oracle-litellm-key-abc123
NEO4J_PASSWORD=neo4j_oracle_commit
QDRANT_API_KEY=oracle_qdrant_key_2026

# --- LLM providers ---
OPENROUTER_API_KEY=sk-or-v1-xxxxxxxxxxxxxxxxxxxxxxxx

# --- Worker config ---
ORACLE_WORKER_ID=worker-1
ORACLE_CAPABILITIES=parsing,embedding,extraction

# --- Optional overrides ---
# ORACLE_NATS_URL=nats://192.168.1.100:4222
# ORACLE_RELEX_URL=http://localhost:8004
# ORACLE_RELEX_ENTITY_THRESHOLD=0.3
# ORACLE_RELEX_RELATION_THRESHOLD=0.5
# ORACLE_COREF_URL=http://localhost:8003
# OLLAMA_API_BASE=http://host.docker.internal:11434/v1

# --- Deprecated (post-hoc enrichment, requires ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1) ---
# ORACLE_ENRICHMENT_BACKEND=relex
# VLLM_URL=http://localhost:8002/v1
```

---

## Quick command to generate a secure config

```bash
generate_env() {
  cat <<EOF
POSTGRES_PASSWORD=$(openssl rand -hex 16)
NATS_AUTH_TOKEN=$(openssl rand -hex 16)
LITELLM_MASTER_KEY=$(openssl rand -hex 32)
NEO4J_PASSWORD=$(openssl rand -hex 16)
QDRANT_API_KEY=$(openssl rand -hex 16)
OPENROUTER_API_KEY=sk-or-v1-YOUR_KEY_HERE
ORACLE_WORKER_ID=worker-1
ORACLE_CAPABILITIES=parsing,embedding,extraction
ORACLE_RELEX_URL=http://localhost:8004
ORACLE_COREF_URL=http://localhost:8003
EOF
}

generate_env > .env
```

---

*Last updated: 2026-05-31*
