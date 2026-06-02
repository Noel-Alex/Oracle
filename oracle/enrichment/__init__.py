"""
ORACLE Graph Enrichment package (DEPRECATED — kept for backward compat).

Relex relation scoring now runs INLINE in ExtractResultHandler during the
extraction phase (see oracle/ingestion/relex_inline.py). No separate enrichment
worker or NATS stream is needed.

This package is retained for backward compatibility only:
- relex_enricher.py: RELATION_LABEL_MAP + helper functions used by relex_inline.py
- graph_enricher_vllm_deprecated.py: Legacy vLLM autorgressive pipeline
  (gated behind ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1)

The post-hoc enrichment flow (GraphResultHandler → NATS → worker → Relex API)
is replaced by inline scoring during extract phase:
  ExtractResultHandler → pattern inference + Relex API → _merge_relationships()
  → inferred_relationships payload → GraphWorker → _merge_typed_relations()
"""

from oracle.enrichment.relex_enricher import RelexEnrichmentWorker, RelexEnrichmentConfig
from oracle.enrichment.graph_enricher_vllm_deprecated import (
    GraphEnrichmentWorker,
    EnrichmentConfig,
)

__all__ = [
    "RelexEnrichmentWorker",
    "RelexEnrichmentConfig",
    "GraphEnrichmentWorker",
    "EnrichmentConfig",
]
