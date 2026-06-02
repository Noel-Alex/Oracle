#!/usr/bin/env python3
"""
Pre-compute spatial layout, PageRank, and communities for the FalkorDB
knowledge graph.  Writes viz_x, viz_y, viz_pagerank, viz_community back
to each node so the frontend can render without client-side physics.

Usage:
    python scripts/precompute_graph_layout.py [--force] [--iterations 50]
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Tuple

# Ensure oracle package is importable
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import networkx as nx

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("precompute_layout")

# ── FalkorDB connection helpers ──────────────────────────────────────────

FALKORDB_HOST = os.getenv("FALKORDB_HOST", "localhost")
FALKORDB_PORT = int(os.getenv("FALKORDB_PORT", "17379"))
FALKORDB_PASSWORD = os.getenv("FALKORDB_PASSWORD", "")
FALKORDB_GRAPH = os.getenv("FALKORDB_GRAPH_NAME", "oracle")

ID_FIELD_MAP: Dict[str, str] = {
    "Document": "document_id",
    "Chunk": "graph_id",
    "Entity": "entity_id",
    "Claim": "claim_id",
    "Investigation": "investigation_id",
    "Inference": "inference_id",
    "Source": "source_id",
}

ALL_LABELS = list(ID_FIELD_MAP.keys())
ALL_ID_FIELDS = tuple(ID_FIELD_MAP.values())


def _canonical_id(node_props: dict, known_label: str) -> str | None:
    """Extract the canonical property-based ID from a FalkorDB node dict."""
    idf = ID_FIELD_MAP.get(known_label)
    if idf and node_props.get(idf):
        return str(node_props[idf])
    return None


async def fetch_all_nodes(adapter) -> Tuple[List[dict], Dict[int, str]]:
    """Fetch every node from FalkorDB.  Returns (node_list, internal_id→canonical_id)."""
    internal_to_canonical: Dict[int, str] = {}
    nodes: List[dict] = []

    for label in ALL_LABELS:
        try:
            query = f"MATCH (n:{label}) RETURN n, id(n) as _internal"
            records = await adapter.run_query(query)
            for rec in records:
                n = rec.get("n", rec)
                internal = rec.get("_internal")
                if not isinstance(n, dict):
                    continue
                cid = _canonical_id(n, label)
                if not cid:
                    continue
                # Detect the actual label
                actual_labels = []
                if label in str(n):  # crude but works — the node IS this label
                    actual_labels.append(label)

                nodes.append({"id": cid, "labels": [label], "properties": dict(n)})
                if internal is not None:
                    internal_to_canonical[int(internal)] = cid
            logger.info("Fetched %d nodes for label %s", len([x for x in nodes if label in x.get("labels", [])]), label)
        except Exception as e:
            logger.warning("Label %s: %s", label, e)

    # Count unique canonical IDs (some nodes might match multiple labels)
    seen = set()
    unique = []
    for n in nodes:
        if n["id"] not in seen:
            seen.add(n["id"])
            unique.append(n)
    logger.info("Total unique nodes: %d (from %d raw)", len(unique), len(nodes))
    return unique, internal_to_canonical


async def fetch_all_edges(adapter, internal_to_canonical: Dict[int, str]) -> List[Tuple[str, str, str]]:
    """Fetch every edge and resolve endpoints to canonical IDs."""
    edges: List[Tuple[str, str, str]] = []
    seen: set = set()

    try:
        query = """
        MATCH (a)-[r]->(b)
        RETURN id(a) as src_internal, id(b) as tgt_internal, type(r) as rel_type
        """
        records = await adapter.run_query(query)
        for rec in records:
            src_i = rec.get("src_internal")
            tgt_i = rec.get("tgt_internal")
            if src_i is None or tgt_i is None:
                continue
            src = internal_to_canonical.get(int(src_i))
            tgt = internal_to_canonical.get(int(tgt_i))
            rel = str(rec.get("rel_type", "RELATED_TO"))
            if src and tgt:
                key = (src, tgt, rel)
                if key not in seen:
                    seen.add(key)
                    edges.append((src, tgt, rel))
    except Exception as e:
        logger.error("Failed to fetch edges: %s", e)

    logger.info("Fetched %d unique edges", len(edges))
    return edges


# ── Layout computation ────────────────────────────────────────────────────


def build_networkx_graph(
    nodes: List[dict],
    edges: List[Tuple[str, str, str]],
) -> nx.Graph:
    """Build a networkx graph from node/edge lists."""
    G = nx.Graph()
    for n in nodes:
        G.add_node(n["id"], labels=n.get("labels", []))

    for src, tgt, rel_type in edges:
        G.add_edge(src, tgt, type=rel_type)

    logger.info(
        "networkx graph: %d nodes, %d edges",
        G.number_of_nodes(),
        G.number_of_edges(),
    )
    return G


def compute_layout(G: nx.Graph, iterations: int = 50) -> Dict[str, Tuple[float, float]]:
    """Compute spring layout positions for all nodes.  Scale to [0,1]."""
    logger.info("Computing spring_layout (%d iterations)...", iterations)
    t0 = time.monotonic()

    # Use a multipartite-like approach: start with a circle layout,
    # then let spring_layout refine it.  This gives better global
    # separation than random init.
    pos = nx.spring_layout(
        G,
        k=1.0 / max(G.number_of_nodes() ** 0.33, 1),  # optimal distance scales with N^(1/3)
        iterations=iterations,
        seed=42,
        scale=1.0,
    )

    # Scale positions to [0, 1] range
    if pos:
        xs = [p[0] for p in pos.values()]
        ys = [p[1] for p in pos.values()]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        range_x = max_x - min_x or 1.0
        range_y = max_y - min_y or 1.0
        pos = {
            nid: ((x - min_x) / range_x, (y - min_y) / range_y)
            for nid, (x, y) in pos.items()
        }

    elapsed = time.monotonic() - t0
    logger.info("Layout computed in %.1fs", elapsed)
    return pos


def compute_pagerank(G: nx.Graph) -> Dict[str, float]:
    """Compute PageRank for every node."""
    logger.info("Computing PageRank...")
    t0 = time.monotonic()
    pr = nx.pagerank(G, weight=None, max_iter=100)
    elapsed = time.monotonic() - t0
    logger.info("PageRank computed in %.1fs", elapsed)
    return pr


def compute_communities(G: nx.Graph) -> Dict[str, int]:
    """Partition graph into Louvain communities."""
    logger.info("Computing Louvain communities...")
    t0 = time.monotonic()
    try:
        communities = nx.community.louvain_communities(G, seed=42)
    except Exception as e:
        logger.warning("Louvain failed (%s), using connected components", e)
        communities = list(nx.connected_components(G))

    node_to_community: Dict[str, int] = {}
    for comm_id, node_set in enumerate(communities):
        for node_id in node_set:
            node_to_community[node_id] = comm_id

    elapsed = time.monotonic() - t0
    logger.info("%d communities found in %.1fs", len(communities), elapsed)
    return node_to_community


# ── Write-back to FalkorDB ─────────────────────────────────────────────────


async def write_layout_to_falkordb(
    adapter,
    nodes: List[dict],
    positions: Dict[str, Tuple[float, float]],
    pagerank: Dict[str, float],
    communities: Dict[str, int],
    force: bool = False,
) -> None:
    """Write viz_x, viz_y, viz_pagerank, viz_community to each node."""
    # Check if already computed
    if not force:
        try:
            recs = await adapter.run_query("MATCH (n) WHERE n.viz_x IS NOT NULL RETURN count(n) as cnt")
            existing = recs[0].get("cnt", 0) if recs else 0
            if existing > 0:
                logger.info(
                    "%d nodes already have viz_x. Use --force to recompute.", existing
                )
                return
        except Exception:
            pass

    logger.info("Writing layout data to FalkorDB...")
    t0 = time.monotonic()
    batch_size = 100
    updated = 0

    for i in range(0, len(nodes), batch_size):
        batch = nodes[i : i + batch_size]
        for n in batch:
            nid = n["id"]
            labels = n.get("labels", ["Entity"])
            label = labels[0] if labels else "Entity"
            id_field = ID_FIELD_MAP.get(label, "entity_id")

            x, y = positions.get(nid, (0.5, 0.5))
            pr = pagerank.get(nid, 0.0)
            comm = communities.get(nid, 0)

            try:
                query = (
                    f"MATCH (n:{label} {{{id_field}: $id}}) "
                    "SET n.viz_x = $x, n.viz_y = $y, "
                    "n.viz_pagerank = $pr, n.viz_community = $comm"
                )
                await adapter.run_query(query, {
                    "id": nid,
                    "x": round(float(x), 6),
                    "y": round(float(y), 6),
                    "pr": round(float(pr), 8),
                    "comm": int(comm),
                })
                updated += 1
            except Exception as e:
                logger.debug("Write failed for %s: %s", nid, e)

        if (i // batch_size) % 50 == 0 and i > 0:
            logger.info("  progress: %d/%d nodes written", updated, len(nodes))

    elapsed = time.monotonic() - t0
    logger.info("Wrote layout data for %d/%d nodes in %.1fs", updated, len(nodes), elapsed)


# ── Main ───────────────────────────────────────────────────────────────────


async def main():
    import argparse
    parser = argparse.ArgumentParser(description="Precompute graph layout for visualization")
    parser.add_argument("--force", action="store_true", help="Recompute even if layout exists")
    parser.add_argument("--iterations", type=int, default=50, help="Spring layout iterations")
    parser.add_argument("--skip-layout", action="store_true", help="Skip layout (only compute metrics)")
    args = parser.parse_args()

    # 1. Connect to FalkorDB
    from oracle.knowledge_graph.adapter import FalkorDBAdapter

    adapter = FalkorDBAdapter(
        host=FALKORDB_HOST,
        port=FALKORDB_PORT,
        password=FALKORDB_PASSWORD,
        graph_name=FALKORDB_GRAPH,
    )
    await adapter.connect()
    logger.info("Connected to FalkorDB at %s:%s/%s", FALKORDB_HOST, FALKORDB_PORT, FALKORDB_GRAPH)

    try:
        # 2. Fetch all nodes and edges
        logger.info("Fetching graph data...")
        t_fetch = time.monotonic()
        nodes, internal_to_canonical = await fetch_all_nodes(adapter)
        edges = await fetch_all_edges(adapter, internal_to_canonical)
        logger.info("Fetch done in %.1fs", time.monotonic() - t_fetch)

        if not nodes:
            logger.warning("No nodes found. Is the graph populated?")
            return

        # 3. Build networkx graph
        G = build_networkx_graph(nodes, edges)

        # 4. Compute layout
        positions: Dict[str, Tuple[float, float]] = {}
        if not args.skip_layout:
            positions = compute_layout(G, iterations=args.iterations)
        else:
            # Use random positions as fallback
            import random
            random.seed(42)
            positions = {n["id"]: (random.random(), random.random()) for n in nodes}

        # 5. Compute metrics
        pagerank = compute_pagerank(G)
        communities = compute_communities(G)

        # 6. Write back to FalkorDB
        await write_layout_to_falkordb(
            adapter, nodes, positions, pagerank, communities, force=args.force,
        )

        logger.info("✓ Layout precomputation complete")

    finally:
        await adapter.close()


if __name__ == "__main__":
    asyncio.run(main())
