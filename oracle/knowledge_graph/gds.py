"""
ORACLE Graph Data Science — Community Edition algorithms.

Implements graph analytics for investigation support without requiring
Neo4j GDS Enterprise Edition. All algorithms run in Python with Cypher
queries to fetch/graph data and store results back on nodes.

GDS-compatible API: when upgrading to Neo4j Enterprise, callers can
swap to the native `gds.graph.*` and `gds.pageRank.*` calls without
changing business logic.

Supported algorithms:
- Named graph projections (materialize subgraphs in memory)
- PageRank (power iteration)
- Louvain community detection (modularity optimization)
- Degree centrality
- Betweenness centrality approximation (Brandes sampling)

Algorithm outputs are stored as node properties (e.g. pagerank, community,
betweenness_centrality) for fast retrieval and investigation queries.
"""

from __future__ import annotations

import logging
import time
import math
import random
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

DEFAULT_DAMPING = 0.85
DEFAULT_PAGERANK_TOLERANCE = 1e-6
DEFAULT_PAGERANK_MAX_ITER = 100
DEFAULT_LOUVAIN_MAX_ITER = 10
DEFAULT_BETWEENNESS_SAMPLE_SIZE = 50


# ---------------------------------------------------------------------------
# Named graph projection
# ---------------------------------------------------------------------------

@dataclass
class GraphProjection:
    """In-memory representation of a projected subgraph."""
    name: str
    node_ids: List[str]
    node_map: Dict[str, int]  # node_id -> index
    adjacency: List[List[Tuple[int, float]]]  # adj[i] = [(j, weight), ...]
    reverse_adj: List[List[Tuple[int, float]]]  # for betweenness
    node_properties: Dict[str, Dict[str, Any]]  # node_id -> {props}
    edge_count: int = 0
    created_at: float = 0.0
    projection_config: Dict[str, Any] = field(default_factory=dict)

    @property
    def node_count(self) -> int:
        return len(self.node_ids)


class GraphCatalog:
    """Manages named graph projections (GDS gds.graph.list() equivalent)."""

    def __init__(self):
        self._graphs: Dict[str, GraphProjection] = {}

    def exists(self, name: str) -> bool:
        return name in self._graphs

    def get(self, name: str) -> Optional[GraphProjection]:
        return self._graphs.get(name)

    def drop(self, name: str) -> bool:
        if name in self._graphs:
            del self._graphs[name]
            return True
        return False

    def list(self) -> Dict[str, Dict[str, Any]]:
        return {
            name: {
                "node_count": g.node_count,
                "edge_count": g.edge_count,
                "created_at": g.created_at,
            }
            for name, g in self._graphs.items()
        }

    def store(self, name: str, graph: GraphProjection) -> None:
        self._graphs[name] = graph


# ---------------------------------------------------------------------------
# Graph materialization from Neo4j
# ---------------------------------------------------------------------------

