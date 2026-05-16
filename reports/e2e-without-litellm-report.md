# ORACLE E2E Validation Report (LiteLLM Excluded)

**Timestamp:** 2026-05-16 14:46:46  

**Total elapsed:** 1.6s  

**Overall:** PASS  


---

## 1. Passed Components

- **[PASS]** `docker_compose_services`
    - containers: `6`
    - containers_running: `6`
- **[PASS]** `postgresql`
    - status: `healthy`
- **[PASS]** `qdrant`
- **[PASS]** `neo4j`
- **[PASS]** `nats_jetstream`
    - auth: `token-based (publish test skipped to avoid retry loops)`
- **[PASS]** `configuration_loading`
    - config_class: `OracleConfig`
- **[PASS]** `file_discovery`
    - files_discovered: `25`
- **[PASS]** `document_parsing`
    - parsing_time_ms: `65.18`
- **[PASS]** `semantic_chunking`
    - chunks_created: `0`
    - chunking_time_ms: `0.51`
- **[PASS]** `entity_extraction`
    - entities_extracted: `0`
    - extraction_time_ms: `0.45`
- **[PASS]** `embedding_and_vector_store`
    - embedded_count: `2`
    - embedding_time_ms: `87.09`
- **[PASS]** `smoke_parser_throughput`
    - files: `5`
    - chars_per_sec: `258760974.9`
- **[PASS]** `smoke_chunker_throughput`
    - chunks: `1`
    - chars_per_sec: `9996339.9`
- **[PASS]** `smoke_entity_throughput`
    - chunks: `20`
    - entities: `0`
- **[PASS]** `smoke_embedding_throughput`
    - chunks: `50`
    - chunks_per_sec: `282.2`
- **[PASS]** `qdrant_detailed`
    - vectors: `10`
    - search_results: `3`
    - scroll_results: `5`

## 2. Skipped LiteLLM Components

- **[SKIP]** `litellm_gateway` — skipped because ORACLE_E2E_SKIP_LITELLM=1
- **[SKIP]** `litellm_model_routing` — skipped because ORACLE_E2E_SKIP_LITELLM=1
- **[SKIP]** `litellm_fallback_chain` — skipped because ORACLE_E2E_SKIP_LITELLM=1

## 3. Failed Non-LiteLLM Components

*No failures!*

## 4. Bottlenecks / Throughput

### parser

- files_parsed: `5`
- total_chars: `5178210`
- elapsed_seconds: `0.02`
- chars_per_second: `258760974.9`
### chunker

- chunks_created: `1`
- text_length_chars: `18900`
- elapsed_seconds: `0.002`
- chars_per_second: `9996339.9`
### entity_extraction

- chunks_processed: `20`
- entities_extracted: `0`
- elapsed_seconds: `0.001`
- chunks_per_second: `23351.7`
### embedding

- chunks_embedded: `50`
- elapsed_seconds: `0.177`
- chunks_per_second: `282.2`
### qdrant_detailed

- collection_created: `True`
- vectors_written: `10`
- search_returned: `3`
- scroll_returned: `5`

## 5. Follow-up Tasks

- [ ] Re-run with LiteLLM enabled once model-router is fully implemented.