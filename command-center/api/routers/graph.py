"""REST route handlers for knowledge graph data (FalkorDB or Neo4j)."""

import logging
import math
from io import BytesIO
from fastapi import APIRouter, HTTPException, Depends, Request, Query
from fastapi.responses import StreamingResponse
from typing import Optional

router = APIRouter(prefix="/api/graph", tags=["graph"])
logger = logging.getLogger(__name__)

# ── Community palette (must match the frontend) ───────────────────────
_COMMUNITY_PALETTE = [
    "#7c6aef", "#34d399", "#22d3ee", "#fbbf24", "#fb7185", "#a78bfa",
    "#f472b6", "#f59e0b", "#06b6d4", "#f97316", "#8b5cf6", "#ec4899",
    "#6366f1", "#10b981", "#f43f5e", "#14b8a6", "#e11d48", "#a3e635",
    "#2dd4bf", "#d946ef", "#0ea5e9", "#84cc16", "#f97316", "#38bdf8",
]

_EDGE_COLORS = {
    "CONTAINS": (59, 104, 140),
    "MENTIONED_IN": (124, 106, 239),
    "RELATES_TO": (34, 211, 238),
    "SUPPORTS": (52, 211, 153),
    "REFUTES": (251, 113, 133),
    "PART_OF": (167, 139, 250),
    "DERIVED_FROM": (245, 158, 11),
    "LINKED_TO": (148, 163, 184),
    "CITED_BY": (56, 189, 248),
}

_TYPE_COLORS = {
    "Entity": (124, 106, 239),
    "Source": (52, 211, 153),
    "Chunk": (34, 211, 238),
    "Document": (251, 113, 133),
    "Claim": (251, 191, 36),
    "Investigation": (245, 158, 11),
    "Inference": (139, 92, 246),
}


