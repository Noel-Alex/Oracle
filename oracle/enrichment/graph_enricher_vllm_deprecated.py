"""
Graph Enrichment Worker — vLLM-powered relationship classification.

Runs as a separate worker that connects to NATS and processes enrichment
tasks after the main ingestion pipeline completes graph writes.

Flow:
  1. Dispatcher (after graph writes) queries FalkorDB for high-value targets
  2. Publishes enrichment tasks to oracle.tasks.enrichment.graph
  3. This worker consumes tasks, sends batches to vLLM
  4. vLLM classifies relationships → structured JSON
  5. Worker writes enriched edges back to FalkorDB
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class EnrichmentConfig:
    """Configuration for graph enrichment."""

    # vLLM endpoint (OpenAI-compatible)
    vllm_url: str = field(
        default_factory=lambda: os.getenv("VLLM_URL", "http://localhost:8002/v1")
    )
    vllm_model: str = "openbmb/MiniCPM5-1B"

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
    min_degree: int = 5                # Only entities with degree > this
    cross_document_only: bool = True   # Only pairs in different docs
    min_pattern_confidence: float = 0.5  # Only when pattern confidence < this (AMBIGUOUS)

    # Batch processing
    batch_size: int = 32         # Entity pairs per vLLM request
    max_concurrent: int = 4      # Concurrent vLLM requests
    request_timeout: float = 120.0  # Seconds per vLLM request

    # Rate limiting
    max_enrichments_per_run: int = 5000  # Cap per enrichment pass


# ---------------------------------------------------------------------------
# Prompt template for relationship classification
# ---------------------------------------------------------------------------

ENRICHMENT_SYSTEM_PROMPT = """You are a knowledge graph enrichment agent. Given entity pairs and their context snippets from documents, classify each relationship.

For each entity pair, output a JSON object with:
- relationship_type: one of [WORKS_FOR, FOUNDED, LOCATED_IN, PART_OF, COMPETITOR, SUPPLIER_TO, ACQUIRED, INVESTED_IN, COLLABORATES_WITH, RELATED_TO, NO_RELATION]
- confidence: 0.0 to 1.0 (how confident you are in this classification)
- evidence: short quote or reasoning from the context (max 100 chars)
- direction: "forward" if source→target matches the relationship type, "reverse" if it's the inverse

