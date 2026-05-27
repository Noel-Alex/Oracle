# ORACLE E2E Validation Report (LiteLLM Excluded)

**Timestamp:** 2026-05-27 13:49:57

**Total elapsed:** 0.8s

**Overall:** FAIL


---

## 1. Passed Components

- **[PASS]** `docker_compose_services`
    - containers: `8`
    - containers_running: `8`
- **[PASS]** `postgresql`
    - status: `healthy`
- **[PASS]** `qdrant`
- **[PASS]** `nats_jetstream`
    - auth: `token-based (publish test skipped to avoid retry loops)`
- **[PASS]** `configuration_loading`
    - config_class: `OracleConfig`
- **[PASS]** `file_discovery`
    - files_discovered: `25`
- **[PASS]** `document_parsing`
    - parsing_time_ms: `0.86`
- **[PASS]** `semantic_chunking`
    - chunks_created: `0`
    - chunking_time_ms: `0.52`
- **[PASS]** `entity_extraction`
    - entities_extracted: `0`
    - extraction_time_ms: `9.07`
- **[PASS]** `embedding_and_vector_store`
    - embedded_count: `2`
    - embedding_time_ms: `74.97`
- **[PASS]** `smoke_parser_throughput`
    - files: `5`
    - chars_per_sec: `201320622.2`
- **[PASS]** `smoke_chunker_throughput`
    - chunks: `1`
    - chars_per_sec: `13261966.7`
- **[PASS]** `smoke_entity_throughput`
    - chunks: `20`
    - entities: `0`
- **[PASS]** `smoke_embedding_throughput`
    - chunks: `50`
    - chunks_per_sec: `465.7`

## 2. Skipped LiteLLM Components

- **[SKIP]** `litellm_gateway` — skipped because ORACLE_E2E_SKIP_LITELLM=1
- **[SKIP]** `litellm_model_routing` — skipped because ORACLE_E2E_SKIP_LITELLM=1
- **[SKIP]** `litellm_fallback_chain` — skipped because ORACLE_E2E_SKIP_LITELLM=1

## 3. Failed Non-LiteLLM Components

- **[FAIL]** `qdrant_detailed` — Unexpected Response: 500 (Internal Server Error)
Raw response content:
b'{"status":{"error":"Service internal error: RocksDB open error: IO error: DB::Open() failed --- Unable to persist Options file: IO error: Unable to persist options.: IO error: While closing file af ...'

## 4. Bottlenecks / Throughput

### parser

- files_parsed: `5`
- total_chars: `5178210`
- elapsed_seconds: `0.026`
- chars_per_second: `201320622.2`
### chunker

- chunks_created: `1`
- text_length_chars: `18900`
- elapsed_seconds: `0.001`
- chars_per_second: `13261966.7`
### entity_extraction

- chunks_processed: `20`
- entities_extracted: `0`
- elapsed_seconds: `0.024`
- chunks_per_second: `842.7`
### embedding

- chunks_embedded: `50`
- elapsed_seconds: `0.107`
- chunks_per_second: `465.7`

## 5. Follow-up Tasks

- [ ] Re-run with LiteLLM enabled once model-router is fully implemented.
- [ ] Fix the above non-LiteLLM failures before next phase.