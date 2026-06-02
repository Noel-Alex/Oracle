# ORACLE E2E Validation Report (LiteLLM Excluded)

**Timestamp:** 2026-06-03 03:23:58  

**Total elapsed:** 1.0s  

**Overall:** PASS  


---

## 1. Passed Components

- **[PASS]** `docker_compose_services`
    - containers: `11`
    - containers_running: `11`
- **[PASS]** `postgresql`
    - status: `healthy`
- **[PASS]** `qdrant`
- **[PASS]** `nats_jetstream`
    - auth: `token-based (publish test skipped to avoid retry loops)`
- **[PASS]** `configuration_loading`
    - config_class: `OracleConfig`
- **[PASS]** `file_discovery`
    - files_discovered: `3`
- **[PASS]** `document_parsing`
    - parsing_time_ms: `0.51`
- **[PASS]** `semantic_chunking`
    - chunks_created: `1`
    - chunking_time_ms: `1.12`
- **[PASS]** `entity_extraction`
    - entities_extracted: `4`
    - extraction_time_ms: `24.42`
- **[PASS]** `relex_inline_scoring`
    - label_map_size: `34`
    - edge_types: `23`
    - merger_valid: `True`
- **[PASS]** `embedding_and_vector_store`
    - embedded_count: `2`
    - embedding_time_ms: `51.18`
- **[PASS]** `smoke_parser_throughput`
    - files: `3`
    - chars_per_sec: `1123206.7`
- **[PASS]** `smoke_chunker_throughput`
    - chunks: `6`
    - chars_per_sec: `1323114.7`
- **[PASS]** `smoke_entity_throughput`
    - chunks: `20`
    - entities: `4`
- **[PASS]** `smoke_embedding_throughput`
    - chunks: `50`
    - chunks_per_sec: `438.4`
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

- files_parsed: `3`
- total_chars: `1227`
- elapsed_seconds: `0.001`
- chars_per_second: `1123206.7`
### chunker

- chunks_created: `6`
- text_length_chars: `18900`
- elapsed_seconds: `0.014`
- chars_per_second: `1323114.7`
### entity_extraction

- chunks_processed: `20`
- entities_extracted: `4`
- elapsed_seconds: `0.045`
- chunks_per_second: `444.5`
### embedding

- chunks_embedded: `50`
- elapsed_seconds: `0.114`
- chunks_per_second: `438.4`
### qdrant_detailed

- collection_created: `True`
- vectors_written: `10`
- search_returned: `3`
- scroll_returned: `5`

## 5. Follow-up Tasks

- [ ] Re-run with LiteLLM enabled once model-router is fully implemented.