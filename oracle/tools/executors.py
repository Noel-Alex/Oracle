"""Real backend executor functions for all 8 ORACLE tools.

Each executor accepts a validated Pydantic input model plus its specific
backend dependencies, executes the tool logic against those backends, and
returns a Pydantic model_dump() dict that the ToolRegistry wraps in a
ToolResult envelope.

Every executor handles:
- Missing backends gracefully (returns a meaningful error output rather
  than an exception, so the tool node always produces a valid result).
- Execution-time tracking via time.monotonic().
- Full try/except wrapping with structlog error recording.
- Pydantic model_dump() return values matching the registry contract.

Usage
-----
    from oracle.tools.executors import wire_all_executors
    from oracle.tools.registry import ToolRegistry

    registry = ToolRegistry()
    wire_all_executors(
        registry,
        driver=falkordb_adapter,
        qdrant_client=qdrant,
        embedding_url="http://localhost:8080/embed",
        model_router=router,
        corpus_path="/data/corpus",
        ledger=ledger,
    )
"""

from __future__ import annotations

import functools
import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

import structlog

from oracle.telemetry.logger import get_logger

from oracle.tools.schemas import (
    ClaimChain,
    ClaimPairContradiction,
    ClaimTraceInput,
    ClaimTraceOutput,
    ContradictionCheckInput,
    ContradictionCheckOutput,
    ContradictionLevel,
    EntityData,
    EntityLookupInput,
    EntityLookupOutput,
    EntityNode,
    GraphPathResult,
    GraphSearchInput,
    GraphSearchOutput,
    LLMMessage,
    MessageRole,
    ModelCallInput,
    ModelCallOutput,
    ModelChoice,
    ModelUsage,
    NoteType,
    ProvenanceLink,
    RelatedEntity,
    RelationshipEdge,
    ReportNoteInput,
    ReportNoteOutput,
    SourceContent,
    SourceFetchInput,
    SourceFetchOutput,
    VectorHit,
    VectorSearchInput,
    VectorSearchOutput,
)

logger = get_logger("tools.executors")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _now_ms(t0: float) -> float:
    """Elapsed milliseconds since *t0* (from time.monotonic())."""
    return (time.monotonic() - t0) * 1000


def _safe_int(val: Any, default: int = 0) -> int:
    """Coerce *val* to int, returning *default* on failure."""
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# 1. graph_search — FalkorDB knowledge-graph queries
# ---------------------------------------------------------------------------

# Heuristic mapping of common query terms to entity labels and relationship
# types used when no explicit filters are supplied.
_QUERY_ENTITY_HINTS: Dict[str, List[str]] = {
    # People / organisations
    "person": ["Person", "Entity"],
    "people": ["Person", "Entity"],
    "who": ["Person", "Entity"],
    "organisation": ["Organization", "Entity"],
    "organization": ["Organization", "Entity"],
    "company": ["Organization", "Entity"],
    "agency": ["Organization", "Entity"],
    # Events
    "event": ["Event", "Entity"],
    "when": ["Event", "Entity"],
    "occurred": ["Event", "Entity"],
    "incident": ["Event", "Entity"],
    "flight": ["Event", "Entity"],
    "meeting": ["Event", "Entity"],
    # Documents
    "document": ["Document", "Entity"],
    "email": ["Document", "Entity"],
    "report": ["Document", "Entity"],
    "file": ["Document", "Entity"],
    "source": ["Document", "Entity", "Source"],
    # Locations
    "location": ["Location", "Entity"],
    "where": ["Location", "Entity"],
    "place": ["Location", "Entity"],
    "address": ["Location", "Entity"],
    # Claims / evidence
    "claim": ["Claim", "Entity"],
    "evidence": ["Claim", "Entity", "Evidence"],
    "fact": ["Claim", "Entity"],
    "statement": ["Claim", "Entity"],
}


_QUERY_RELATIONSHIP_HINTS: Dict[str, List[str]] = {
    "knows": ["KNOWS"],
    "founded": ["FOUNDED"],
    "owns": ["OWNS"],
    "works": ["WORKS_AT", "EMPLOYED_BY"],
    "supports": ["SUPPORTS"],
    "contradicts": ["CONTRADICTS"],
    "mentioned": ["MENTIONED_IN"],
    "cited": ["CITED_BY"],
    "derived": ["DERIVED_FROM"],
    "investigated": ["INVESTIGATED_BY"],
    "relates": ["RELATES_TO"],
    "contains": ["CONTAINS"],
}


def _build_cypher(
    query: str,
    entity_types: Optional[List[str]],
    relationship_types: Optional[List[str]],
    max_depth: int,
    max_results: int,
    start_node_ids: Optional[List[str]],
) -> str:
    """Build a Cypher query from natural-language input and structured filters.

    Uses heuristic keyword matching on *query* to infer entity labels and
    relationship types when explicit filters are not provided.  Falls back to
    a generic multi-hop traversal otherwise.
    """
    query_lower = query.lower()

    # --- Resolve entity types ---
    if entity_types:
        resolved_entities = entity_types
    else:
        resolved_entities: List[str] = []
        for keyword, labels in _QUERY_ENTITY_HINTS.items():
            if keyword in query_lower:
                for lbl in labels:
                    if lbl not in resolved_entities:
                        resolved_entities.append(lbl)

    if not resolved_entities:
        resolved_entities = ["Entity"]

    # --- Resolve relationship types ---
    if relationship_types:
        resolved_rels = relationship_types
    else:
        resolved_rels: List[str] = []
        for keyword, rels in _QUERY_RELATIONSHIP_HINTS.items():
            if keyword in query_lower:
                for r in rels:
                    if r not in resolved_rels:
                        resolved_rels.append(r)

    # --- Build entity label filter ---
    label_filter = " OR ".join(f"n:L{_lbl}" for _lbl in resolved_entities)  # noqa: N806

    # --- Build relationship type filter ---
    if resolved_rels:
        rel_filter = "|".join(resolved_rels)
        rel_clause = f"[r:{rel_filter}]"
    else:
        rel_clause = "[r]"

    # --- Build start-node anchoring ---
    start_clause = ""
    if start_node_ids:
        quoted = ", ".join(f"'{nid}'" for nid in start_node_ids)
        start_clause = f"WHERE n.entity_id IN [{quoted}]\n"

    cypher = (
        f"MATCH p = (n) -{rel_clause}*1..{max_depth}- (m)\n"
        f"WHERE ({label_filter})\n"
        f"{start_clause}"
        f"RETURN p\n"
        f"LIMIT {max_results}"
    )

    # Embed the original query text as a comment so callers can trace it.
    cypher_comment = f"// query: {query[:120].replace(chr(10), ' ')}"
    return f"{cypher_comment}\n{cypher}"


