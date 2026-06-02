"""
Inline Relex relation scoring — runs during extraction stage, not post-hoc.

Replaces the separate enrichment NATS task with direct Relex API calls
during ExtractResultHandler processing. No FalkorDB queries, no target
selection — pure: entities+text in → scored relationships out.

Uses GLiNER-Relex for joint NER+RE in a single encoder forward pass.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Dict, List

import httpx

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Relex relation labels → FalkorDB edge type mapping
# (replicated from oracle.enrichment.relex_enricher for zero-dep inline use)
# ---------------------------------------------------------------------------

RELATION_LABEL_MAP: Dict[str, str] = {
    "works for": "WORKS_FOR",
    "employed by": "WORKS_FOR",
    "CEO of": "CEO_OF",
    "CEO": "CEO_OF",
    "president of": "PRESIDENT_OF",
    "director of": "DIRECTOR_OF",
    "founded by": "FOUNDED_BY",
    "founded": "FOUNDED",
    "founder of": "FOUNDED",
    "headquartered in": "LOCATED_IN",
    "located in": "LOCATED_IN",
    "based in": "LOCATED_IN",
    "acquired by": "ACQUIRED_BY",
    "acquired": "ACQUIRED",
    "subsidiary of": "PART_OF",
    "part of": "PART_OF",
    "member of": "PART_OF",
    "merged with": "MERGED_WITH",
    "invested in": "INVESTED_IN",
    "funded by": "INVESTED_IN",
    "partnered with": "COLLABORATES_WITH",
    "collaborates with": "COLLABORATES_WITH",
    "manufactures": "PRODUCES",
    "produces": "PRODUCES",
    "develops": "DEVELOPS",
    "owns": "OWNS",
    "regulated by": "REGULATED_BY",
    "fined by": "FINED_BY",
    "sued by": "SUED_BY",
    "announced": "ANNOUNCED",
    "launched": "LAUNCHED",
    "released": "RELEASED",
    "competitor of": "COMPETITOR",
    "rival of": "COMPETITOR",
}

# Entity labels for Relex NER (subset of supported types)
DEFAULT_ENTITY_LABELS = [
    "person", "organization", "location", "event", "date",
    "money", "product", "facility", "norp", "gpe",
    "law", "ordinal", "percent",
]

# Default zero-shot relation labels
DEFAULT_RELATION_LABELS = list(RELATION_LABEL_MAP.keys())

# Fallback edge type for unrecognized relations
FALLBACK_EDGE_TYPE = "RELATED_TO"


def _normalize(name: str) -> str:
    """Normalize entity name for fuzzy matching."""
    return name.strip().rstrip('.').lower()


def _map_edge_type(relex_label: str) -> str:
    """Map a Relex relation label to a FalkorDB edge type."""
    return RELATION_LABEL_MAP.get(relex_label, FALLBACK_EDGE_TYPE)


async def score_relations_inline(
    entities: List[Dict[str, Any]],
    chunk_texts: Dict[str, str],
    relation_labels: List[str] | None = None,
    entity_labels: List[str] | None = None,
    entity_threshold: float | None = None,
    relation_threshold: float | None = None,
    batch_size: int = 8,
    relex_url: str | None = None,
) -> List[Dict[str, Any]]:
    """Score relationships between co-occurring entities using Relex API.

    Groups entities by chunk, sends chunk texts to Relex for joint NER+RE,
    matches Relex relations back to entity pairs, returns scored relationships
    compatible with _merge_typed_relations().

    Args:
        entities: List of entity dicts with at least 'name'/'text' and 'chunk_id'.
        chunk_texts: chunk_id → text mapping.
        relation_labels: Zero-shot relation labels (defaults to all 34 labels).
        entity_labels: Entity type labels for Relex NER.
        entity_threshold: Confidence floor for extracted entities.
        relation_threshold: Confidence floor for scored relations.
        batch_size: Texts per Relex API call.
        relex_url: URL of the Relex REST API.

    Returns:
        List of relationship dicts:
        {source_entity_id, target_entity_id, relationship_type, confidence,
         method="gliner_relex", evidence, raw_relation, direction}
    """
    if not entities or not chunk_texts:
        return []

    relex_url = relex_url or os.getenv("ORACLE_RELEX_URL", "http://localhost:8004")

    # Fast-fail: empty URL or explicitly disabled — skip all network I/O
    if not relex_url or not relex_url.strip():
        return []

    _disable = os.environ.get("ORACLE_DISABLE_RELEX", "0")
    if _disable == "1":
        logger.info("relex_inline_disabled — skipping inline relation scoring")
        return []

    # Quick availability pre-check (1s connect timeout) before batch processing
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=1.0, read=1.0, write=1.0, pool=1.0),
        ) as client:
            resp = await client.get(f"{relex_url}/health")
            if resp.status_code != 200:
                logger.debug("relex_inline_unhealthy status=%d", resp.status_code)
                return []
    except Exception:
        logger.debug("relex_inline_unavailable — skipping inline scoring")
        return []
    entity_threshold = entity_threshold or float(
        os.getenv("ORACLE_RELEX_ENTITY_THRESHOLD", "0.3")
    )
    relation_threshold = relation_threshold or float(
        os.getenv("ORACLE_RELEX_RELATION_THRESHOLD", "0.5")
    )
    relation_labels = relation_labels or DEFAULT_RELATION_LABELS
    entity_labels = entity_labels or DEFAULT_ENTITY_LABELS

    # Build entity name to entity_id mapping for all entities
    name_to_ids: Dict[str, List[str]] = {}
    for e in entities:
        eid = e.get("canonical_id") or e.get("entity_id", "")
        name = e.get("name", e.get("text", ""))
        if not eid or not name:
            continue
        norm = _normalize(name)
        if norm:
            name_to_ids.setdefault(norm, []).append(eid)

    # Group entities by chunk_id, build text list
    entities_by_chunk: Dict[str, List[Dict]] = {}
    for e in entities:
        cid = e.get("chunk_id", "")
        if cid and cid in chunk_texts:
            entities_by_chunk.setdefault(cid, []).append(e)

    if not entities_by_chunk:
        logger.debug("relex_inline_no_chunks entity_count=%d", len(entities))
        return []

    # Build ordered (text, chunk_entities) pairs
    chunk_items = [
        (cid, chunk_texts[cid], ch_entities)
        for cid, ch_entities in entities_by_chunk.items()
        if len(ch_entities) >= 2  # need at least 2 entities for a relation
    ]

    if not chunk_items:
        return []

    all_scored: List[Dict[str, Any]] = []

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(connect=3.0, read=30.0, write=10.0, pool=3.0),
        limits=httpx.Limits(max_connections=8, max_keepalive_connections=4),
    ) as http:
        for i in range(0, len(chunk_items), batch_size):
            batch = chunk_items[i:i + batch_size]
            batch_texts = [item[1] for item in batch]

            try:
                resp = await http.post(
                    f"{relex_url}/score_batch",
                    json={
                        "texts": batch_texts,
                        "entity_labels": entity_labels,
                        "relation_labels": relation_labels,
                        "threshold": entity_threshold,
                        "relation_threshold": relation_threshold,
                        "batch_size": len(batch_texts),
                    },
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as exc:
                logger.warning("relex_inline_api_error error=%s batch_size=%d", exc, len(batch_texts))
                continue

            # Match Relex relations back to entity pairs
            for idx, result in enumerate(data.get("results", [])):
                cid, _, ch_entities = batch[idx]
                relex_relations = result.get("relations", [])

                # Build normalized name set for this chunk's entities
                chunk_norm_names: Dict[str, str] = {}
                for e in ch_entities:
                    name = e.get("name", e.get("text", ""))
                    eid = e.get("canonical_id") or e.get("entity_id", "")
                    if name and eid:
                        chunk_norm_names[_normalize(name)] = eid

                for rel in relex_relations:
                    raw_rel = rel.get("relation", "")
                    head_name = _normalize(rel.get("head", {}).get("text", ""))
                    tail_name = _normalize(rel.get("tail", {}).get("text", ""))
                    score = rel.get("score", 0.0)

                    edge_type = _map_edge_type(raw_rel)

                    # Match head/tail to chunk entities
                    head_id = chunk_norm_names.get(head_name, "")
                    tail_id = chunk_norm_names.get(tail_name, "")

                    # Try partial matching
                    if not head_id:
                        for norm, eid in chunk_norm_names.items():
                            if head_name in norm or norm in head_name:
                                head_id = eid
                                break
                    if not tail_id:
                        for norm, eid in chunk_norm_names.items():
                            if tail_name in norm or norm in tail_name:
                                tail_id = eid
                                break

                    if head_id and tail_id and head_id != tail_id:
                        all_scored.append({
                            "source_entity_id": head_id,
                            "target_entity_id": tail_id,
                            "relationship_type": edge_type,
                            "confidence": score,
                            "method": "gliner_relex",
                            "evidence": f"{rel.get('head',{}).get('text','')} --[{raw_rel}]--> {rel.get('tail',{}).get('text','')}",
                            "raw_relation": raw_rel,
                            "direction": "forward",
                            "source_chunk": cid,
                        })

    logger.debug(
        "relex_inline_scored relations=%d entity_count=%d chunk_count=%d",
        len(all_scored), len(entities), len(chunk_items),
    )
    return all_scored