def _hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Convert hex color like '#7c6aef' to (R, G, B) tuple."""
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

from models.graph import GraphHealthStatus, GraphData, GraphSummary, GraphNode, GraphEdge
from oracle.knowledge_graph.exporter import GraphExporter


def _get_exporter(request: Request) -> Optional[GraphExporter]:
    """Dependency provider for GraphExporter instance."""
    driver = getattr(request.app.state, "neo4j_driver", None)
    if driver is None:
        return None
    return GraphExporter(driver)


def _get_driver(request: Request):
    """Get the raw graph database adapter for direct queries."""
    return getattr(request.app.state, "neo4j_driver", None)


@router.get("/health", response_model=GraphHealthStatus)
async def health(request: Request):
    driver = _get_driver(request)
    if driver is None:
        return GraphHealthStatus(
            connected=False,
            uri="",
            error="No graph database connected. Ensure FalkorDB is running at FALKORDB_HOST:FALKORDB_PORT.",
        )

    db_type = "FalkorDB" if "FalkorDB" in type(driver).__name__ else "Neo4j"
    if db_type == "FalkorDB":
        uri_str = f"falkordb://{driver.host}:{driver.port}/{driver.graph_name}"
    else:
        uri_str = "neo4j://..."
    return GraphHealthStatus(connected=True, uri=uri_str, version=db_type)


async def _type_distributed_export(driver, total_limit: int = 800) -> dict:
    """Fetch a proportional sample across all node types from FalkorDB.

    This avoids the single-LIMIT problem where one type dominates
    (e.g. 500 chunks, 0 entities). Each type gets a fair share.
    """
    # Get total counts per type
    counts = {}
    for label in ["Document", "Chunk", "Entity", "Claim", "Investigation", "Inference", "Source"]:
        try:
            records = await driver.run_query(f"MATCH (n:{label}) RETURN count(n) as cnt")
            cnt = records[0].get("cnt", 0) if records else 0
            if cnt > 0:
                counts[label] = cnt
        except Exception:
            pass

    total_nodes = sum(counts.values())
    if total_nodes == 0:
        return {"nodes": [], "edges": [], "total": 0}

    # Distribute limit proportionally, but ensure each type gets at least 5
    nodes = []
    node_ids: set[str] = set()
    # Map FalkorDB internal node IDs → canonical property-based IDs.
    # Internal IDs are guaranteed unique even when property values collide
    # across node types (e.g. Chunk.document_id == Document.document_id).
    internal_to_canonical: dict[int, str] = {}

    for label, cnt in sorted(counts.items()):
        share = max(5, int(total_limit * cnt / total_nodes))
        share = min(share, cnt)
        try:
            id_field_map = {
                "Document": "document_id",
                "Chunk": "graph_id",
                "Entity": "entity_id",
                "Claim": "claim_id",
                "Investigation": "investigation_id",
                "Inference": "inference_id",
                "Source": "source_id",
            }
            id_field = id_field_map.get(label, "entity_id")
            query = f"MATCH (n:{label}) RETURN n, id(n) as _internal LIMIT {share}"
            records = await driver.run_query(query)
            for rec in records:
                n = rec.get("n", rec)
                internal_id = rec.get("_internal")
                if not isinstance(n, dict):
                    continue
                # Extract canonical ID from the node dict
                # Fallback chain: id_field → graph_id → name → type-specific fallbacks
                nid = n.get(id_field) or n.get("graph_id") or n.get("name") or n.get("entity_id", "")
                if not nid:
                    continue
                cid = str(nid)
                # Format node
                node_data = {
                    "id": cid,
                    "labels": [label],
                    "properties": {k: v for k, v in n.items()
                                   if v is not None and k not in ("id", "labels")},
                }
                # Use a readable property as label
                for name_key in ("name", "title", "text", "body"):
                    if name_key in n and n[name_key]:
                        node_data["properties"]["name"] = str(n[name_key])[:120]
                        break
                # Include pre-computed layout data if present
                if "viz_x" in n:
                    node_data["properties"]["viz_x"] = n["viz_x"]
                if "viz_y" in n:
                    node_data["properties"]["viz_y"] = n["viz_y"]
                if "viz_pagerank" in n:
                    node_data["properties"]["viz_pagerank"] = n["viz_pagerank"]
                if "viz_community" in n:
                    node_data["properties"]["viz_community"] = n["viz_community"]

                nodes.append(node_data)
                node_ids.add(cid)
                if internal_id is not None:
                    internal_to_canonical[int(internal_id)] = cid
        except Exception as e:
            logger.warning("Failed to fetch nodes for label %s: %s", label, e)

    # Fetch edges using FalkorDB internal node IDs for unambiguous endpoint
    # resolution.  Property-based matching breaks when two node types share a
    # property value (e.g. both Document and Chunk have document_id=X).
    edges = []
    if node_ids:
        try:
            # Filter to only nodes that have edges
            node_list = list(node_ids)
            edge_query = """
            MATCH (a)-[r]->(b)
            WHERE (a.document_id IN $ids OR a.graph_id IN $ids OR a.entity_id IN $ids
                OR a.claim_id IN $ids OR a.investigation_id IN $ids
                OR a.inference_id IN $ids OR a.source_id IN $ids)
              AND (b.document_id IN $ids OR b.graph_id IN $ids OR b.entity_id IN $ids
                OR b.claim_id IN $ids OR b.investigation_id IN $ids
                OR b.inference_id IN $ids OR b.source_id IN $ids)
            RETURN id(a) as src_internal, id(b) as tgt_internal, type(r) as rel_type
            LIMIT 20000
            """
            edge_records = await driver.run_query(edge_query, {"ids": node_list})
            seen_edges: set[tuple[str, str, str]] = set()

            for rec in edge_records:
                src_int = rec.get("src_internal")
                tgt_int = rec.get("tgt_internal")
                if src_int is None or tgt_int is None:
                    continue

                src = internal_to_canonical.get(int(src_int))
                tgt = internal_to_canonical.get(int(tgt_int))
                if src is None or tgt is None:
                    continue  # endpoint outside the sampled node set

                rel_type = str(rec.get("rel_type", "RELATED_TO"))
                key = (src, tgt, rel_type)
                if key in seen_edges:
                    continue
                seen_edges.add(key)

                edges.append({
                    "id": f"{src}-{tgt}-{rel_type}",
                    "type": rel_type,
                    "source": src,
                    "target": tgt,
                    "properties": {},
                })
        except Exception as e:
            logger.warning("Failed to fetch edges: %s", e)

    return {"nodes": nodes, "edges": edges, "total": total_nodes}


@router.get("/export", response_model=GraphData)
async def export_graph(
    request: Request,
    exporter: Optional[GraphExporter] = Depends(_get_exporter),
    limit: int = 800,
):
    driver = _get_driver(request)
    if driver is None:
        return GraphData(nodes=[], edges=[], total_nodes=0, total_edges=0)

    try:
        data = await _type_distributed_export(driver, total_limit=limit)

        nodes_out = []
        for n in data["nodes"]:
            node = GraphNode(
                id=n["id"],
                labels=n.get("labels", []),
                properties=n.get("properties", {}),
            )
            # Include pre-computed layout data if available
            props = n.get("properties", {})
            if "viz_x" in props:
                node.x = float(props["viz_x"])
            if "viz_y" in props:
                node.y = float(props["viz_y"])
            if "viz_pagerank" in props:
                node.pagerank = float(props["viz_pagerank"])
            if "viz_community" in props:
                node.community = int(props["viz_community"])
            nodes_out.append(node)

        edges_out = []
        for e in data["edges"]:
            edges_out.append(GraphEdge(
                id=e["id"],
                type=e["type"],
                source=e["source"],
                target=e["target"],
                properties=e.get("properties", {}),
            ))

        return GraphData(
            nodes=nodes_out,
            edges=edges_out,
            total_nodes=data["total"],
            total_edges=len(edges_out),
        )
    except Exception as e:
        logger.error("Failed to export graph: %s", e)
        return GraphData(nodes=[], edges=[], total_nodes=0, total_edges=0)


@router.get("/summary", response_model=GraphSummary)
async def graph_summary(request: Request):
    driver = _get_driver(request)
    if driver is None:
        return GraphSummary(
            total_nodes=0, total_edges=0,
            node_types={}, edge_types={}, top_entities=[],
        )

    try:
        # Get counts directly from FalkorDB
        node_types: dict[str, int] = {}
        total_nodes = 0
        for label in ["Document", "Chunk", "Entity", "Claim", "Investigation", "Inference", "Source"]:
            try:
                records = await driver.run_query(f"MATCH (n:{label}) RETURN count(n) as cnt")
                cnt = records[0].get("cnt", 0) if records else 0
                if cnt > 0:
                    node_types[label.lower()] = cnt
                    total_nodes += cnt
            except Exception:
                pass

        edge_types: dict[str, int] = {}
        total_edges = 0
        for rel in ["CONTAINS", "MENTIONED_IN", "RELATES_TO", "SUPPORTS",
                     "REFUTES", "PART_OF", "DERIVED_FROM", "LINKED_TO", "CITED_BY"]:
            try:
                records = await driver.run_query(f"MATCH ()-[r:{rel}]->() RETURN count(r) as cnt")
                cnt = records[0].get("cnt", 0) if records else 0
                if cnt > 0:
                    edge_types[rel] = cnt
                    total_edges += cnt
            except Exception:
                pass

        # Top entities by degree
        top_entities = []
        try:
            records = await driver.run_query(
                "MATCH (e:Entity)-[r]-() RETURN e.name as name, e.entity_id as id, "
                "e.entity_type as type, count(r) as degree "
                "ORDER BY degree DESC LIMIT 10"
            )
            for rec in records:
                top_entities.append({
                    "id": str(rec.get("id", "")),
                    "name": str(rec.get("name", rec.get("id", "unknown"))),
                    "type": str(rec.get("type", "entity")),
                    "degree": int(rec.get("degree", 0)),
                })
        except Exception as e:
            logger.warning("Top entities query failed: %s", e)

        return GraphSummary(
            total_nodes=total_nodes,
            total_edges=total_edges,
            node_types=node_types,
            edge_types=edge_types,
            top_entities=top_entities,
        )
    except Exception as e:
        logger.error("Failed to get graph summary: %s", e)
        return GraphSummary(
            total_nodes=0, total_edges=0,
            node_types={}, edge_types={}, top_entities=[],
        )


@router.post("/query")
async def query_graph():
    raise HTTPException(503, "Custom queries disabled")


@router.get("/render")
async def render_graph(
    request: Request,
    width: int = Query(default=3840, ge=640, le=7680),
    height: int = Query(default=2160, ge=360, le=4320),
    bg: str = Query(default="dark"),
):
    """Render the full knowledge graph as a PNG using server-side Pillow.

    Fetches all nodes with pre-computed viz_ coordinates and all edges,
    then draws circles and lines to produce a high-resolution image.
    """
    driver = _get_driver(request)
    if driver is None:
        raise HTTPException(503, "No graph database connected")

    try:
        # ── Fetch all nodes with viz_ coordinates ───────────────────
        all_nodes: list[dict] = []
        node_id_to_idx: dict[str, int] = {}

        for label in [
            "Document", "Chunk", "Entity", "Claim",
            "Investigation", "Inference", "Source",
        ]:
            try:
                query = f"MATCH (n:{label}) WHERE n.viz_x IS NOT NULL RETURN n, id(n) as _internal"
                records = await driver.run_query(query)
                for rec in records:
                    n = rec.get("n", rec)
                    internal = rec.get("_internal")
                    if not isinstance(n, dict):
                        continue
                    x = float(n.get("viz_x", 0.5))
                    y = float(n.get("viz_y", 0.5))
                    pr = float(n.get("viz_pagerank", 0))
                    comm = int(n.get("viz_community", 0))
                    cid = str(
                        n.get("document_id")
                        or n.get("graph_id")
                        or n.get("entity_id")
                        or n.get("claim_id")
                        or n.get("investigation_id")
                        or n.get("inference_id")
                        or n.get("source_id")
                        or ""
                    )
                    if not cid:
                        continue
                    is_chunk = label == "Chunk"
                    node_id_to_idx[cid] = len(all_nodes)
                    all_nodes.append({
                        "id": cid,
                        "label": label,
                        "x": x,
                        "y": y,
                        "pagerank": pr,
                        "community": comm,
                        "is_chunk": is_chunk,
                    })
                    if internal is not None:
                        node_id_to_idx[str(internal)] = len(all_nodes) - 1
            except Exception as e:
                logger.warning("render: label %s: %s", label, e)

        if not all_nodes:
            raise HTTPException(404, "No nodes with layout coordinates found. Run scripts/precompute_graph_layout.py first.")

        # ── Fetch all edges ─────────────────────────────────────────
        all_edges: list[tuple[int, int, str]] = []
        seen_edges: set[tuple[int, int, str]] = set()

        try:
            query = "MATCH (a)-[r]->(b) RETURN id(a) as src, id(b) as tgt, type(r) as rel_type"
            records = await driver.run_query(query)
            for rec in records:
                si = rec.get("src")
                ti = rec.get("tgt")
                if si is None or ti is None:
                    continue
                src_idx = node_id_to_idx.get(str(si))
                tgt_idx = node_id_to_idx.get(str(ti))
                if src_idx is None or tgt_idx is None:
                    continue
                rel = str(rec.get("rel_type", "RELATED_TO"))
                key = (src_idx, tgt_idx, rel)
                if key not in seen_edges:
                    seen_edges.add(key)
                    all_edges.append(key)
        except Exception as e:
            logger.error("render edges: %s", e)

        # ── Draw with Pillow ────────────────────────────────────────
        try:
            from PIL import Image, ImageDraw
        except ImportError:
            raise HTTPException(500, "Pillow not installed — run: pip install Pillow")

        bg_color = (13, 13, 20) if bg == "dark" else (255, 255, 255)
        img = Image.new("RGBA", (width, height), (*bg_color, 255))
        draw = ImageDraw.Draw(img)

        pad = int(min(width, height) * 0.04)
        plot_w = width - 2 * pad
        plot_h = height - 2 * pad

        def px_x(x: float) -> float:
            return pad + x * plot_w

        def px_y(y: float) -> float:
            # Invert y so graph (0,0) is bottom-left, image (0,0) is top-left
            return pad + (1.0 - y) * plot_h

        # ── Draw edges ──────────────────────────────────────────────
        for si, ti, rel_type in all_edges:
            src = all_nodes[si]
            tgt = all_nodes[ti]
            edge_rgb = _EDGE_COLORS.get(rel_type, (148, 163, 184))
            alpha = 40  # subtle
            draw.line(
                [(px_x(src["x"]), px_y(src["y"])), (px_x(tgt["x"]), px_y(tgt["y"]))],
                fill=(*edge_rgb, alpha),
                width=max(1, int(width / 1920)),
            )

        # ── Chunk nodes first (tiny dots, bottom layer) ─────────────
        for node in all_nodes:
            if not node["is_chunk"]:
                continue
            r = max(1, int(width / 960))
            x, y = px_x(node["x"]), px_y(node["y"])
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(34, 211, 238, 80))

        # ── Non-chunk nodes ─────────────────────────────────────────
        for node in all_nodes:
            if node["is_chunk"]:
                continue
            # Size by pagerank
            base_r = max(3, int(width / 480))
            pr_scale = 1.0 + node["pagerank"] * 60
            r = max(3, min(int(width / 120), int(base_r * pr_scale)))

            # Color by community
            comm = node.get("community", 0)
            palette_idx = comm % len(_COMMUNITY_PALETTE)
            rgb = _hex_to_rgb(_COMMUNITY_PALETTE[palette_idx])

            x, y = px_x(node["x"]), px_y(node["y"])
            # Outer glow (dimmer, larger)
            draw.ellipse(
                [x - r - 2, y - r - 2, x + r + 2, y + r + 2],
                fill=(*rgb, 30),
            )
            # Main dot
            draw.ellipse([x - r, y - r, x + r, y + r], fill=(*rgb, 220))

        # ── Encode PNG ──────────────────────────────────────────────
        buf = BytesIO()
        img.save(buf, format="PNG", optimize=True)
        buf.seek(0)

        return StreamingResponse(
            buf,
            media_type="image/png",
            headers={
                "Content-Disposition": "inline; filename=oracle-knowledge-graph.png",
                "Cache-Control": "public, max-age=3600",
            },
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("render_graph failed: %s", e)
        raise HTTPException(500, f"Render failed: {str(e)}")