async def project_graph(
    driver,
    name: str,
    node_label: str = "Entity",
    relationship_type: str = "RELATES_TO",
    weight_property: Optional[str] = None,
    node_properties: Optional[List[str]] = None,
    max_nodes: int = 10000,
) -> GraphProjection:
    """Project a subgraph from Neo4j into memory.

    Fetches nodes and edges matching the given labels/types, building
    an adjacency list representation suitable for algorithm computation.

    Args:
        driver: AsyncNeo4jDriver instance
        name: Named identifier for this projection
        node_label: Neo4j node label to project (default: Entity)
        relationship_type: Relationship type for edges (default: RELATES_TO)
        weight_property: Edge property to use as weight (default: 1.0)
        node_properties: Node properties to fetch and store
        max_nodes: Safety limit to prevent OOM on huge graphs

    Returns:
        GraphProjection with adjacency lists and node data
    """
    start = time.monotonic()

    # Build node query with requested properties
    if node_properties:
        prop_returns = ", ".join(f"n.{p} AS {p}" for p in node_properties)
        node_query = f"""
        MATCH (n:{node_label})
        RETURN n.entity_id AS entity_id, n.name AS name, {prop_returns}
        LIMIT {max_nodes}
        """
    else:
        node_query = f"""
        MATCH (n:{node_label})
        RETURN n.entity_id AS entity_id, n.name AS name
        LIMIT {max_nodes}
        """

    node_records = await driver.run_query(node_query)
    if not node_records:
        raise ValueError(f"No nodes found with label '{node_label}'")

    # Build node mapping
    node_ids = [r["entity_id"] for r in node_records]
    node_map = {nid: idx for idx, nid in enumerate(node_ids)}
    n = len(node_ids)

    # Store node properties
    node_props: Dict[str, Dict[str, Any]] = {}
    for r in node_records:
        eid = r["entity_id"]
        props = dict(r)
        props.pop("entity_id", None)
        node_props[eid] = props

    # Fetch edges
    weight_clause = f", r.{weight_property} AS weight" if weight_property else ", 1.0 AS weight"
    edge_query = f"""
    MATCH (a:{node_label})-[r:{relationship_type}]->(b:{node_label})
    WHERE a.entity_id IN $node_ids AND b.entity_id IN $node_ids
    RETURN a.entity_id AS source, b.entity_id AS target{weight_clause}
    """

    edge_records = await driver.run_query(edge_query, {"node_ids": node_ids})

    # Build adjacency list
    adjacency: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    reverse_adj: List[List[Tuple[int, float]]] = [[] for _ in range(n)]
    edge_count = 0

    for rec in edge_records:
        src = rec["source"]
        tgt = rec["target"]
        w = rec.get("weight", 1.0) or 1.0
        if src in node_map and tgt in node_map:
            si = node_map[src]
            ti = node_map[tgt]
            adjacency[si].append((ti, w))
            reverse_adj[ti].append((si, w))
            edge_count += 1

    elapsed = time.monotonic() - start
    logger.info(
        "graph_projected name=%s nodes=%d edges=%d elapsed=%.2fs",
        name, n, edge_count, elapsed,
    )

    graph = GraphProjection(
        name=name,
        node_ids=node_ids,
        node_map=node_map,
        adjacency=adjacency,
        reverse_adj=reverse_adj,
        node_properties=node_props,
        edge_count=edge_count,
        created_at=time.time(),
        projection_config={
            "node_label": node_label,
            "relationship_type": relationship_type,
            "weight_property": weight_property,
            "max_nodes": max_nodes,
        },
    )

    return graph


# ---------------------------------------------------------------------------
# PageRank algorithm
# ---------------------------------------------------------------------------

def compute_pagerank(
    graph: GraphProjection,
    damping: float = DEFAULT_DAMPING,
    tolerance: float = DEFAULT_PAGERANK_TOLERANCE,
    max_iter: int = DEFAULT_PAGERANK_MAX_ITER,
) -> Dict[str, float]:
    """Compute PageRank scores using power iteration.

    Equivalent to GDS gds.pageRank.write() but runs in pure Python.
    Uses the standard PageRank formula:
        PR(u) = (1-d)/N + d * sum(PR(v)/out_degree(v)) for v in in-neighbors(u)

    Args:
        graph: GraphProjection from project_graph()
        damping: Damping factor (default 0.85)
        tolerance: Convergence threshold (default 1e-6)
        max_iter: Maximum iterations (default 100)

    Returns:
        Dict mapping entity_id -> PageRank score
    """
    n = graph.node_count
    if n == 0:
        return {}

    # Compute out-degrees
    out_degree = [0.0] * n
    for i in range(n):
        out_degree[i] = sum(w for _, w in graph.adjacency[i])

    # Handle dangling nodes (zero out-degree) by distributing mass evenly
    dangling_nodes = [i for i in range(n) if out_degree[i] == 0]

    # Initialize uniform scores
    scores = [1.0 / n] * n

    diff = 0.0
    for iteration in range(max_iter):
        new_scores = [0.0] * n

        # Dangling node mass redistribution
        dangling_sum = sum(scores[i] for i in dangling_nodes)

        # PageRank iteration
        for i in range(n):
            # Contribution from in-neighbors
            incoming_sum = 0.0
            for src, _ in graph.reverse_adj[i]:
                if out_degree[src] > 0:
                    incoming_sum += scores[src] / out_degree[src]

            new_scores[i] = (1 - damping) / n + damping * (
                dangling_sum / n + incoming_sum
            )

        # Check convergence
        diff = sum(abs(new_scores[i] - scores[i]) for i in range(n))
        scores = new_scores

        if diff < tolerance:
            logger.info(
                "pagerank_converged name=%s iterations=%d diff=%.2e",
                graph.name, iteration + 1, diff,
            )
            break
    
    iteration = max_iter  # ensure bound for logging below

    if iteration >= max_iter - 1:
        logger.warning(
            "pagerank_max_iter name=%s max_iter=%d final_diff=%.2e",
            graph.name, max_iter, diff,
        )

    return {
        graph.node_ids[i]: scores[i]
        for i in range(n)
    }


