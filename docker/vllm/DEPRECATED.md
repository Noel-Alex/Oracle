# vLLM MiniCPM5 Graph Enrichment — DEPRECATED

The vLLM MiniCPM5-1B autoregressive graph enrichment pipeline is **deprecated**.

## Why

vLLM MiniCPM5-1B classifies entity relationships one pair at a time via autoregressive generation (~0.04 pairs/sec). GLiNER-Relex performs joint NER+relation extraction in a single encoder forward pass at 317 relations/sec — an ~8,000x speedup.

## Architecture Change

- **Before**: GraphResultHandler → NATS STREAM_ENRICHMENT → graph_enrichment worker → vLLM → FalkorDB
- **After**: Relex runs inline in ExtractResultHandler during extraction phase — no separate NATS stream, no separate worker capability.

## Relex Inline

Relex now runs as part of `oracle/ingestion/relex_inline.py:score_relations_inline()`, called directly from `ExtractResultHandler.handle_result()`. Pattern-inferred + Relex-scored relationships are merged via `_merge_relationships()` and passed to GraphWorker through the `inferred_relationships` payload field.

## When vLLM Still Runs

Only when `ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1` is explicitly set AND `ORACLE_ENRICHMENT_BACKEND=vllm`. Do not use in new deployments.

## Docker Image

The Dockerfile in this directory continues to work for backward compat testing. Start with:

```bash
docker compose --profile deprecated up vllm
```

But do not include in production GPU profiles.