async def graph_search_executor(
    inp: GraphSearchInput,
    *,
    driver=None,
) -> dict:
    """Execute a knowledge-graph search via FalkorDB.

    Parameters
    ----------
    inp : GraphSearchInput
        Validated input with query string and optional filters.
    driver : GraphDatabaseAdapter or None
        FalkorDB / Neo4j adapter connected to the knowledge graph.
    """
    t0 = time.monotonic()
    cypher_query: Optional[str] = None

    try:
        if driver is None:
            logger.warning("graph_search_no_driver")
            return GraphSearchOutput(
                paths=[],
                total_matched=0,
                query_exec_time_ms=_now_ms(t0),
                cypher_query=None,
            ).model_dump()

        cypher_query = _build_cypher(
            query=inp.query,
            entity_types=inp.entity_types,
            relationship_types=inp.relationship_types,
            max_depth=inp.max_depth,
            max_results=inp.max_results,
            start_node_ids=inp.start_node_ids,
        )

        records = await driver.run_query(cypher_query)

        # Parse FalkorDB path records into GraphPathResult objects.
        paths: List[GraphPathResult] = []
        for idx, rec in enumerate(records[: inp.max_results]):
            # FalkorDB returns path as a list of nodes and edges interleaved
            nodes: List[EntityNode] = []
            edges: List[RelationshipEdge] = []
            path_value = rec.get("p") or rec.get(list(rec.keys())[0]) if rec else None

            if isinstance(path_value, (list, tuple)):
                for element in path_value:
                    if isinstance(element, dict):
                        # Heuristic: edges have a 'type' or 'relationship' key
                        if element.get("type") and element.get("source_node") is not None:
                            edges.append(RelationshipEdge(
                                edge_id=str(element.get("id", element.get("edge_id", f"e_{idx}"))),
                                type=str(element.get("type", "")),
                                start_node=str(element.get("source_node", "")),
                                end_node=str(element.get("target_node", "")),
                                properties={k: v for k, v in element.items()
                                           if k not in ("id", "type", "source_node", "target_node")},
                            ))
                        else:
                            nodes.append(EntityNode(
                                node_id=str(element.get("id", element.get("entity_id", f"n_{idx}"))),
                                labels=element.get("labels", []) if isinstance(element.get("labels"), list) else [],
                                properties={k: v for k, v in element.items()
                                           if k not in ("id", "labels")},
                            ))
            if nodes or edges:
                paths.append(GraphPathResult(
                    nodes=nodes,
                    edges=edges,
                    score=1.0,
                    path_length=len(edges),
                ))

        elapsed = _now_ms(t0)
        logger.info(
            "graph_search_complete",
            total_matched=len(records),
            path_count=len(paths),
            elapsed_ms=round(elapsed, 2),
        )
        return GraphSearchOutput(
            paths=paths,
            total_matched=len(records),
            query_exec_time_ms=elapsed,
            cypher_query=cypher_query,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("graph_search_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return GraphSearchOutput(
            paths=[],
            total_matched=0,
            query_exec_time_ms=elapsed,
            cypher_query=cypher_query,
        ).model_dump()


# ---------------------------------------------------------------------------
# 2. vector_search — Qdrant semantic search via TEI embeddings
# ---------------------------------------------------------------------------

async def vector_search_executor(
    inp: VectorSearchInput,
    *,
    qdrant_client=None,
    embedding_url: Optional[str] = None,
) -> dict:
    """Execute a semantic vector search over Qdrant.

    Parameters
    ----------
    inp : VectorSearchInput
        Query, collection name, limit, score threshold, and metadata filter.
    qdrant_client : qdrant_client.AsyncQdrantClient or None
        Async Qdrant client for search operations.
    embedding_url : str or None
        Base URL of the TEI (Text Embeddings Inference) server, e.g.
        ``http://localhost:8080/embed``.  If None, embeddings cannot be
        produced and the executor returns an empty result set.
    """
    t0 = time.monotonic()

    try:
        if qdrant_client is None or embedding_url is None:
            logger.warning("vector_search_no_backend")
            return VectorSearchOutput(
                hits=[],
                query_embedding_dim=None,
                search_time_ms=_now_ms(t0),
                collection_size=0,
            ).model_dump()

        # --- Embed the query via TEI REST API ---
        import aiohttp

        embed_payload = {
            "inputs": inp.query,
            "truncate": True,
        }
        query_embedding: Optional[List[float]] = None
        query_embedding_dim: Optional[int] = None

        async with aiohttp.ClientSession() as session:
            try:
                async with session.post(
                    embedding_url,
                    json=embed_payload,
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        # TEI returns [[...embedding...]] for a single input
                        embeddings = data if isinstance(data, list) else data.get("embeddings", data)
                        if isinstance(embeddings, list) and len(embeddings) > 0:
                            first = embeddings[0]
                            if isinstance(first, list):
                                query_embedding = first
                            elif isinstance(first, dict):
                                query_embedding = first.get("embedding", first)
                            elif isinstance(first, (int, float)):
                                query_embedding = embeddings
                    else:
                        logger.warning(
                            "tei_embed_failed",
                            status=resp.status,
                            url=embedding_url,
                        )
            except Exception as exc:
                logger.error("tei_embed_error", error=str(exc))

        if query_embedding is None:
            elapsed = _now_ms(t0)
            return VectorSearchOutput(
                hits=[],
                query_embedding_dim=None,
                search_time_ms=elapsed,
                collection_size=0,
            ).model_dump()

        query_embedding_dim = len(query_embedding)

        # --- Search Qdrant ---
        try:
            search_result = await qdrant_client.search(
                collection_name=inp.collection,
                query_vector=query_embedding,
                limit=inp.limit,
                score_threshold=inp.score_threshold,
                query_filter=inp.filter_metadata,
            )
        except Exception as exc:
            logger.error("qdrant_search_error", error=str(exc))
            search_result = []

        # --- Build hits ---
        hits: List[VectorHit] = []
        for hit in search_result:
            payload = {}
            if hasattr(hit, "payload"):
                payload = dict(hit.payload) if isinstance(hit.payload, dict) else {}
            hit_id = str(getattr(hit, "id", ""))
            score = float(getattr(hit, "score", 0.0))
            snippet = payload.get("text", payload.get("content", None))
            if isinstance(snippet, str) and len(snippet) > 500:
                snippet = snippet[:500] + "..."

            hits.append(VectorHit(
                id=hit_id,
                score=score,
                payload=payload,
                text_snippet=snippet,
            ))

        # --- Collection info ---
        collection_size = 0
        try:
            info = await qdrant_client.get_collection(inp.collection)
            if info and hasattr(info, "vectors_count"):
                collection_size = _safe_int(info.vectors_count)
        except Exception:
            pass

        elapsed = _now_ms(t0)
        logger.info(
            "vector_search_complete",
            hit_count=len(hits),
            collection=inp.collection,
            elapsed_ms=round(elapsed, 2),
        )
        return VectorSearchOutput(
            hits=hits,
            query_embedding_dim=query_embedding_dim,
            search_time_ms=elapsed,
            collection_size=collection_size,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("vector_search_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return VectorSearchOutput(
            hits=[],
            query_embedding_dim=None,
            search_time_ms=elapsed,
            collection_size=0,
        ).model_dump()


# ---------------------------------------------------------------------------
# 3. entity_lookup — Resolve entity details from the graph
# ---------------------------------------------------------------------------

async def entity_lookup_executor(
    inp: EntityLookupInput,
    *,
    driver=None,
) -> dict:
    """Look up an entity by ID or name in the knowledge graph.

    Parameters
    ----------
    inp : EntityLookupInput
        entity_id, entity_name, optional type constraint, relationship and
        provenance inclusion flags.
    driver : GraphDatabaseAdapter or None
        FalkorDB / Neo4j adapter.
    """
    t0 = time.monotonic()

    try:
        if driver is None:
            logger.warning("entity_lookup_no_driver")
            return EntityLookupOutput(
                entity=None,
                lookup_method="by_id" if inp.entity_id else "by_name",
                match_count=0,
                lookup_time_ms=_now_ms(t0),
            ).model_dump()

        lookup_method = "by_id"
        records: List[Dict[str, Any]] = []

        if inp.entity_id:
            lookup_method = "by_id"
            cypher = (
                "MATCH (e {entity_id: $entity_id})\n"
                "RETURN e"
            )
            params: Dict[str, Any] = {"entity_id": inp.entity_id}
            if inp.entity_type:
                cypher = (
                    f"MATCH (e:{inp.entity_type} {{entity_id: $entity_id}})\n"
                    "RETURN e"
                )
            records = await driver.run_query(cypher, params)

        elif inp.entity_name:
            # Try exact first, then CONTAINS fallback
            lookup_method = "by_name"
            type_filter = f":{inp.entity_type}" if inp.entity_type else ""
            cypher_exact = (
                f"MATCH (e{type_filter} {{name: $name}})\n"
                "RETURN e"
            )
            records = await driver.run_query(cypher_exact, {"name": inp.entity_name})

            if not records:
                lookup_method = "fuzzy"
                cypher_fuzzy = (
                    f"MATCH (e{type_filter})\n"
                    "WHERE e.name CONTAINS $name_part\n"
                    "RETURN e\n"
                    "LIMIT 5"
                )
                records = await driver.run_query(cypher_fuzzy, {"name_part": inp.entity_name})

        if not records:
            elapsed = _now_ms(t0)
            return EntityLookupOutput(
                entity=None,
                lookup_method=lookup_method,
                match_count=0,
                lookup_time_ms=elapsed,
            ).model_dump()

        # --- Build EntityData from the first match ---
        first = records[0]
        node = first.get("e") or first.get(list(first.keys())[0]) if first else {}
        if isinstance(node, dict):
            props = {k: v for k, v in node.items()}
            node_id = str(props.pop("entity_id", props.pop("id", "")))
            name = str(props.pop("name", node_id))
            labels = props.pop("labels", [])
            if isinstance(labels, str):
                labels = [labels]
            entity_type_tag = props.pop("entity_type", props.pop("type", ""))
            if entity_type_tag and entity_type_tag not in labels:
                labels.append(entity_type_tag)
        else:
            node_id = str(node) if node else ""
            name = ""
            labels = []
            props = {}

        # --- Fetch relationships if requested ---
        related: List[RelatedEntity] = []
        provenance_refs: List[str] = []

        if inp.include_relationships and node_id:
            rel_cypher = (
                "MATCH (e {entity_id: $eid}) -[r]-> (t)\n"
                "RETURN r, t\n"
                "LIMIT 50"
            )
            # Outgoing
            try:
                out_records = await driver.run_query(rel_cypher, {"eid": node_id})
                for rr in out_records:
                    rel = rr.get("r", {})
                    target = rr.get("t", {})
                    if isinstance(rel, dict) and isinstance(target, dict):
                        rel_type = str(rel.get("type", rel.get("relationship", "")))
                        related.append(RelatedEntity(
                            entity_id=str(target.get("entity_id", target.get("id", ""))),
                            name=str(target.get("name", "")),
                            entity_type=str(target.get("entity_type", target.get("type", ""))),
                            relationship_type=rel_type,
                            direction="outgoing",
                        ))
            except Exception:
                pass

            # Incoming
            in_cypher = (
                "MATCH (s) -[r]-> (e {entity_id: $eid})\n"
                "RETURN r, s\n"
                "LIMIT 50"
            )
            try:
                in_records = await driver.run_query(in_cypher, {"eid": node_id})
                for rr in in_records:
                    rel = rr.get("r", {})
                    source = rr.get("s", {})
                    if isinstance(rel, dict) and isinstance(source, dict):
                        rel_type = str(rel.get("type", rel.get("relationship", "")))
                        related.append(RelatedEntity(
                            entity_id=str(source.get("entity_id", source.get("id", ""))),
                            name=str(source.get("name", "")),
                            entity_type=str(source.get("entity_type", source.get("type", ""))),
                            relationship_type=rel_type,
                            direction="incoming",
                        ))
            except Exception:
                pass

        # --- Fetch provenance if requested ---
        if inp.include_provenance and node_id:
            prov_cypher = (
                "MATCH (e {entity_id: $eid}) -[*1..5]-> (s:Source)\n"
                "RETURN s.source_id, s.url, s.name\n"
                "LIMIT 10"
            )
            try:
                prov_records = await driver.run_query(prov_cypher, {"eid": node_id})
                for pr in prov_records:
                    src = pr if isinstance(pr, dict) else {}
                    if isinstance(src, dict):
                        ref = src.get("source_id") or src.get("url") or src.get("name", "")
                        if ref:
                            provenance_refs.append(str(ref))
            except Exception:
                pass

        entity_data = EntityData(
            entity_id=node_id,
            name=name,
            entity_types=labels if labels else ["Entity"],
            properties=props,
            aliases=[],
            related_entities=related,
            provenance_refs=provenance_refs,
            confidence=1.0,
        )

        elapsed = _now_ms(t0)
        logger.info(
            "entity_lookup_complete",
            entity_id=node_id,
            lookup_method=lookup_method,
            elapsed_ms=round(elapsed, 2),
        )
        return EntityLookupOutput(
            entity=entity_data,
            lookup_method=lookup_method,
            match_count=len(records),
            lookup_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("entity_lookup_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return EntityLookupOutput(
            entity=None,
            lookup_method="by_id" if inp.entity_id else "by_name",
            match_count=0,
            lookup_time_ms=elapsed,
        ).model_dump()


# ---------------------------------------------------------------------------
# 4. claim_trace — Walk provenance chain from claim to source
# ---------------------------------------------------------------------------

async def claim_trace_executor(
    inp: ClaimTraceInput,
    *,
    driver=None,
) -> dict:
    """Trace the provenance chain of a claim back to its original source.

    Parameters
    ----------
    inp : ClaimTraceInput
        claim_id, max_depth, include_intermediate_nodes, stop_at_source flags.
    driver : GraphDatabaseAdapter or None
        FalkorDB / Neo4j adapter.
    """
    t0 = time.monotonic()

    try:
        if driver is None:
            logger.warning("claim_trace_no_driver")
            return ClaimTraceOutput(
                chains=[],
                trace_time_ms=_now_ms(t0),
            ).model_dump()

        # --- Walk from claim outward following provenance edges ---
        # Try: Claim->SUPPORTS/CONTRADICTS<-Entity, then Entity->MENTIONED_IN->Chunk,
        # then Chunk<-CONTAINS-Document, then Document->CITED_BY->Source
        max_depth = inp.max_depth

        cypher = (
            "MATCH p = (c:Claim {claim_id: $claim_id}) -[*1..$depth]-> (end)\n"
            "RETURN p\n"
            "LIMIT 10"
        )
        records = await driver.run_query(cypher, {"claim_id": inp.claim_id, "depth": max_depth})

        chains: List[ClaimChain] = []

        if not records:
            elapsed = _now_ms(t0)
            return ClaimTraceOutput(
                chains=[
                    ClaimChain(
                        claim_id=inp.claim_id,
                        chain=[
                            ProvenanceLink(
                                node_type="claim",
                                node_id=inp.claim_id,
                                node_content=None,
                                metadata={},
                                chain_index=0,
                            )
                        ],
                        chain_length=1,
                        is_complete=False,
                        broken_at=0,
                    )
                ],
                trace_time_ms=elapsed,
            ).model_dump()

        for path_idx, rec in enumerate(records):
            path_value = rec.get("p") or rec.get(list(rec.keys())[0]) if rec else None
            if path_value is None:
                continue

            elements = path_value if isinstance(path_value, (list, tuple)) else [path_value]
            chain_links: List[ProvenanceLink] = []
            seen_ids: set = set()
            is_complete = False
            broken_at: Optional[int] = None

            for idx, element in enumerate(elements):
                if isinstance(element, dict):
                    # Determine node type
                    labels = element.get("labels", [])
                    if isinstance(labels, str):
                        labels = [labels]
                    eid = str(element.get("entity_id", element.get("claim_id",
                               element.get("document_id", element.get("source_id",
                               element.get("id", ""))))))

                    # Deduplicate
                    if eid in seen_ids:
                        continue
                    seen_ids.add(eid)

                    if "Claim" in labels or element.get("claim_id"):
                        node_type = "claim"
                    elif "Source" in labels or element.get("source_id"):
                        node_type = "source"
                        is_complete = True
                    elif "Document" in labels or element.get("document_id"):
                        node_type = "tool_result"
                    elif "Chunk" in labels or element.get("chunk_id"):
                        node_type = "evidence"
                    elif isinstance(element.get("type"), str) or element.get("relationship"):
                        # This is an edge — skip edges in the chain listing
                        continue
                    else:
                        node_type = "evidence"

                    content = element.get("body") or element.get("text") or element.get("name")
                    chain_links.append(ProvenanceLink(
                        node_type=node_type,
                        node_id=eid,
                        node_content=str(content) if content else None,
                        metadata={k: v for k, v in element.items()
                                 if k not in ("id", "entity_id", "claim_id", "document_id",
                                              "source_id", "chunk_id", "labels", "name",
                                              "body", "text")},
                        chain_index=len(chain_links),
                    ))

                    if inp.stop_at_source and is_complete:
                        break

            if not inp.include_intermediate_nodes:
                # Keep only claim (first) and source (last, if found)
                if len(chain_links) > 2:
                    first = chain_links[0]
                    last = chain_links[-1] if is_complete else chain_links[-1]
                    # Re-index
                    first.chain_index = 0
                    last.chain_index = 1
                    chain_links = [first, last]

            if not is_complete and broken_at is None:
                broken_at = len(chain_links) - 1

            chains.append(ClaimChain(
                claim_id=inp.claim_id,
                chain=chain_links,
                chain_length=len(chain_links),
                is_complete=is_complete,
                broken_at=broken_at,
            ))

        elapsed = _now_ms(t0)
        logger.info(
            "claim_trace_complete",
            claim_id=inp.claim_id,
            chain_count=len(chains),
            elapsed_ms=round(elapsed, 2),
        )
        return ClaimTraceOutput(
            chains=chains,
            trace_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("claim_trace_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return ClaimTraceOutput(
            chains=[],
            trace_time_ms=elapsed,
        ).model_dump()


# ---------------------------------------------------------------------------
# 5. source_fetch — Read original source from local filesystem
# ---------------------------------------------------------------------------

async def source_fetch_executor(
    inp: SourceFetchInput,
    *,
    corpus_path: Optional[str] = None,
) -> dict:
    """Fetch original source content from the local corpus filesystem.

    Parameters
    ----------
    inp : SourceFetchInput
        source_id, retrieval_type, offset, length, include_metadata flags.
    corpus_path : str or None
        Root directory of the local document corpus.
    """
    t0 = time.monotonic()

    try:
        if corpus_path is None:
            logger.warning("source_fetch_no_corpus_path")
            return SourceFetchOutput(
                source=None,
                fetch_time_ms=_now_ms(t0),
                retrieval_method="local_corpus",
            ).model_dump()

        # --- Resolve source_id to a file path ---
        source_path: Optional[Path] = None
        retrieval_method = "local_corpus"
        root = Path(corpus_path)

        if inp.retrieval_type == "corpus":
            # source_id is treated as a relative path or filename within the corpus
            candidate = root / inp.source_id
            if candidate.exists() and candidate.is_file():
                source_path = candidate
            else:
                # Try a recursive glob for partial matches
                matches = list(root.rglob(inp.source_id))
                if not matches:
                    matches = list(root.rglob(f"*{inp.source_id}*"))
                if matches:
                    source_path = matches[0]

        elif inp.retrieval_type == "file":
            source_path = Path(inp.source_id)
            if not source_path.is_absolute():
                source_path = root / inp.source_id
            if not source_path.exists():
                source_path = None

        elif inp.retrieval_type == "url":
            # URL sources are not fetched from the local corpus; this would
            # require an HTTP client.  Return a hint in the output.
            elapsed = _now_ms(t0)
            return SourceFetchOutput(
                source=SourceContent(
                    source_id=inp.source_id,
                    content=f"[URL source: {inp.source_id} — use external HTTP fetch]",
                    total_length=0,
                    content_type="text/plain",
                    metadata={"retrieval_type": "url", "resolved": False},
                ),
                fetch_time_ms=elapsed,
                retrieval_method="http_hint",
            ).model_dump()

        if source_path is None or not source_path.exists():
            elapsed = _now_ms(t0)
            return SourceFetchOutput(
                source=None,
                fetch_time_ms=elapsed,
                retrieval_method="local_corpus",
            ).model_dump()

        # --- Read the file with offset/length slicing ---
        try:
            full_content = source_path.read_text(encoding="utf-8", errors="replace")
        except Exception:
            try:
                full_content = source_path.read_bytes().decode("latin-1", errors="replace")
            except Exception:
                elapsed = _now_ms(t0)
                return SourceFetchOutput(
                    source=None,
                    fetch_time_ms=elapsed,
                    retrieval_method="local_corpus",
                ).model_dump()

        total_length = len(full_content)
        start = max(0, inp.offset)
        end = min(total_length, start + inp.length) if inp.length else total_length
        sliced = full_content[start:end]

        # --- Gather metadata ---
        metadata: Dict[str, Any] = {}
        if inp.include_metadata:
            stat = source_path.stat()
            metadata = {
                "file_size": stat.st_size,
                "file_type": source_path.suffix.lstrip("."),
                "last_modified": stat.st_mtime,
                "relative_path": str(source_path.relative_to(root)) if source_path.is_relative_to(root) else str(source_path),
            }

        # Infer content type from extension
        suffix = source_path.suffix.lower()
        content_type_map = {
            ".pdf": "application/pdf",
            ".html": "text/html",
            ".htm": "text/html",
            ".json": "application/json",
            ".xml": "application/xml",
            ".md": "text/markdown",
            ".csv": "text/csv",
        }
        content_type = content_type_map.get(suffix, "text/plain")

        elapsed = _now_ms(t0)
        logger.info(
            "source_fetch_complete",
            source_id=inp.source_id,
            total_length=total_length,
            slice_length=len(sliced),
            elapsed_ms=round(elapsed, 2),
        )
        return SourceFetchOutput(
            source=SourceContent(
                source_id=inp.source_id,
                content=sliced,
                total_length=total_length,
                content_type=content_type,
                metadata=metadata if inp.include_metadata else {},
            ),
            fetch_time_ms=elapsed,
            retrieval_method=retrieval_method,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("source_fetch_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return SourceFetchOutput(
            source=None,
            fetch_time_ms=elapsed,
            retrieval_method="local_corpus",
        ).model_dump()


# ---------------------------------------------------------------------------
# 6. contradiction_check — Detect logical conflicts between claims
# ---------------------------------------------------------------------------

# Simple negation marker patterns for the rule-based fallback.
_NEGATION_PATTERNS = [
    (" is not ", " is "),
    (" does not ", " does "),
    (" did not ", " did "),
    (" was not ", " was "),
    (" never ", " always "),
    (" false", " true"),
    (" incorrect", " correct"),
    (" denied", " confirmed"),
    (" no evidence", " evidence"),
]


def _rule_based_contradiction_check(
    claim_ids: List[str],
    claim_texts: Dict[str, str],
) -> List[ClaimPairContradiction]:
    """Simple rule-based contradiction detection using negation markers.

    Compares pairs of claims.  If one claim appears to be the negation of
    the other (based on simple text pattern matching), flags it as a weak
    contradiction.
    """
    results: List[ClaimPairContradiction] = []
    cids = list(claim_ids)

    for i in range(len(cids)):
        for j in range(i + 1, len(cids)):
            text_a = claim_texts.get(cids[i], "").lower()
            text_b = claim_texts.get(cids[j], "").lower()

            level = ContradictionLevel.NONE
            explanation = ""

            # Check for direct negation markers
            for neg_pat, pos_pat in _NEGATION_PATTERNS:
                # A negates B pattern
                if neg_pat in text_a and pos_pat in text_b:
                    level = ContradictionLevel.WEAK
                    explanation = (
                        f"Claim '{cids[i]}' contains '{neg_pat.strip()}' while "
                        f"'{cids[j]}' contains '{pos_pat.strip()}', possible negation."
                    )
                    break
                elif neg_pat in text_b and pos_pat in text_a:
                    level = ContradictionLevel.WEAK
                    explanation = (
                        f"Claim '{cids[j]}' contains '{neg_pat.strip()}' while "
                        f"'{cids[i]}' contains '{pos_pat.strip()}', possible negation."
                    )
                    break

            if level != ContradictionLevel.NONE:
                results.append(ClaimPairContradiction(
                    claim_a_id=cids[i],
                    claim_b_id=cids[j],
                    level=level,
                    explanation=explanation,
                    confidence=0.4,
                ))

    return results


async def contradiction_check_executor(
    inp: ContradictionCheckInput,
    *,
    model_router=None,
) -> dict:
    """Check a set of claims for logical contradictions.

    Supports both LLM-based checking (via ModelRouter) and rule-based
    fallback (negation marker heuristics).  The ``check_method`` input
    field selects which approach to use (``llm``, ``rule_based``, or
    ``both``).

    Parameters
    ----------
    inp : ContradictionCheckInput
        claim_ids, check_method, optional model_alias, include_explanation.
    model_router : ModelRouter or None
        The task-aware model router for LLM-based checking.
    """
    t0 = time.monotonic()
    checked_pairs = 0
    contradictions: List[ClaimPairContradiction] = []

    try:
        cids = inp.claim_ids
        if len(cids) < 2:
            elapsed = _now_ms(t0)
            return ContradictionCheckOutput(
                contradictions=[],
                has_any_contradiction=False,
                check_time_ms=elapsed,
                checked_pairs=0,
            ).model_dump()

        num_pairs = len(cids) * (len(cids) - 1) // 2

        # --- Rule-based check ---
        if inp.check_method in ("rule_based", "both"):
            # We need claim text to do rule-based.  Without a driver or claim
            # store, we operate on claim IDs as proxies (the caller should
            # provide claim bodies via an external claim store, but here we
            # use a lightweight heuristic that treats claim IDs as content).
            # In practice this would be wired to the graph adapter.
            claim_texts: Dict[str, str] = {}
            # Use claim IDs themselves as text proxies for the rule check
            for cid in cids:
                claim_texts[cid] = cid

            rb_results = _rule_based_contradiction_check(cids, claim_texts)
            contradictions.extend(rb_results)
            if inp.check_method == "rule_based":
                checked_pairs = num_pairs

        # --- LLM-based check ---
        if inp.check_method in ("llm", "both"):
            if model_router is not None:
                try:
                    prompt = (
                        "You are a contradiction detector.  Given the following "
                        "claim IDs, determine if any pair of claims logically "
                        "contradicts each other.  Respond with a JSON array of "
                        "objects with keys: claim_a_id, claim_b_id, level "
                        "(none, weak, strong, direct), explanation.\n\n"
                        "Claim IDs:\n"
                    )
                    for cid in cids:
                        prompt += f"- {cid}\n"

                    messages = [{"role": "user", "content": prompt}]

                    from oracle.llm_client import ChatResponse
                    resp: ChatResponse = await model_router.route(
                        task_description="contradiction detection between claims",
                        messages=messages,
                        temperature=0.0,
                        max_tokens=1024,
                    )

                    # Try to parse JSON from the response
                    import json as _json
                    try:
                        parsed = _json.loads(resp.content)
                        if isinstance(parsed, list):
                            for entry in parsed:
                                if isinstance(entry, dict):
                                    level_str = entry.get("level", "none")
                                    try:
                                        level = ContradictionLevel(level_str)
                                    except ValueError:
                                        level = ContradictionLevel.NONE
                                    if level != ContradictionLevel.NONE:
                                        contradictions.append(ClaimPairContradiction(
                                            claim_a_id=str(entry.get("claim_a_id", "")),
                                            claim_b_id=str(entry.get("claim_b_id", "")),
                                            level=level,
                                            explanation=entry.get("explanation") if inp.include_explanation else None,
                                            confidence=float(entry.get("confidence", 0.7)),
                                        ))
                    except (_json.JSONDecodeError, TypeError):
                        logger.warning("contradiction_llm_parse_failed", content=resp.content[:200])
                except Exception as exc:
                    logger.warning("contradiction_llm_failed", error=str(exc))

            if inp.check_method == "llm":
                checked_pairs = num_pairs

        # Deduplicate
        seen_pairs: set = set()
        deduped: List[ClaimPairContradiction] = []
        for c in contradictions:
            pair_key = tuple(sorted([c.claim_a_id, c.claim_b_id]))
            if pair_key not in seen_pairs:
                seen_pairs.add(pair_key)
                deduped.append(c)
        contradictions = deduped

        has_any = any(c.level != ContradictionLevel.NONE for c in contradictions)
        elapsed = _now_ms(t0)
        logger.info(
            "contradiction_check_complete",
            claim_count=len(cids),
            contradiction_count=len(contradictions),
            has_any=has_any,
            elapsed_ms=round(elapsed, 2),
        )
        return ContradictionCheckOutput(
            contradictions=contradictions,
            has_any_contradiction=has_any,
            check_time_ms=elapsed,
            checked_pairs=checked_pairs or num_pairs,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("contradiction_check_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return ContradictionCheckOutput(
            contradictions=[],
            has_any_contradiction=False,
            check_time_ms=elapsed,
            checked_pairs=0,
        ).model_dump()


# ---------------------------------------------------------------------------
# 7. model_call — Route LLM requests through the ModelRouter
# ---------------------------------------------------------------------------

async def model_call_executor(
    inp: ModelCallInput,
    *,
    model_router=None,
) -> dict:
    """Route a model call through the task-aware ModelRouter.

    Parameters
    ----------
    inp : ModelCallInput
        messages, task_class, model_alias, max_tokens, temperature, stream,
        timeout_seconds, structured_output_schema.
    model_router : ModelRouter or None
        The task-aware model router.  When None (or when no models are
        available), returns a result with ``model_used='none'``.
    """
    t0 = time.monotonic()

    try:
        if model_router is None:
            logger.warning("model_call_no_router")
            return ModelCallOutput(
                choices=[
                    ModelChoice(
                        index=0,
                        message=LLMMessage(
                            role=MessageRole.ASSISTANT,
                            content="[no model router wired — model_used='none']",
                        ),
                        finish_reason="stop",
                    )
                ],
                usage=None,
                model_used="none",
                fallback_chain=[],
                call_time_ms=_now_ms(t0),
            ).model_dump()

        # --- Build task description for routing ---
        task_description = inp.task_class or "unknown"
        if inp.messages:
            # Use the last user message content as additional task context
            for msg in reversed(inp.messages):
                if msg.role == MessageRole.USER:
                    task_description = f"{task_description}: {msg.content[:200]}"
                    break

        # --- Build messages in dict format for ModelRouter.route ---
        messages: List[Dict[str, str]] = []
        for msg in inp.messages:
            messages.append({"role": msg.role.value, "content": msg.content})

        # --- Structured output: inject json_object response_format ---
        extra: Dict[str, Any] = {}
        if inp.structured_output_schema is not None:
            extra["response_format"] = {
                "type": "json_object",
                "schema": inp.structured_output_schema,
            }

        try:
            from oracle.llm_client import ChatResponse
            resp: ChatResponse = await model_router.route(
                task_description=task_description,
                messages=messages,
                temperature=inp.temperature,
                max_tokens=inp.max_tokens,
                **extra,
            )

            elapsed = _now_ms(t0)
            usage = None
            if resp.usage:
                usage = ModelUsage(
                    prompt_tokens=_safe_int(resp.usage.get("prompt_tokens", 0)),
                    completion_tokens=_safe_int(resp.usage.get("completion_tokens", 0)),
                    total_tokens=_safe_int(resp.usage.get("total_tokens", 0)),
                )

            fallback_chain: List[str] = []
            if hasattr(model_router, "call_log") and model_router.call_log:
                last_call = model_router.call_log[-1]
                fallback_chain = last_call.models_tried

            logger.info(
                "model_call_complete",
                model=resp.model,
                tokens=resp.usage.get("total_tokens", 0) if resp.usage else 0,
                elapsed_ms=round(elapsed, 2),
            )
            return ModelCallOutput(
                choices=[
                    ModelChoice(
                        index=0,
                        message=LLMMessage(
                            role=MessageRole.ASSISTANT,
                            content=resp.content,
                        ),
                        finish_reason=resp.finish_reason or "stop",
                    )
                ],
                usage=usage,
                model_used=resp.model,
                fallback_chain=fallback_chain,
                call_time_ms=elapsed,
            ).model_dump()

        except Exception as exc:
            elapsed = _now_ms(t0)
            logger.warning("model_call_route_failed", error=str(exc))
            return ModelCallOutput(
                choices=[
                    ModelChoice(
                        index=0,
                        message=LLMMessage(
                            role=MessageRole.ASSISTANT,
                            content=f"[model routing failed: {exc}]",
                        ),
                        finish_reason="error",
                    )
                ],
                usage=None,
                model_used="none",
                fallback_chain=[],
                call_time_ms=elapsed,
            ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("model_call_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        return ModelCallOutput(
            choices=[
                ModelChoice(
                    index=0,
                    message=LLMMessage(
                        role=MessageRole.ASSISTANT,
                        content=f"[model_call executor error: {exc}]",
                    ),
                    finish_reason="error",
                )
            ],
            usage=None,
            model_used="none",
            fallback_chain=[],
            call_time_ms=elapsed,
        ).model_dump()


# ---------------------------------------------------------------------------
# 8. report_note — Append structured note to investigation report
# ---------------------------------------------------------------------------

async def report_note_executor(
    inp: ReportNoteInput,
    *,
    ledger=None,
) -> dict:
    """Store a structured report note via the PostgreSQL ledger.

    Parameters
    ----------
    inp : ReportNoteInput
        note_type, title, content, optional claim/evidence/source IDs,
        confidence, and tags.
    ledger : IngestionLedger or None
        The PostgreSQL-backed ingestion ledger.  Uses its connection pool
        to persist the note in a ``report_notes`` table.
    """
    t0 = time.monotonic()
    note_id = uuid.uuid4().hex[:12]

    try:
        if ledger is None:
            logger.warning("report_note_no_ledger")
            return ReportNoteOutput(
                note_id=note_id,
                note_type=inp.note_type.value if isinstance(inp.note_type, NoteType) else str(inp.note_type),
                title=inp.title,
                stored=False,
                storage_time_ms=_now_ms(t0),
            ).model_dump()

        import json as _json

        note_type_str = inp.note_type.value if isinstance(inp.note_type, NoteType) else str(inp.note_type)

        # Use the ledger's connection pool to store the note.
        # The ledger may not expose its pool publicly, so we try the
        # internal _pool attribute, then degrade gracefully on failure.
        pool = getattr(ledger, "_pool", None)
        if pool is None:
            logger.warning("report_note_no_pool_access")
            return ReportNoteOutput(
                note_id=note_id,
                note_type=note_type_str,
                title=inp.title,
                stored=False,
                storage_time_ms=_now_ms(t0),
            ).model_dump()

        # --- Ensure the report_notes table exists ---
        create_ddl = """
        CREATE TABLE IF NOT EXISTS report_notes (
            note_id         TEXT PRIMARY KEY,
            note_type       TEXT NOT NULL,
            title           TEXT NOT NULL,
            content         TEXT NOT NULL DEFAULT '',
            claim_ids       JSONB NOT NULL DEFAULT '[]',
            evidence_ids    JSONB NOT NULL DEFAULT '[]',
            source_ids      JSONB NOT NULL DEFAULT '[]',
            confidence      REAL NOT NULL DEFAULT 0.5,
            tags            JSONB NOT NULL DEFAULT '[]',
            created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_report_notes_type ON report_notes(note_type);
        CREATE INDEX IF NOT EXISTS idx_report_notes_created ON report_notes(created_at);
        """

        async with pool.connection() as conn:
            # Run DDL via a simple cursor
            import psycopg
            cur = conn.cursor()
            await cur.execute(create_ddl)
            await conn.commit()

            # Insert the note
            await cur.execute(
                """
                INSERT INTO report_notes
                    (note_id, note_type, title, content, claim_ids, evidence_ids,
                     source_ids, confidence, tags)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (note_id) DO UPDATE
                    SET title = EXCLUDED.title,
                        content = EXCLUDED.content,
                        confidence = EXCLUDED.confidence,
                        tags = EXCLUDED.tags,
                        updated_at = NOW()
                """,
                (
                    note_id,
                    note_type_str,
                    inp.title,
                    inp.content,
                    _json.dumps(inp.claim_ids or []),
                    _json.dumps(inp.evidence_ids or []),
                    _json.dumps(inp.source_ids or []),
                    inp.confidence,
                    _json.dumps(inp.tags or []),
                ),
            )
            await conn.commit()

        elapsed = _now_ms(t0)
        logger.info(
            "report_note_stored",
            note_id=note_id,
            note_type=note_type_str,
            title=inp.title,
            elapsed_ms=round(elapsed, 2),
        )
        return ReportNoteOutput(
            note_id=note_id,
            note_type=note_type_str,
            title=inp.title,
            stored=True,
            storage_time_ms=elapsed,
        ).model_dump()

    except Exception as exc:
        elapsed = _now_ms(t0)
        logger.error("report_note_failed", error=str(exc), elapsed_ms=round(elapsed, 2))
        note_type_str = inp.note_type.value if isinstance(inp.note_type, NoteType) else str(inp.note_type)
        return ReportNoteOutput(
            note_id=note_id,
            note_type=note_type_str,
            title=inp.title,
            stored=False,
            storage_time_ms=elapsed,
        ).model_dump()


# ---------------------------------------------------------------------------
# wire_all_executors — inject backends into the tool registry
# ---------------------------------------------------------------------------

def wire_all_executors(
    registry,
    **backends: Any,
) -> None:
    """Wire all 8 real executor functions into a ToolRegistry.

    Uses ``functools.partial`` to bind backend dependencies to each executor
    callable so they receive the correct keyword arguments at invocation time.

    Parameters
    ----------
    registry : ToolRegistry
        The tool registry to wire executors into.
    **backends
        Keyword backend dependencies:

        - ``driver`` : GraphDatabaseAdapter — FalkorDB/Neo4j adapter.
        - ``qdrant_client`` : AsyncQdrantClient — Qdrant search client.
        - ``embedding_url`` : str — TEI embedding service URL.
        - ``model_router`` : ModelRouter — task-aware LLM router.
        - ``corpus_path`` : str — local document corpus root directory.
        - ``ledger`` : IngestionLedger — PostgreSQL ingestion ledger.
    """
    driver = backends.get("driver")
    qdrant_client = backends.get("qdrant_client")
    embedding_url = backends.get("embedding_url")
    model_router = backends.get("model_router")
    corpus_path = backends.get("corpus_path")
    ledger = backends.get("ledger")

    registry.register_executor(
        "graph_search",
        functools.partial(graph_search_executor, driver=driver),
    )
    registry.register_executor(
        "vector_search",
        functools.partial(vector_search_executor,
                         qdrant_client=qdrant_client,
                         embedding_url=embedding_url),
    )
    registry.register_executor(
        "entity_lookup",
        functools.partial(entity_lookup_executor, driver=driver),
    )
    registry.register_executor(
        "claim_trace",
        functools.partial(claim_trace_executor, driver=driver),
    )
    registry.register_executor(
        "source_fetch",
        functools.partial(source_fetch_executor, corpus_path=corpus_path),
    )
    registry.register_executor(
        "contradiction_check",
        functools.partial(contradiction_check_executor, model_router=model_router),
    )
    registry.register_executor(
        "model_call",
        functools.partial(model_call_executor, model_router=model_router),
    )
    registry.register_executor(
        "report_note",
        functools.partial(report_note_executor, ledger=ledger),
    )

    # Log which backends were wired and which are missing.
    backend_status = {
        "driver": driver is not None,
        "qdrant_client": qdrant_client is not None,
        "embedding_url": embedding_url is not None,
        "model_router": model_router is not None,
        "corpus_path": corpus_path is not None,
        "ledger": ledger is not None,
    }
    logger.info("executors_wired", **backend_status)