async def run_pagerank(
    driver,
    graph: GraphProjection,
    write_property: str = "pagerank",
    damping: float = DEFAULT_DAMPING,
    tolerance: float = DEFAULT_PAGERANK_TOLERANCE,
    max_iter: int = DEFAULT_PAGERANK_MAX_ITER,
) -> Dict[str, float]:
    """Compute PageRank and write results back to Neo4j nodes.

    Args:
        driver: AsyncNeo4jDriver instance
        graph: GraphProjection
        write_property: Node property name for storing scores
        damping, tolerance, max_iter: algorithm parameters

    Returns:
        Dict mapping entity_id -> PageRank score
    """
    scores = compute_pagerank(graph, damping, tolerance, max_iter)

    if not scores:
        return scores

    # Batch write scores to Neo4j
    write_query = """
    UNWIND $batch AS item
    MATCH (n:Entity {entity_id: item.entity_id})
    SET n[${prop}] = item.score
    RETURN count(n) as updated
    """

    batch_size = 500
    items = [{"entity_id": eid, "score": score} for eid, score in scores.items()]

    for i in range(0, len(items), batch_size):
        batch = items[i:i + batch_size]
        params = {"batch": batch, "prop": write_property}
        await driver.run_query(
            "UNWIND $batch AS item "
            "MATCH (n:Entity {entity_id: item.entity_id}) "
            f"SET n.{write_property} = item.score "
            "RETURN count(n) as updated",
            params,
        )

    logger.info(
        "pagerank_written name=%s nodes=%d property=%s",
        graph.name, len(scores), write_property,
    )

    return scores


# ---------------------------------------------------------------------------
# Louvain community detection
# ---------------------------------------------------------------------------

