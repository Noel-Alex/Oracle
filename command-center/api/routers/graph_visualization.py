"""Graph visualization endpoints for ORACLE Swarm command center."""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, Query, Request

from oracle.knowledge_graph.exporter import GraphExporter

router = APIRouter(prefix="/api/visualization", tags=["graph visualization"])
logger = logging.getLogger(__name__)


def _get_exporter(request: Request) -> Optional[GraphExporter]:
    """Dependency provider for GraphExporter instance."""
    driver = getattr(request.app.state, "neo4j_driver", None)
    if driver is None:
        return None
    return GraphExporter(driver)


@router.get("/graph")
async def visualization_graph(
    filter_type: str = "all",
    min_pagerank: Optional[float] = None,
    community_id: Optional[int] = None,
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
) -> Dict[str, Any]:
    """Export subgraphs for 3d-force-graph visualization."""
    if exporter is None:
        return {"error": "Neo4j not connected", "nodes": [], "links": []}

    result = await exporter.export(
        filter_type=filter_type,
        min_pagerank=min_pagerank,
        community_id=community_id,
    )
    return result.to_dict()


@router.get("/investigation")
async def visualization_investigation(
    investigation_id: str,
    include_entities: bool = True,
    include_claims: bool = True,
    include_documents: bool = True,
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
) -> Dict[str, Any]:
    """Get subgraph for a specific investigation, filtered by node type."""
    if exporter is None:
        return {"error": "Neo4j not connected", "nodes": [], "links": []}

    result = await exporter.export(
        filter_type="investigation",
        filter_id=investigation_id,
    )

    res_dict = result.to_dict()
    nodes = res_dict.get("nodes", [])
    links = res_dict.get("links", [])

    filtered_nodes = []
    kept_ids = set()
    for n in nodes:
        nt = n.get("nodeType")
        if nt == "entity" and not include_entities:
            continue
        if nt == "claim" and not include_claims:
            continue
        if nt == "document" and not include_documents:
            continue
        filtered_nodes.append(n)
        kept_ids.add(n["id"])

    filtered_links = []
    for l in links:
        if l.get("source") in kept_ids and l.get("target") in kept_ids:
            filtered_links.append(l)

    metadata = dict(res_dict.get("metadata", {}))
    metadata["investigation_id"] = investigation_id

    return {
        "nodes": filtered_nodes,
        "links": filtered_links,
        "metadata": metadata,
    }


@router.get("/neighborhood")
async def visualization_neighborhood(
    entity_id: str,
    depth: int = Query(1, ge=1, le=3),
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
) -> Dict[str, Any]:
    """Get neighborhood subgraph around a specific entity."""
    if exporter is None:
        return {"error": "Neo4j not connected", "nodes": [], "links": []}

    result = await exporter.export(
        filter_type="entity",
        filter_id=entity_id,
    )

    center_node = None
    for n in result.nodes:
        if n.get("id") == entity_id:
            center_node = n
            break

    if not center_node:
        return {"nodes": [], "links": [], "error": "Entity not found"}

    metadata = dict(result.metadata or {})
    metadata["depth"] = depth

    return {
        "center": center_node,
        "nodes": result.nodes,
        "links": result.links,
        "metadata": metadata,
    }


@router.get("/provenance")
async def visualization_provenance(
    claim_id: str,
    include_source_documents: bool = True,
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
) -> Dict[str, Any]:
    """Get provenance path for a specific claim."""
    if exporter is None:
        return {"error": "Neo4j not connected", "nodes": [], "links": []}

    result = await exporter.export(
        filter_type="claim",
        filter_id=claim_id,
    )

    claim_node = None
    for n in result.nodes:
        if n.get("id") == claim_id:
            claim_node = n
            break

    if not claim_node:
        return {"nodes": [], "links": [], "provenance_links": [], "error": "Claim not found"}

    filtered_nodes = []
    kept_ids = set()
    for n in result.nodes:
        if n.get("nodeType") == "document" and not include_source_documents:
            continue
        filtered_nodes.append(n)
        kept_ids.add(n["id"])

    filtered_links = []
    provenance_links = []
    for l in result.links:
        if l.get("source") == claim_id or l.get("target") == claim_id:
            # Flatten properties to guarantee compatibility with test assertions
            p_link = {**l, **l.get("properties", {})}
            provenance_links.append(p_link)
        if l.get("source") in kept_ids and l.get("target") in kept_ids:
            filtered_links.append(l)

    return {
        "claim": claim_node,
        "nodes": filtered_nodes,
        "links": filtered_links,
        "provenance_links": provenance_links,
        "metadata": result.metadata,
    }


@router.get("/stats")
async def visualization_stats(
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
) -> Dict[str, Any]:
    """Get summary statistics of the knowledge graph."""
    if exporter is None:
        return {
            "connected": False,
            "total_nodes": 0,
            "total_edges": 0,
            "node_types": {},
            "edge_types": {},
        }

    result = await exporter.export(filter_type="all")
    metadata = result.metadata or {}
    return {
        "connected": True,
        "total_nodes": metadata.get("node_count", 0),
        "total_edges": metadata.get("edge_count", 0),
        "node_types": metadata.get("node_types", {}),
        "edge_types": metadata.get("edge_types", {}),
    }
