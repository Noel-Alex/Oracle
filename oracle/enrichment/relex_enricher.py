"""
Relex Graph Enrichment Worker — DEPRECATED post-hoc enrichment.

**Relex now runs inline** via oracle/ingestion/relex_inline.py during the
extraction phase. This module is kept for backward compatibility:
- RELATION_LABEL_MAP and _normalize_entity_name() used by relex_inline.py
- RelexEnrichmentWorker and trigger_enrichment_after_graph_writes() are
  deprecated — gated behind ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1

Replaces vLLM autoregressive enrichment with encoder-based joint NER+RE:
- Single forward pass extracts entities AND classifies relations
- Zero-shot relation labels, no prompt engineering or JSON parsing
- ~320 relations/sec vs ~0.04/sec for vLLM (~8,000x throughput)

Deprecated flow (only when ORACLE_ENABLE_DEPRECATED_ENRICHMENT=1):
  1. Query FalkorDB for high-value target entity pairs
  2. Retrieve context snippets for each pair
  3. Send text + labels to Relex REST API on port 8004
  4. Relex jointly extracts entities + relations from context
  5. Match Relex relations back to target pairs
  6. Write enriched edges to FalkorDB with source="gliner_relex"
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

import httpx

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class RelexEnrichmentConfig:
    """Configuration for Relex-based graph enrichment."""

    # Relex REST API endpoint
    relex_url: str = field(
        default_factory=lambda: os.getenv("ORACLE_RELEX_URL", "http://localhost:8004")
    )

    # FalkorDB connection
    falkordb_host: str = field(
        default_factory=lambda: os.getenv("FALKORDB_HOST", "localhost")
    )
    falkordb_port: int = field(
        default_factory=lambda: int(os.getenv("FALKORDB_PORT", "17379"))
    )
    falkordb_password: str = field(
        default_factory=lambda: os.getenv("FALKORDB_PASSWORD", "")
    )
    falkordb_graph: str = field(
        default_factory=lambda: os.getenv("FALKORDB_GRAPH_NAME", "oracle")
    )

    # Target selection
    min_degree: int = 5
    cross_document_only: bool = True
    min_pattern_confidence: float = 0.5

    # Relex inference
    entity_threshold: float = 0.3
    relation_threshold: float = 0.5
    batch_size: int = 8          # Texts per Relex call
    max_context_chars: int = 1024  # Max context snippet length

    # Rate limiting
    max_enrichments_per_run: int = 5000
    concurrent_requests: int = 4

    # Relation labels — zero-shot, Relex scores all
    relation_labels: List[str] = field(default_factory=lambda: [
        "works for", "employed by", "founded by", "founded", "founder of",
        "CEO of", "CEO", "president of", "director of",
        "headquartered in", "located in", "based in",
        "acquired by", "acquired", "subsidiary of", "merged with",
        "invested in", "funded by",
        "partnered with", "collaborates with",
        "manufactures", "produces", "develops", "owns",
        "regulated by", "fined by", "sued by",
        "announced", "launched", "released",
        "part of", "member of",
        "competitor of", "rival of",
    ])


# ---------------------------------------------------------------------------
# Map Relex relation labels → FalkorDB edge types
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


def _normalize_entity_name(name: str) -> str:
    """Normalize entity name for matching."""
    return name.strip().rstrip('.').lower()


# ---------------------------------------------------------------------------
# Relex Enrichment Worker
# ---------------------------------------------------------------------------

class RelexEnrichmentWorker:
    """
    Enriches FalkorDB graph edges using GLiNER-Relex joint NER+RE.

    Queries FalkorDB for target entity pairs, sends context snippets to Relex,
    matches Relex-extracted relations back to target pairs, and writes enriched
    edges to FalkorDB.
    """

    def __init__(self, config: Optional[RelexEnrichmentConfig] = None):
        self.config = config or RelexEnrichmentConfig()
        self._http: Optional[httpx.AsyncClient] = None
        self._falkordb = None
        self._stats: Dict[str, int] = {
            "tasks_received": 0,
            "pairs_processed": 0,
            "relations_scored": 0,
            "edges_written": 0,
            "errors": 0,
        }

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Connect to Relex REST API and FalkorDB."""
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(60.0),
            limits=httpx.Limits(
                max_connections=self.config.concurrent_requests + 2,
                max_keepalive_connections=self.config.concurrent_requests,
            ),
        )

        from oracle.knowledge_graph.adapter import FalkorDBAdapter
        self._falkordb = FalkorDBAdapter(
            host=self.config.falkordb_host,
            port=self.config.falkordb_port,
            password=self.config.falkordb_password,
            graph_name=self.config.falkordb_graph,
        )
        await self._falkordb.connect()
        logger.info(
            "relex_enricher_connected relex=%s falkordb=%s:%d",
            self.config.relex_url,
            self.config.falkordb_host,
            self.config.falkordb_port,
        )

    async def close(self) -> None:
        if self._falkordb:
            try:
                await self._falkordb.close()
            except Exception:
                pass
        if self._http:
            try:
                await self._http.aclose()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Target selection (same queries as vLLM enricher)
    # ------------------------------------------------------------------

    async def find_enrichment_targets(self, limit: int = 500) -> List[Dict[str, Any]]:
        """Query FalkorDB for high-value enrichment target pairs."""
        if self._falkordb is None:
            return []

        targets: List[Dict[str, Any]] = []

        try:
            # Query 1: AMBIGUOUS relationships from pattern engine
            ambiguous_query = (
                "MATCH (a)-[e:RELATES_TO]->(b) "
                "WHERE e.confidence < $min_conf "
                "RETURN a.name, labels(a)[0], b.name, labels(b)[0], e.confidence, "
                "e.source_file, e.chunk_idx "
                "LIMIT $limit"
            )
            ambiguous = await self._falkordb.graph.query(
                ambiguous_query,
                params={"min_conf": self.config.min_pattern_confidence, "limit": limit},
            )
            for row in ambiguous.result_set or []:
                a_name, a_type, b_name, b_type = row[0], row[1], row[2], row[3]
                targets.append({
                    "source": a_name, "target": b_name,
                    "source_type": a_type, "target_type": b_type,
                    "confidence": float(row[4]) if len(row) > 4 else 0.0,
                    "reason": "ambiguous_pattern",
                })

            # Query 2: High-degree entity pairs
            high_deg = await self._falkordb.graph.query(
                "MATCH (a) WHERE a.degree > $min_deg "
                "MATCH (a)-[:RELATES_TO]-(b) WHERE b.degree > $min_deg "
                "AND a.name < b.name "
                "RETURN a.name, labels(a)[0], b.name, labels(b)[0], a.degree, b.degree "
                "LIMIT $limit",
                params={"min_deg": self.config.min_degree, "limit": limit},
            )
            for row in high_deg.result_set or []:
                targets.append({
                    "source": row[0], "target": row[2],
                    "source_type": row[1], "target_type": row[3],
                    "source_degree": int(row[4]) if len(row) > 4 else 0,
                    "target_degree": int(row[5]) if len(row) > 5 else 0,
                    "reason": "high_degree_pair",
                })

            # Query 3: Person↔Organization pairs (high signal)
            person_org = await self._falkordb.graph.query(
                "MATCH (a:person)-[:RELATES_TO]-(b:organization) "
                "RETURN a.name, b.name, a.degree, b.degree "
                "LIMIT $limit",
                params={"limit": limit},
            )
            for row in person_org.result_set or []:
                targets.append({
                    "source": row[0], "target": row[1],
                    "source_type": "person", "target_type": "organization",
                    "source_degree": int(row[2]) if len(row) > 2 else 0,
                    "reason": "person_org",
                })

        except Exception as exc:
            logger.error("relex_target_query_error: %s", exc)

        # Deduplicate by sorted entity pair
        seen: Set[Tuple[str, str]] = set()
        deduped = []
        for t in targets:
            key = tuple(sorted([t["source"], t["target"]]))
            if key not in seen:
                seen.add(key)
                deduped.append(t)

        logger.info("relex_targets found=%d deduped=%d", len(targets), len(deduped))
        return deduped[:self.config.max_enrichments_per_run]

    # ------------------------------------------------------------------
    # Retrieve context for entity pairs
    # ------------------------------------------------------------------

    async def _get_context_for_pairs(
        self, pairs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Retrieve context snippets from FalkorDB for each entity pair.

        Returns pairs with 'context' field populated.
        """
        enriched_pairs = []
        for p in pairs:
            ctx = ""
            try:
                # Find documents containing both entities
                result = await self._falkordb.graph.query(
                    "MATCH (a {name: $a_name})-[r]-(b {name: $b_name}) "
                    "WHERE r.source_file IS NOT NULL "
                    "RETURN r.source_file, r.chunk_text LIMIT 3",
                    params={"a_name": p["source"], "b_name": p["target"]},
                )
                snippets = []
                for row in result.result_set or []:
                    if len(row) > 1 and row[1]:
                        snippets.append(str(row[1])[:self.config.max_context_chars])
                ctx = " ".join(snippets)
            except Exception:
                pass

            p["context"] = ctx
            enriched_pairs.append(p)

        return enriched_pairs

    # ------------------------------------------------------------------
    # Relex classification — single forward pass
    # ------------------------------------------------------------------

    async def score_relations_batch(
        self, pairs_with_context: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Send context snippets to Relex for joint NER+RE scoring.

        Relex extracts entities and relations from each context snippet
        in a single forward pass. We then match relations back to our
        target entity pairs.
        """
        if not self._http:
            return []

        # Group pairs by context text (multiple pairs may share context)
        texts: List[str] = []
        text_to_pairs: Dict[int, List[Dict[str, Any]]] = {}

        for p in pairs_with_context:
            ctx = p.get("context", "")
            if not ctx:
                ctx = f"{p['source']} and {p['target']}"
            # Truncate long contexts
            ctx = ctx[:self.config.max_context_chars]

            # Check if we already have this exact text
            found = False
            for i, existing in enumerate(texts):
                if existing == ctx:
                    text_to_pairs[i].append(p)
                    found = True
                    break
            if not found:
                text_to_pairs[len(texts)] = [p]
                texts.append(ctx)

        if not texts:
            return []

        # Send to Relex in batches
        all_relations: List[Dict[str, Any]] = []
        entity_labels = ["person", "organization", "location", "event", "date",
                         "money", "product", "facility", "norp", "gpe"]

        for i in range(0, len(texts), self.config.batch_size):
            batch_texts = texts[i:i + self.config.batch_size]
            try:
                resp = await self._http.post(
                    f"{self.config.relex_url}/score_batch",
                    json={
                        "texts": batch_texts,
                        "entity_labels": entity_labels,
                        "relation_labels": self.config.relation_labels,
                        "threshold": self.config.entity_threshold,
                        "relation_threshold": self.config.relation_threshold,
                        "batch_size": self.config.batch_size,
                    },
                )
                resp.raise_for_status()
                data = resp.json()

                for j, result in enumerate(data.get("results", [])):
                    ctx_idx = i + j
                    target_pairs = text_to_pairs.get(ctx_idx, [])

                    # Match Relex relations to our target pairs
                    relations = result.get("relations", [])
                    for rel in relations:
                        head_text = _normalize_entity_name(rel["head"]["text"])
                        tail_text = _normalize_entity_name(rel["tail"]["text"])
                        head_type = rel["head"]["label"]
                        tail_type = rel["tail"]["label"]
                        rel_type = rel["relation"]
                        score = rel["score"]

                        # Check if this relation matches any of our target pairs
                        for p in target_pairs:
                            src_norm = _normalize_entity_name(p["source"])
                            tgt_norm = _normalize_entity_name(p["target"])

                            matches = (
                                (head_text in src_norm or src_norm in head_text) and
                                (tail_text in tgt_norm or tgt_norm in tail_text)
                            ) or (
                                (head_text in tgt_norm or tgt_norm in head_text) and
                                (tail_text in src_norm or src_norm in tail_text)
                            )

                            if matches:
                                # Map relation to FalkorDB edge type
                                edge_type = RELATION_LABEL_MAP.get(rel_type, "RELATED_TO")

                                # Determine direction
                                if head_text in src_norm or src_norm in head_text:
                                    direction = "forward"
                                else:
                                    direction = "reverse"

                                all_relations.append({
                                    "source": p["source"],
                                    "target": p["target"],
                                    "source_type": p.get("source_type", "entity"),
                                    "target_type": p.get("target_type", "entity"),
                                    "relationship_type": edge_type,
                                    "raw_relation": rel_type,
                                    "confidence": score,
                                    "direction": direction,
                                    "evidence": f"{head_text} --[{rel_type}]--> {tail_text}",
                                    "reason": p.get("reason", "high_value"),
                                })
                                break  # One match per pair per relation

            except Exception as exc:
                logger.error("relex_request_error batch=%d: %s", i, exc)
                self._stats["errors"] += 1

        self._stats["relations_scored"] += len(all_relations)
        return all_relations

    # ------------------------------------------------------------------
    # Write enriched edges to FalkorDB
    # ------------------------------------------------------------------

    async def write_enriched_edges(
        self, edges: List[Dict[str, Any]]
    ) -> int:
        """Write enriched edges to FalkorDB."""
        if not self._falkordb or not edges:
            return 0

        written = 0
        try:
            edge_data = []
            for e in edges:
                source, target = e["source"], e["target"]
                if not source or not target:
                    continue

                edge_data.append({
                    "source": source,
                    "target": target,
                    "relation": e.get("relationship_type", "RELATED_TO"),
                    "properties": {
                        "confidence": e.get("confidence", 0.5),
                        "evidence": e.get("evidence", ""),
                        "raw_relation": e.get("raw_relation", ""),
                        "direction": e.get("direction", "forward"),
                        "enriched": True,
                        "enriched_at": time.time(),
                        "source": "gliner_relex",
                    },
                })

            if edge_data:
                await self._falkordb.write_edges_batch(edge_data)
                written = len(edge_data)

            # Mark source entities as enriched
            enriched_entities = set()
            for e in edges:
                enriched_entities.add(e["source"])
                enriched_entities.add(e["target"])

            if enriched_entities:
                try:
                    await self._falkordb.graph.query(
                        "MATCH (e) WHERE e.name IN $names "
                        "SET e.enriched = True, e.enriched_at = $ts",
                        params={
                            "names": list(enriched_entities),
                            "ts": time.time(),
                        },
                    )
                except Exception:
                    pass

            self._stats["edges_written"] += written
            logger.info("relex_edges_written count=%d", written)

        except Exception as exc:
            logger.error("relex_write_edges_error: %s", exc)
            self._stats["errors"] += 1

        return written

    # ------------------------------------------------------------------
    # Main enrichment pass
    # ------------------------------------------------------------------

    async def run_enrichment_pass(self, limit: int = 500) -> Dict[str, int]:
        """Execute full enrichment pass: find → context → score → write."""
        t0 = time.time()

        targets = await self.find_enrichment_targets(limit=limit)
        if not targets:
            logger.info("relex_no_targets")
            return self._stats

        logger.info("relex_pass_start targets=%d", len(targets))

        # Retrieve context for each pair
        pairs_with_ctx = await self._get_context_for_pairs(targets)

        # Score relations via Relex
        edges = await self.score_relations_batch(pairs_with_ctx)

        # Write to FalkorDB
        if edges:
            await self.write_enriched_edges(edges)

        elapsed = time.time() - t0
        self._stats["pairs_processed"] += len(targets)
        logger.info(
            "relex_pass_complete duration=%.1fs targets=%d relations=%d written=%d",
            elapsed, len(targets), len(edges), self._stats["edges_written"],
        )

        return self._stats

    # ------------------------------------------------------------------
    # NATS task handler
    # ------------------------------------------------------------------

    async def handle_task(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Handle enrichment task from NATS."""
        self._stats["tasks_received"] += 1

        limit = payload.get("limit", 500)
        pre_targets = payload.get("targets")

        try:
            if pre_targets:
                pairs_with_ctx = await self._get_context_for_pairs(pre_targets)
                edges = await self.score_relations_batch(pairs_with_ctx)
                if edges:
                    await self.write_enriched_edges(edges)
            else:
                await self.run_enrichment_pass(limit=limit)

            return {"success": True, "stats": self._stats}

        except Exception as exc:
            logger.error("relex_task_error: %s", exc)
            self._stats["errors"] += 1
            return {"success": False, "error": str(exc), "stats": self._stats}

    @property
    def stats(self) -> Dict[str, int]:
        return dict(self._stats)


# ---------------------------------------------------------------------------
# Trigger function — called after graph writes
# ---------------------------------------------------------------------------

async def trigger_relex_enrichment(
    falkordb,
    bus=None,
    investigation_id: str = "",
    limit: int = 500,
) -> Optional[str]:
    """
    Query FalkorDB for targets and publish Relex enrichment task.

    Replacement for trigger_enrichment_after_graph_writes().
    """
    config = RelexEnrichmentConfig(
        falkordb_host=falkordb.host,
        falkordb_port=falkordb.port,
        falkordb_password=falkordb.password,
        falkordb_graph=falkordb.graph_name,
    )

    worker = RelexEnrichmentWorker(config=config)
    worker._falkordb = falkordb

    targets = await worker.find_enrichment_targets(limit=limit)

    if not targets:
        logger.info("relex_trigger_no_targets investigation=%s", investigation_id)
        return None

    if bus is None:
        return str(len(targets))

    import json as _json
    import uuid

    task_id = f"relex-enrich-{investigation_id}-{uuid.uuid4().hex[:8]}"

    task_payload = {
        "task_id": task_id,
        "action": "task.create",
        "capability": "graph_enrichment",
        "payload": {
            "targets": targets,
            "limit": limit,
            "investigation_id": investigation_id,
        },
        "source": "graph_result_handler",
        "created_at": time.time(),
    }

    try:
        await bus.js.publish(
            "oracle.tasks.enrichment.graph",
            _json.dumps(task_payload).encode(),
        )
        logger.info(
            "relex_enrichment_task_published task_id=%s targets=%d investigation=%s",
            task_id, len(targets), investigation_id,
        )
        return task_id
    except Exception as exc:
        logger.error("relex_enrichment_publish_error: %s", exc)
        return None