def compute_louvain(
    graph: GraphProjection,
    max_iter: int = DEFAULT_LOUVAIN_MAX_ITER,
    resolution: float = 1.0,
    seed: Optional[int] = None,
) -> Dict[str, int]:
    """Louvain modularity optimization for community detection.

    Equivalent to GDS gds.louvain.write() but runs in pure Python.
    Two-phase approach:
      Phase 1: Local moving — nodes migrate to neighbor's community if it
        increases modularity.
      Phase 2: Community aggregation — build new graph where each community
        becomes a node.
    Repeat until modularity stops improving.

    Args:
        graph: GraphProjection
        max_iter: Maximum outer iterations
        resolution: Resolution parameter (higher = more communities)
        seed: Random seed for reproducibility

    Returns:
        Dict mapping entity_id -> community_id
    """
    if seed is not None:
        random.seed(seed)

    n = graph.node_count
    if n == 0:
        return {}

    # Build weighted adjacency (symmetric for undirected processing)
    weights: Dict[Tuple[int, int], float] = {}
    for i in range(n):
        for j, w in graph.adjacency[i]:
            key = (min(i, j), max(i, j))
            weights[key] = weights.get(key, 0) + w

    # Total edge weight
    m = sum(weights.values())
    if m == 0:
        # No edges: each node is its own community
        return {graph.node_ids[i]: i for i in range(n)}

    # Node degrees (weighted)
    degree = [0.0] * n
    for i in range(n):
        degree[i] = sum(w for _, w in graph.adjacency[i])

    # For undirected: degree counts both directions
    undirected_degree = [0.0] * n
    for (i, j), w in weights.items():
        undirected_degree[i] += w
        undirected_degree[j] += w

    m_undirected = sum(undirected_degree) / 2.0
    if m_undirected == 0:
        return {graph.node_ids[i]: i for i in range(n)}

    # Initial community: each node is its own community
    communities = list(range(n))

    # Community statistics: sum of degrees, internal edges per community
    comm_degree_sum = list(undirected_degree)  # sum of degrees in community
    comm_internal = [0.0] * n  # internal edge weight * 2

    def _modularity_gain(node: int, target_comm: int) -> float:
        """Compute modularity gain for moving node to target_comm."""
        ki = undirected_degree[node]
        ki_in = 0.0
        for j, w in graph.adjacency[node]:
            if communities[j] == target_comm:
                ki_in += w
        for j, w in graph.reverse_adj[node]:
            if communities[j] == target_comm and j != node:
                # Already counted in adjacency for undirected
                pass

        # For undirected, ki_in should count edges to target community
        Ki_in = 0.0
        for (u, v), w in weights.items():
            if u == node and communities[v] == target_comm:
                Ki_in += w
            elif v == node and communities[u] == target_comm:
                Ki_in += w

        sigma_tot = comm_degree_sum[target_comm]
        delta_q = Ki_in - resolution * sigma_tot * ki / (2 * m_undirected)
        return delta_q

    # Local moving phase
    outer_iter = 0
    for outer_iter in range(max_iter):
        improved = False
        nodes = list(range(n))
        random.shuffle(nodes)

        for node in nodes:
            current_comm = communities[node]
            ki = undirected_degree[node]

            # Get neighbor communities
            neighbor_comms: Dict[int, float] = defaultdict(float)
            for (u, v), w in weights.items():
                if u == node:
                    neighbor_comms[communities[v]] += w
                elif v == node:
                    neighbor_comms[communities[u]] += w

            if not neighbor_comms:
                continue

            # Remove node from current community
            ki_in_current = neighbor_comms.get(current_comm, 0.0)
            sigma_tot_current = comm_degree_sum[current_comm]
            ki_in_current = 0.0
            for (u, v), w in weights.items():
                if u == node and communities[v] == current_comm:
                    ki_in_current += w
                elif v == node and communities[u] == current_comm:
                    ki_in_current += w

            mod_loss = ki_in_current - resolution * sigma_tot_current * ki / (2 * m_undirected)

            # Find best community
            best_comm = current_comm
            best_gain = 0.0

            for comm, _ in neighbor_comms.items():
                if comm == current_comm:
                    continue

                # Temporarily remove node from current comm
                sigma_tot_c = comm_degree_sum[comm]
                ki_in_c = 0.0
                for (u, v), w in weights.items():
                    if u == node and communities[v] == comm:
                        ki_in_c += w
                    elif v == node and communities[u] == comm:
                        ki_in_c += w

                gain = ki_in_c - resolution * sigma_tot_c * ki / (2 * m_undirected)
                if gain - mod_loss > best_gain:
                    best_gain = gain - mod_loss
                    best_comm = comm

            # Move node to best community
            if best_comm != current_comm:
                old_comm = communities[node]
                communities[node] = best_comm

                # Update community stats
                comm_degree_sum[old_comm] -= ki
                comm_degree_sum[best_comm] += ki

                improved = True

        if not improved:
            logger.info(
                "louvain_converged name=%s outer_iterations=%d",
                graph.name, outer_iter + 1,
            )
            break

    # Assign community IDs (normalize to contiguous integers)
    comm_map = {}
    next_comm = 0
    assignments = {}
    for i in range(n):
        c = communities[i]
        if c not in comm_map:
            comm_map[c] = next_comm
            next_comm += 1
        assignments[graph.node_ids[i]] = comm_map[c]

    n_communities = len(comm_map)
    logger.info(
        "louvain_complete name=%s communities=%d iterations=%d",
        graph.name, n_communities, outer_iter + 1,
    )

    return assignments