Only classify pairs where you find genuine evidence. Use NO_RELATION if no meaningful relationship exists.
Output a JSON array of results: [{"entity_pair": ["EntityA", "EntityB"], "relationship_type": "...", ...}]"""


def build_enrichment_prompt(
    pairs: List[Tuple[str, str, str, str]],
) -> str:
    """
    Build prompt for a batch of entity pairs.

    Each pair: (entity_a, entity_b, entity_a_type, entity_b_type, context_snippet)
    """
    lines = ["Classify the relationships for these entity pairs:\n"]
    for i, (a, b, a_type, b_type, ctx) in enumerate(pairs):
        snippet = (ctx or "")[:300]
        lines.append(
            f"Pair {i+1}: [{a}] ({a_type}) ↔ [{b}] ({b_type})\n"
            f"  Context: {snippet}\n"
        )
    lines.append("\nOutput a JSON array of classifications.")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Graph Enrichment Worker
# ---------------------------------------------------------------------------

class GraphEnrichmentWorker:
    """
    Consumes enrichment tasks from NATS, classifies relationships via vLLM,
    and writes enriched edges back to FalkorDB.
    """

    def __init__(self, config: Optional[EnrichmentConfig] = None):
        self.config = config or EnrichmentConfig()
        self._vllm_client = None
        self._falkordb = None
        self._stats: Dict[str, int] = {
            "tasks_received": 0,
            "pairs_processed": 0,
            "relationships_found": 0,
            "edges_written": 0,
            "errors": 0,
        }

    # ------------------------------------------------------------------
    # Initialization
    # ------------------------------------------------------------------

    async def connect(self) -> None:
        """Connect to vLLM and FalkorDB."""
        import httpx
        from openai import AsyncOpenAI

        self._vllm_client = AsyncOpenAI(
            base_url=self.config.vllm_url,
            api_key="not-needed",
            timeout=self.config.request_timeout,
            max_retries=2,
            http_client=httpx.AsyncClient(
                limits=httpx.Limits(
                    max_connections=self.config.max_concurrent + 2,
                    max_keepalive_connections=self.config.max_concurrent,
                ),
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
            "enrichment_worker_connected vllm=%s falkordb=%s:%d",
            self.config.vllm_url,
            self.config.falkordb_host,
            self.config.falkordb_port,
        )

    async def close(self) -> None:
        """Clean up connections."""
        if self._falkordb:
            try:
                await self._falkordb.close()
            except Exception:
                pass
        if self._vllm_client:
            try:
                await self._vllm_client.close()
            except Exception:
                pass

    # ------------------------------------------------------------------
    # Target selection — queries FalkorDB for high-value entities
    # ------------------------------------------------------------------

    async def find_enrichment_targets(self, limit: int = 500) -> List[Dict[str, Any]]:
        """
        Query FalkorDB for high-value enrichment targets.

        Returns list of {source, target, source_type, target_type, context}
        where the relationship is AMBIGUOUS or the entities are high-degree
        cross-document pairs.
        """
        if self._falkordb is None:
            return []

        targets = []

        try:
            # Query 1: AMBIGUOUS relationships from pattern engine
            # (edges where confidence < threshold)
            ambiguous = await self._falkordb.graph.query(
                "MATCH (a)-[e:RELATES_TO]->(b) "
                "WHERE e.confidence < $min_conf "
                "RETURN a.name, labels(a)[0], b.name, labels(b)[0], e.confidence, "
                "e.source_file, e.chunk_idx "
                "LIMIT $limit",
                params={
                    "min_conf": self.config.min_pattern_confidence,
                    "limit": limit,
                },
            )
            for row in ambiguous.result_set or []:
                a_name, a_type, b_name, b_type = row[0], row[1], row[2], row[3]
                targets.append({
                    "source": a_name,
                    "target": b_name,
                    "source_type": a_type,
                    "target_type": b_type,
                    "confidence": float(row[4]) if len(row) > 4 else 0.0,
                    "reason": "ambiguous_pattern",
                })

            # Query 2: High-degree entities (degree > min_degree)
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
                    "source": row[0],
                    "target": row[2],
                    "source_type": row[1],
                    "target_type": row[3],
                    "source_degree": int(row[4]) if len(row) > 4 else 0,
                    "target_degree": int(row[5]) if len(row) > 5 else 0,
                    "reason": "high_degree_pair",
                })

            # Query 3: Person↔Organization pairs (high signal)
            person_org = await self._falkordb.graph.query(
                "MATCH (a:person)-[:RELATES_TO]-(b:organization) "
                "WHERE (a)-[:RELATES_TO]-(b) "
                "RETURN a.name, b.name, a.degree, b.degree "
                "LIMIT $limit",
                params={"limit": limit},
            )
            for row in person_org.result_set or []:
                targets.append({
                    "source": row[0],
                    "target": row[1],
                    "source_type": "person",
                    "target_type": "organization",
                    "source_degree": int(row[2]) if len(row) > 2 else 0,
                    "reason": "person_org",
                })

        except Exception as exc:
            logger.error("target_query_error: %s", exc)

        # Deduplicate by sorted entity pair
        seen = set()
        deduped = []
        for t in targets:
            key = tuple(sorted([t["source"], t["target"]]))
            if key not in seen:
                seen.add(key)
                deduped.append(t)

        logger.info(
            "enrichment_targets found=%d deduped=%d",
            len(targets),
            len(deduped),
        )
        return deduped[:self.config.max_enrichments_per_run]

    # ------------------------------------------------------------------
    # vLLM classification
    # ------------------------------------------------------------------

    async def classify_batch(
        self, pairs: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """
        Send a batch of entity pairs to vLLM for classification.

        Returns list of enriched edges.
        """
        if not self._vllm_client:
            return []

        # Build prompt input
        prompt_pairs = []
        for p in pairs:
            ctx = p.get("context", p.get("reason", ""))
            prompt_pairs.append((
                p["source"], p["target"],
                p.get("source_type", "entity"),
                p.get("target_type", "entity"),
                ctx,
            ))

        user_prompt = build_enrichment_prompt(prompt_pairs)

        try:
            response = await self._vllm_client.chat.completions.create(
                model=self.config.vllm_model,
                messages=[
                    {"role": "system", "content": ENRICHMENT_SYSTEM_PROMPT},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.1,
                max_tokens=2048,
                extra_body={
                    "guided_json": json.dumps({
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "entity_pair": {
                                    "type": "array",
                                    "items": {"type": "string"},
                                    "minItems": 2,
                                    "maxItems": 2,
                                },
                                "relationship_type": {"type": "string"},
                                "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                                "evidence": {"type": "string", "maxLength": 200},
                                "direction": {"type": "string", "enum": ["forward", "reverse"]},
                            },
                            "required": ["entity_pair", "relationship_type", "confidence"],
                        },
                    }),
                },
            )

            content = response.choices[0].message.content
            if not content:
                return []

            try:
                results = json.loads(content)
                if isinstance(results, dict):
                    results = [results]
                # Filter out NO_RELATION
                return [
                    r for r in results
                    if r.get("relationship_type", "NO_RELATION") != "NO_RELATION"
                    and r.get("confidence", 0) >= 0.6
                ]
            except json.JSONDecodeError:
                logger.warning("vllm_json_parse_error content=%s", content[:200])
                return []

        except Exception as exc:
            logger.error("vllm_request_error: %s", exc)
            return []

    # ------------------------------------------------------------------
    # Main processing loop
    # ------------------------------------------------------------------

    async def process_batch(
        self, targets: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """Process a full batch of enrichment targets."""
        all_edges = []
        sem = asyncio.Semaphore(self.config.max_concurrent)

        async def _classify_chunk(chunk: List[Dict[str, Any]]):
            async with sem:
                return await self.classify_batch(chunk)

        # Split into vLLM-sized batches
        chunks = [
            targets[i:i + self.config.batch_size]
            for i in range(0, len(targets), self.config.batch_size)
        ]

        tasks = [_classify_chunk(chunk) for chunk in chunks]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for r in results:
            if isinstance(r, Exception):
                logger.error("batch_error: %s", r)
                continue
            if r:
                all_edges.extend(r)

        self._stats["pairs_processed"] += len(targets)
        self._stats["relationships_found"] += len(all_edges)
        return all_edges

    async def write_enriched_edges(
        self, edges: List[Dict[str, Any]]
    ) -> int:
        """
        Write enriched edges to FalkorDB.

        Each edge: {entity_pair: [a,b], relationship_type: str, confidence: float,
                     evidence: str, direction: str}
        """
        if not self._falkordb or not edges:
            return 0

        written = 0
        try:
            # Build UNWIND batch
            edge_data = []
            for e in edges:
                pair = e.get("entity_pair", ["", ""])
                source, target = pair[0], pair[1]
                if not source or not target:
                    continue
                rel_type = e.get("relationship_type", "RELATED_TO")
                edge_data.append({
                    "source": source,
                    "target": target,
                    "relation": rel_type,
                    "properties": {
                        "confidence": e.get("confidence", 0.5),
                        "evidence": e.get("evidence", ""),
                        "direction": e.get("direction", "forward"),
                        "enriched": True,
                        "enriched_at": time.time(),
                        "source": "vllm_minicpm5",
                    },
                })

            if edge_data:
                await self._falkordb.write_edges_batch(edge_data)
                written = len(edge_data)

            # Mark source entities as enriched
            enriched_entities = set()
            for e in edges:
                pair = e.get("entity_pair", ["", ""])
                enriched_entities.add(pair[0])
                enriched_entities.add(pair[1])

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
                    pass  # Non-critical

            self._stats["edges_written"] += written
            logger.info("enriched_edges_written count=%d", written)

        except Exception as exc:
            logger.error("write_enriched_edges_error: %s", exc)
            self._stats["errors"] += 1

        return written

    async def run_enrichment_pass(self, limit: int = 500) -> Dict[str, int]:
        """
        Execute a full enrichment pass: find targets → classify → write.

        Returns stats dict.
        """
        t0 = time.time()

        targets = await self.find_enrichment_targets(limit=limit)
        if not targets:
            logger.info("enrichment_no_targets")
            return self._stats

        logger.info(
            "enrichment_pass_start targets=%d batch_size=%d concurrent=%d",
            len(targets),
            self.config.batch_size,
            self.config.max_concurrent,
        )

        edges = await self.process_batch(targets)
        if edges:
            await self.write_enriched_edges(edges)

        elapsed = time.time() - t0
        logger.info(
            "enrichment_pass_complete duration=%.1fs targets=%d edges=%d written=%d",
            elapsed,
            len(targets),
            len(edges),
            self._stats["edges_written"],
        )

        return self._stats

    # ------------------------------------------------------------------
    # NATS handler — compatible with oracle.worker task execution
    # ------------------------------------------------------------------

    async def handle_task(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """
        Handle an enrichment task from NATS.

        Payload may contain:
        - limit: max targets to query
        - targets: pre-computed target list (optional, overrides auto-discovery)
        - investigation_id: for tracking

        Returns stats dict.
        """
        self._stats["tasks_received"] += 1

        limit = payload.get("limit", 500)
        pre_targets = payload.get("targets")

        try:
            if pre_targets:
                edges = await self.process_batch(pre_targets)
                if edges:
                    await self.write_enriched_edges(edges)
            else:
                await self.run_enrichment_pass(limit=limit)

            return {"success": True, "stats": self._stats}

        except Exception as exc:
            logger.error("enrichment_task_error: %s", exc)
            self._stats["errors"] += 1
            return {"success": False, "error": str(exc), "stats": self._stats}

    @property
    def stats(self) -> Dict[str, int]:
        return dict(self._stats)


# ---------------------------------------------------------------------------
# Trigger function — called from dispatcher after graph writes complete
# ---------------------------------------------------------------------------

async def trigger_enrichment_after_graph_writes(
    falkordb,
    bus=None,
    investigation_id: str = "",
    limit: int = 500,
) -> Optional[str]:
    """
    Query FalkorDB for high-value targets and publish enrichment task.

    Called by GraphResultHandler after all graph writes complete.
    Returns task_id if published, None if no targets found.

    Args:
        falkordb: FalkorDBAdapter instance (connected)
        bus: OracleNATSBus (optional — if omitted, returns target count without publishing)
        investigation_id: current investigation ID
        limit: max targets to discover
    """
    config = EnrichmentConfig(
        falkordb_host=falkordb.host,
        falkordb_port=falkordb.port,
        falkordb_password=falkordb.password,
        falkordb_graph=falkordb.graph_name,
    )

    worker = GraphEnrichmentWorker(config=config)
    worker._falkordb = falkordb  # Reuse existing connection
    worker._vllm_client = None   # Will be created on connect

    targets = await worker.find_enrichment_targets(limit=limit)

    if not targets:
        logger.info("enrichment_trigger_no_targets investigation=%s", investigation_id)
        return None

    if bus is None:
        return str(len(targets))

    # Publish enrichment task to NATS
    import uuid
    task_id = f"enrich-{investigation_id}-{uuid.uuid4().hex[:8]}"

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
            json.dumps(task_payload).encode(),
        )
        logger.info(
            "enrichment_task_published task_id=%s targets=%d investigation=%s",
            task_id, len(targets), investigation_id,
        )
        return task_id
    except Exception as exc:
        logger.error("enrichment_publish_error: %s", exc)
        return None
