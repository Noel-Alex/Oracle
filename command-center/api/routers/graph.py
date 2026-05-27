"""REST route handlers for knowledge graph data (FalkorDB or Neo4j)."""

import logging
from fastapi import APIRouter, HTTPException, Depends, Request
from typing import Optional

router = APIRouter(prefix="/api/graph", tags=["graph"])
logger = logging.getLogger(__name__)

from models.graph import GraphHealthStatus, GraphData, GraphSummary, GraphNode, GraphEdge
from oracle.knowledge_graph.exporter import GraphExporter

def _get_exporter(request: Request) -> Optional[GraphExporter]:
    """Dependency provider for GraphExporter instance."""
    driver = getattr(request.app.state, "neo4j_driver", None)
    if driver is None:
        return None
    return GraphExporter(driver)

@router.get("/health", response_model=GraphHealthStatus)
async def health(request: Request):
    driver = getattr(request.app.state, "neo4j_driver", None)
    if driver is None:
        return GraphHealthStatus(connected=False, uri="", error="No graph database connected")

    # Check if falkordb or neo4j
    db_type = "FalkorDB" if "FalkorDB" in type(driver).__name__ else "Neo4j"
    uri_str = f"falkordb://{driver.host}:{driver.port}" if db_type == "FalkorDB" else "neo4j://..."
    return GraphHealthStatus(connected=True, uri=uri_str, version=db_type)

@router.get("/export", response_model=GraphData)
async def export_graph(exporter: Optional[GraphExporter] = Depends(_get_exporter)):
    if exporter is None:
        return GraphData()

    try:
        # Run export_all or export
        result = await exporter.export(filter_type="all")

        # Convert exporter result (which has 'nodes' and 'links') to GraphData (which has 'nodes' and 'edges')
        nodes = []
        for n in result.nodes:
            # Map Neo4j node labels or fall back to nodeType capitalized
            labels = n.get("labels") or [n.get("nodeType", "Entity").capitalize()]
            nodes.append(GraphNode(
                id=n["id"],
                labels=labels,
                properties=n.get("properties") or {}
            ))

        edges = []
        for l in result.links:
            edges.append(GraphEdge(
                id=f"{l['source']}-{l['target']}-{l.get('type')}",
                type=l.get("type", "RELATED_TO"),
                source=l["source"],
                target=l["target"],
                properties=l.get("properties") or {}
            ))

        return GraphData(
            nodes=nodes,
            edges=edges,
            total_nodes=len(nodes),
            total_edges=len(edges)
        )
    except Exception as e:
        logger.error(f"Failed to export graph: {e}")
        return GraphData()

@router.get("/summary", response_model=GraphSummary)
async def graph_summary(exporter: Optional[GraphExporter] = Depends(_get_exporter)):
    if exporter is None:
        return GraphSummary()

    try:
        result = await exporter.export(filter_type="all")
        metadata = result.metadata or {}

        nodes = result.nodes
        links = result.links

        # Determine top entities by node connections count (degree)
        degrees = {}
        for l in links:
            s, t = l["source"], l["target"]
            degrees[s] = degrees.get(s, 0) + 1
            degrees[t] = degrees.get(t, 0) + 1

        top_entities = []
        for n in nodes:
            node_id = n["id"]
            if n.get("nodeType") == "entity":
                degree = degrees.get(node_id, 0)
                top_entities.append({
                    "name": n.get("label", node_id),
                    "type": n.get("properties", {}).get("entity_type", "Entity"),
                    "degree": degree
                })

        top_entities.sort(key=lambda x: x["degree"], reverse=True)

        return GraphSummary(
            total_nodes=len(nodes),
            total_edges=len(links),
            node_types=metadata.get("node_types") or {},
            edge_types=metadata.get("edge_types") or {},
            top_entities=top_entities[:5]
        )
    except Exception as e:
        logger.error(f"Failed to get graph summary: {e}")
        return GraphSummary()

@router.post("/query")
async def query_graph():
    raise HTTPException(503, "Custom queries disabled")