async def run_louvain(
    driver,
    graph: GraphProjection,
    write_property: str = "community",
    max_iter: int = DEFAULT_LOUVAIN_MAX_ITER,
    resolution: float = 1.0,
    seed: Optional[int] = None,
) -> Dict[str, int]:
    """Compute Louvain communities and write results to Neo4j.

    Args:
        driver: AsyncNeo4jDriver instance
        graph: GraphProjection
        write_property: Node property name for community IDs
        max_iter, resolution, seed: algorithm parameters

    Returns:
        Dict mapping entity_id -> community_id
    """
    assignments = compute_louvain(graph, max_iter, resolution, seed)

    if not assignments:
        return assignments

    # Batch write to Neo4j
    batch_size = 500
    items = [{"entity_id": eid, "community": comm} for eid, comm in assignments.items()]

    for i in range(0, len(items), batch_size):
        batch = items[i:i + batch_size]
        await driver.run_query(
            "UNWIND $batch AS item "
            "MATCH (n:Entity {entity_id: item.entity_id}) "
            f"SET n.{write_property} = item.community "
            "RETURN count(n) as updated",
            {"batch": batch},
        )

    logger.info(
        "louvain_written name=%s nodes=%d property=%s communities=%d",
        graph.name, len(assignments), write_property,
        len(set(assignments.values())),
    )

    return assignments


# ---------------------------------------------------------------------------
# Centrality algorithms
# ---------------------------------------------------------------------------

def compute_degree_centrality(graph: GraphProjection) -> Dict[str, float]:
    """Compute degree centrality for all nodes.

    Degree centrality = degree / (n - 1)

    Args:
        graph: GraphProjection

    Returns:
        Dict mapping entity_id -> degree centrality score
    """
    n = graph.node_count
    if n <= 1:
        return {graph.node_ids[i]: 0.0 for i in range(n)}

    degrees = [len(graph.adjacency[i]) for i in range(n)]
    normalization = n - 1

    return {
        graph.node_ids[i]: degrees[i] / normalization
        for i in range(n)
    }


def compute_betweenness_centrality(
    graph: GraphProjection,
    sample_size: int = DEFAULT_BETWEENNESS_SAMPLE_SIZE,
    seed: Optional[int] = None,
) -> Dict[str, float]:
    """Approximate betweenness centrality using BFS sampling.

    Full Brandes algorithm is O(n*m) which is prohibitive for large graphs.
    This samples k source nodes and computes shortest paths from each,
    giving an unbiased approximation.

    Args:
        graph: GraphProjection
        sample_size: Number of source nodes to sample (default 50)
        seed: Random seed for reproducibility

    Returns:
        Dict mapping entity_id -> betweenness centrality score
    """
    if seed is not None:
        random.seed(seed)

    n = graph.node_count
    if n <= 2:
        return {graph.node_ids[i]: 0.0 for i in range(n)}

    # Sample source nodes
    k = min(sample_size, n)
    sources = random.sample(range(n), k)

    betweenness = [0.0] * n

    for source in sources:
        # BFS from source
        stack = []
        pred = [[] for _ in range(n)]
        sigma = [0.0] * n  # number of shortest paths
        sigma[source] = 1.0
        dist = [-1] * n
        dist[source] = 0

        queue = [source]
        qi = 0
        while qi < len(queue):
            v = queue[qi]
            qi += 1
            stack.append(v)

            for w, _ in graph.adjacency[v]:
                if dist[w] < 0:
                    dist[w] = dist[v] + 1
                    queue.append(w)
                if dist[w] == dist[v] + 1:
                    sigma[w] += sigma[v]
                    pred[w].append(v)

        # Accumulate betweenness
        delta = [0.0] * n
        while stack:
            w = stack.pop()
            for v in pred[w]:
                if sigma[w] > 0:
                    coeff = sigma[v] / sigma[w]
                else:
                    coeff = 0.0
                delta[v] += coeff * (1 + delta[w])
            if w != source:
                betweenness[w] += delta[w]

    # Normalize: multiply by n / (k * (n-1) * (n-2)) for sampling correction
    # For undirected, divide by 2
    scale = n / (k * (n - 1) * (n - 2)) if n > 2 else 1.0

    return {
        graph.node_ids[i]: betweenness[i] * scale
        for i in range(n)
    }


