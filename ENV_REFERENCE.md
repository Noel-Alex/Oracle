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

## Neo4j

### `NEO4J_PASSWORD`
- **Required (secret).** Password for Neo4j `neo4j` user.
- **Example:** `neo4j_oracle_commit`
- **Note:** The username is hardcoded to `neo4j`.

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

---

## Worker configuration

### `ORACLE_WORKER_ID`
- **Optional.** Unique identifier for the worker in the NATS pool.
- **Default:** `worker-1`

### `ORACLE_CAPABILITIES`
- **Optional.** Comma-separated list of what this worker can do.
- **Default:** `extraction,embedding,parsing`
- **Allowed:** `parsing`, `embedding`, `extraction`, `graph_writes`, `reporting`, `gpu_extraction`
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
ORACLE_CAPABILITIES=parsing,embedding,extraction,graph_writes,reporting

# --- Optional overrides ---
# ORACLE_NATS_URL=nats://192.168.1.100:4222
# OLLAMA_API_BASE=http://host.docker.internal:11434/v1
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
EOF
}

generate_env > .env
```

---

*Last updated: 2026-05-17*