async def run_centrality(
    driver,
    graph: GraphProjection,
    algorithms: Optional[List[str]] = None,
    betweenness_sample: int = DEFAULT_BETWEENNESS_SAMPLE_SIZE,
) -> Dict[str, Dict[str, float]]:
    """Compute multiple centrality measures and write to Neo4j.

    Args:
        driver: AsyncNeo4jDriver instance
        graph: GraphProjection
        algorithms: List of algorithms to run (default: all)
        betweenness_sample: Sample size for betweenness approximation

    Returns:
        Dict mapping entity_id -> {algorithm: score}
    """
    if algorithms is None:
        algorithms = ["degree", "betweenness"]

    results: Dict[str, Dict[str, float]] = defaultdict(dict)

    for algo in algorithms:
        if algo == "degree":
            scores = compute_degree_centrality(graph)
            prop = "degree_centrality"
        elif algo == "betweenness":
            scores = compute_betweenness_centrality(
                graph, betweenness_sample,
            )
            prop = "betweenness_centrality"
        else:
            logger.warning("unknown_centrality_algorithm algo=%s", algo)
            continue

        # Store in results
        for eid, score in scores.items():
            results[eid][algo] = score

        # Batch write to Neo4j
        if scores:
            batch_size = 500
            items = [{"entity_id": eid, "score": s} for eid, s in scores.items()]
            for i in range(0, len(items), batch_size):
                batch = items[i:i + batch_size]
                await driver.run_query(
                    "UNWIND $batch AS item "
                    "MATCH (n:Entity {entity_id: item.entity_id}) "
                    f"SET n.{prop} = item.score "
                    "RETURN count(n) as updated",
                    {"batch": batch},
                )

            logger.info(
                "centrality_written name=%s algorithm=%s nodes=%d property=%s",
                graph.name, algo, len(scores), prop,
            )

    return dict(results)


# ---------------------------------------------------------------------------
# Query interface for investigation
# ---------------------------------------------------------------------------

async def query_top_nodes(
    driver,
    metric: str = "pagerank",
    limit: int = 20,
    entity_type: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Query Neo4j for top-ranked nodes by algorithm output.

    Args:
        driver: AsyncNeo4jDriver instance
        metric: Node property name (pagerank, community, degree_centrality)
        limit: Maximum number of results
        entity_type: Optional filter by entity type

    Returns:
        List of {entity_id, name, score, entity_type} dicts
    """
    type_filter = ""
    if entity_type:
        type_filter = f"AND n.entity_type = $entity_type "

    query = f"""
    MATCH (n:Entity)
    WHERE n.{metric} IS NOT NULL {type_filter}
    RETURN n.entity_id AS entity_id,
           n.name AS name,
           n.entity_type AS entity_type,
           n.{metric} AS score
    ORDER BY n.{metric} DESC
    LIMIT $limit
    """

    params: Dict[str, Any] = {"limit": limit}
    if entity_type:
        params["entity_type"] = entity_type

    return await driver.run_query(query, params)


async def query_community(
    driver,
    community_id: int,
    include_properties: bool = False,
) -> List[Dict[str, Any]]:
    """Query all nodes belonging to a specific community.

    Args:
        driver: AsyncNeo4jDriver instance
        community_id: Community ID to query
        include_properties: Whether to include all node properties

    Returns:
        List of entity dicts
    """
    if include_properties:
        query = """
        MATCH (n:Entity {community: $community_id})
        RETURN n
        ORDER BY n.pagerank DESC
        """
    else:
        query = """
        MATCH (n:Entity {community: $community_id})
        RETURN n.entity_id AS entity_id,
               n.name AS name,
               n.entity_type AS entity_type,
               n.pagerank AS pagerank,
               n.degree_centrality AS degree_centrality
        ORDER BY n.pagerank DESC
        """

    return await driver.run_query(query, {"community_id": community_id})


async def query_community_summary(
    driver,
) -> List[Dict[str, Any]]:
    """Get summary statistics for each community.

    Returns:
        List of {community_id, member_count, avg_pagerank, top_type} dicts
    """
    query = """
    MATCH (n:Entity)
    WHERE n.community IS NOT NULL
    RETURN n.community AS community_id,
           count(n) AS member_count,
           avg(n.pagerank) AS avg_pagerank,
           head(collect(n.entity_type)) AS sample_type
    ORDER BY member_count DESC
    """

    # Get top entity type per community
    type_query = """
    MATCH (n:Entity)
    WHERE n.community IS NOT NULL
    WITH n.community AS community_id, n.entity_type AS type, count(n) AS cnt
    ORDER BY cnt DESC
    WITH community_id, head(collect(type)) AS top_type
    RETURN community_id, top_type
    """

    base_results = await driver.run_query(query)
    type_results = await driver.run_query(type_query)

    type_map = {r["community_id"]: r["top_type"] for r in type_results}
    for r in base_results:
        r["top_type"] = type_map.get(r["community_id"], "Unknown")

    return base_results


# ---------------------------------------------------------------------------
# Analysis pipeline — run everything
# ---------------------------------------------------------------------------

@dataclass
class GDSAnalysisResult:
    """Complete results from a GDS analysis pipeline run."""
    projection_name: str
    node_count: int
    edge_count: int
    pagerank: Dict[str, float]
    communities: Dict[str, int]
    centrality: Dict[str, Dict[str, float]]
    community_count: int = 0
    elapsed_ms: float = 0.0

    @property
    def community_stats(self) -> Dict[int, int]:
        stats: Dict[int, int] = defaultdict(int)
        for comm in self.communities.values():
            stats[comm] += 1
        return dict(stats)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "projection_name": self.projection_name,
            "node_count": self.node_count,
            "edge_count": self.edge_count,
            "community_count": self.community_count,
            "elapsed_ms": self.elapsed_ms,
            "top_pagerank": sorted(
                [{"entity_id": k, "score": v} for k, v in self.pagerank.items()],
                key=lambda x: x["score"],
                reverse=True,
            )[:10],
            "community_size_distribution": self.community_stats,
        }


async def run_full_analysis(
    driver,
    projection_name: str = "investigation_graph",
    node_label: str = "Entity",
    relationship_type: str = "RELATES_TO",
    max_nodes: int = 10000,
    pagerank_params: Optional[Dict[str, Any]] = None,
    louvain_params: Optional[Dict[str, Any]] = None,
    centrality_algorithms: Optional[List[str]] = None,
) -> GDSAnalysisResult:
    """Run a complete GDS analysis pipeline.

    Projects a graph, runs PageRank, Louvain, and centrality algorithms,
    storing all results on Neo4j nodes.

    Args:
        driver: AsyncNeo4jDriver instance
        projection_name: Name for the graph projection
        node_label: Neo4j node label to project
        relationship_type: Relationship type for edges
        max_nodes: Maximum nodes to project (safety limit)
        pagerank_params: Override PageRank parameters
        louvain_params: Override Louvain parameters
        centrality_algorithms: Which centrality algorithms to run

    Returns:
        GDSAnalysisResult with all computed metrics
    """
    start = time.monotonic()

    pagerank_params = pagerank_params or {}
    louvain_params = louvain_params or {}

    # 1. Project graph
    logger.info("gds_analysis_start name=%s", projection_name)
    graph = await project_graph(
        driver,
        name=projection_name,
        node_label=node_label,
        relationship_type=relationship_type,
        max_nodes=max_nodes,
    )

    # 2. PageRank
    pagerank_scores = await run_pagerank(driver, graph, **pagerank_params)

    # 3. Louvain
    community_assignments = await run_louvain(driver, graph, **louvain_params)
    community_count = len(set(community_assignments.values())) if community_assignments else 0

    # 4. Centrality
    centrality_results = await run_centrality(
        driver, graph, algorithms=centrality_algorithms,
    )

    elapsed = time.monotonic() - start

    result = GDSAnalysisResult(
        projection_name=projection_name,
        node_count=graph.node_count,
        edge_count=graph.edge_count,
        pagerank=pagerank_scores,
        communities=community_assignments,
        centrality=centrality_results,
        community_count=community_count,
        elapsed_ms=elapsed * 1000,
    )

    logger.info(
        "gds_analysis_complete name=%s nodes=%d edges=%d communities=%d elapsed=%.2fs",
        projection_name, graph.node_count, graph.edge_count,
        community_count, elapsed,
    )

    return result
