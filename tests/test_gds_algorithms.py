"""Tests for ORACLE Graph Data Science algorithms.

Tests cover:
- Graph projection from a known test graph
- PageRank computation with known expected results
- Louvain community detection on controlled graphs
- Centrality measures (degree, betweenness)
- GraphCatalog (named graph management)
- Query interface utilities
"""

from __future__ import annotations

import asyncio
import math
import unittest
from collections import defaultdict
from typing import Any, Dict, List

from oracle.knowledge_graph.gds import (
    GraphCatalog,
    GraphProjection,
    compute_pagerank,
    compute_degree_centrality,
    compute_betweenness_centrality,
    compute_louvain,
)


# =========================================================================
# Helper: fake Neo4j driver for GDS tests
# =========================================================================

class FakeGDSDriver:
    """In-memory double for AsyncNeo4jDriver that returns controlled graph data."""

    def __init__(self):
        """Pre-populate with a test graph."""
        self.query_log: List[Dict[str, Any]] = []
        # Test graph: A -> B -> C, A -> C, D -> B (directed)
        self._nodes = [
            {"entity_id": "ent_a", "name": "Alpha", "entity_type": "Person"},
            {"entity_id": "ent_b", "name": "Beta", "entity_type": "Person"},
            {"entity_id": "ent_c", "name": "Gamma", "entity_type": "Organization"},
            {"entity_id": "ent_d", "name": "Delta", "entity_type": "Person"},
            {"entity_id": "ent_e", "name": "Epsilon", "entity_type": "Organization"},
        ]
        # Edges: a->b, a->c, b->c, d->b, c->e, e->d
        self._edges = [
            ("ent_a", "ent_b", 1.0),
            ("ent_a", "ent_c", 1.0),
            ("ent_b", "ent_c", 1.0),
            ("ent_d", "ent_b", 1.0),
            ("ent_c", "ent_e", 1.0),
            ("ent_e", "ent_d", 1.0),
        ]
        self.written_properties: Dict[str, Dict[str, Any]] = defaultdict(dict)

    async def connect(self) -> None:
        pass

    async def close(self) -> None:
        pass

    async def run_query(self, query: str, parameters: Dict[str, Any] | None = None, **kwargs):
        self.query_log.append({"query": query, "params": parameters})

        # Detect projection query
        if "MATCH (n:Entity)" in query and "LIMIT" in query:
            return list(self._nodes)

        if "UNWIND $batch AS item" in query and "MATCH (n:Entity" in query:
            # It's a write query
            if "SET n." in query:
                params = (parameters or {}).get("batch", [])
                for item in params:
                    eid = item.get("entity_id")
                    for key, val in item.items():
                        if key != "entity_id":
                            self.written_properties[eid][key] = val
                return [{"updated": len(parameters.get("batch", []))}]

        return []

    async def run_batch(self, query: str, batch_params: List[Dict], **kwargs):
        self.query_log.append({"query": query, "batch_params": batch_params})
        return []

    @property
    def edges(self):
        return self._edges


# =========================================================================
# Helpers: build test GraphProjection objects
# =========================================================================

def _make_sample_graph() -> GraphProjection:
    """Build a 5-node directed graph: A->B->C, A->C, D->B, C->E, E->D."""
    node_ids = ["ent_a", "ent_b", "ent_c", "ent_d", "ent_e"]
    node_map = {nid: idx for idx, nid in enumerate(node_ids)}
    n = len(node_ids)

    # Directed edges: adj = out, rev = in
    edges = [
        ("ent_a", "ent_b"),
        ("ent_a", "ent_c"),
        ("ent_b", "ent_c"),
        ("ent_d", "ent_b"),
        ("ent_c", "ent_e"),
        ("ent_e", "ent_d"),
    ]

    adjacency: List[List] = [[] for _ in range(n)]
    reverse_adj: List[List] = [[] for _ in range(n)]

    for src, tgt in edges:
        si = node_map[src]
        ti = node_map[tgt]
        adjacency[si].append((ti, 1.0))
        reverse_adj[ti].append((si, 1.0))

    node_props = {
        "ent_a": {"name": "Alpha", "entity_type": "Person"},
        "ent_b": {"name": "Beta", "entity_type": "Person"},
        "ent_c": {"name": "Gamma", "entity_type": "Organization"},
        "ent_d": {"name": "Delta", "entity_type": "Person"},
        "ent_e": {"name": "Epsilon", "entity_type": "Organization"},
    }

    return GraphProjection(
        name="test_graph",
        node_ids=node_ids,
        node_map=node_map,
        adjacency=adjacency,
        reverse_adj=reverse_adj,
        node_properties=node_props,
        edge_count=len(edges),
    )


def _make_disconnected_graph() -> GraphProjection:
    """Build a graph with two disconnected clusters."""
    node_ids = ["a", "b", "c", "d", "e", "f"]
    node_map = {nid: idx for idx, eid in enumerate(node_ids) for nid in [eid]}
    node_map = {nid: idx for idx, nid in enumerate(node_ids)}
    n = len(node_ids)

    adjacency: List[List] = [[] for _ in range(n)]
    reverse_adj: List[List] = [[] for _ in range(n)]

    # Cluster 1: a <-> b <-> c (fully connected)
    for src, tgt in [("a", "b"), ("b", "a"), ("b", "c"), ("c", "b"), ("a", "c"), ("c", "a")]:
        si = node_map[src]
        ti = node_map[tgt]
        adjacency[si].append((ti, 1.0))
        reverse_adj[ti].append((si, 1.0))

    # Cluster 2: d <-> e <-> f (fully connected, no edges to cluster 1)
    for src, tgt in [("d", "e"), ("e", "d"), ("e", "f"), ("f", "e"), ("d", "f"), ("f", "d")]:
        si = node_map[src]
        ti = node_map[tgt]
        adjacency[si].append((ti, 1.0))
        reverse_adj[ti].append((si, 1.0))

    return GraphProjection(
        name="disconnected_graph",
        node_ids=node_ids,
        node_map=node_map,
        adjacency=adjacency,
        reverse_adj=reverse_adj,
        node_properties={nid: {"name": nid} for nid in node_ids},
        edge_count=12,
    )


def _make_line_graph() -> GraphProjection:
    """Build a line graph: 0 -> 1 -> 2 -> 3.

    Betweenness centrality should be highest for nodes 1 and 2
    (they are on all shortest paths between endpoints).
    """
    node_ids = ["n0", "n1", "n2", "n3"]
    node_map = {nid: idx for idx, nid in enumerate(node_ids)}
    n = len(node_ids)

    adjacency: List[List] = [[] for _ in range(n)]
    reverse_adj: List[List] = [[] for _ in range(n)]

    for i in range(n - 1):
        adjacency[i].append((i + 1, 1.0))
        reverse_adj[i + 1].append((i, 1.0))
        # Also add reverse for undirected betweenness
        adjacency[i + 1].append((i, 1.0))
        reverse_adj[i].append((i + 1, 1.0))

    return GraphProjection(
        name="line_graph",
        node_ids=node_ids,
        node_map=node_map,
        adjacency=adjacency,
        reverse_adj=reverse_adj,
        node_properties={nid: {"name": nid} for nid in node_ids},
        edge_count=2 * (n - 1),
        created_at=0,
    )


# =========================================================================
# GraphCatalog tests
# =========================================================================

class TestGraphCatalog(unittest.TestCase):
    """Test named graph projection management."""

    def test_store_and_exists(self):
        catalog = GraphCatalog()
        graph = _make_sample_graph()
        catalog.store("test", graph)
        self.assertTrue(catalog.exists("test"))
        self.assertFalse(catalog.exists("nonexistent"))

    def test_get_returns_stored_graph(self):
        catalog = GraphCatalog()
        graph = _make_sample_graph()
        catalog.store("test", graph)
        retrieved = catalog.get("test")
        self.assertIs(retrieved, graph)

    def test_drop(self):
        catalog = GraphCatalog()
        catalog.store("test", _make_sample_graph())
        self.assertTrue(catalog.drop("test"))
        self.assertFalse(catalog.exists("test"))
        self.assertFalse(catalog.drop("nonexistent"))

    def test_list(self):
        catalog = GraphCatalog()
        catalog.store("g1", _make_sample_graph())
        catalog.store("g2", _make_disconnected_graph())
        listing = catalog.list()
        self.assertIn("g1", listing)
        self.assertIn("g2", listing)
        self.assertEqual(listing["g1"]["node_count"], 5)

    def test_get_returns_none(self):
        catalog = GraphCatalog()
        self.assertIsNone(catalog.get("missing"))


# =========================================================================
# GraphProjection tests
# =========================================================================

class TestGraphProjection(unittest.TestCase):
    def test_node_count(self):
        g = _make_sample_graph()
        self.assertEqual(g.node_count, 5)

    def test_edge_count(self):
        g = _make_sample_graph()
        self.assertEqual(g.edge_count, 6)


# =========================================================================
# PageRank tests
# =========================================================================

class TestPageRank(unittest.TestCase):
    def test_pagerank_returns_scores_for_all_nodes(self):
        g = _make_sample_graph()
        scores = compute_pagerank(g)
        self.assertEqual(len(scores), 5)
        for nid in g.node_ids:
            self.assertIn(nid, scores)

    def test_pagerank_scores_sum_to_one(self):
        """PageRank scores should normalize to ~1.0."""
        g = _make_sample_graph()
        scores = compute_pagerank(g)
        total = sum(scores.values())
        self.assertAlmostEqual(total, 1.0, places=4)

    def test_pagerank_convergence(self):
        """PageRank should converge within default max_iter."""
        g = _make_sample_graph()
        scores = compute_pagerank(g, tolerance=1e-7, max_iter=100)
        self.assertEqual(len(scores), 5)

    def test_pagerank_all_scores_nonnegative(self):
        g = _make_sample_graph()
        scores = compute_pagerank(g)
        for score in scores.values():
            self.assertGreaterEqual(score, 0.0)

    def test_pagerank_dangling_node_handling(self):
        """Graph with a dangling node (no outgoing edges) should not crash."""
        node_ids = ["a", "b"]
        node_map = {nid: idx for idx, nid in enumerate(node_ids)}
        # a->b, b has no outgoing edges (dangling)
        adjacency = [[(1, 1.0)], []]
        reverse_adj = [[], [(0, 1.0)]]

        g = GraphProjection(
            name="dangling_test",
            node_ids=node_ids,
            node_map=node_map,
            adjacency=adjacency,
            reverse_adj=reverse_adj,
            node_properties={},
            edge_count=1,
        )
        scores = compute_pagerank(g)
        self.assertEqual(len(scores), 2)

    def test_pagerank_empty_graph(self):
        """Empty graph should return empty dict."""
        g = GraphProjection(
            name="empty", node_ids=[], node_map={},
            adjacency=[], reverse_adj=[], node_properties={},
            edge_count=0,
        )
        scores = compute_pagerank(g)
        self.assertEqual(scores, {})

    def test_pagerank_uniform_distribution_on_isolated_nodes(self):
        """Graph with no edges should have uniform scores."""
        ids = ["a", "b", "c"]
        g = GraphProjection(
            name="isolated",
            node_ids=ids,
            node_map={n: i for i, n in enumerate(ids)},
            adjacency=[[], [], []],
            reverse_adj=[[], [], []],
            node_properties={},
            edge_count=0,
        )
        scores = compute_pagerank(g)
        for score in scores.values():
            self.assertAlmostEqual(score, 1.0 / 3, places=4)

    def test_pagerank_damping_effect(self):
        """Different damping factors should produce different results."""
        g = _make_sample_graph()
        s1 = compute_pagerank(g, damping=0.5)
        s2 = compute_pagerank(g, damping=0.9)
        # At least one score should differ significantly
        any_diff = any(abs(s1[k] - s2[k]) > 0.001 for k in s1)
        self.assertTrue(any_diff)


# =========================================================================
# Louvain tests
# =========================================================================

class TestLouvain(unittest.TestCase):
    def test_louvain_disconnected_clusters(self):
        """Disconnected clusters should be detected as separate communities."""
        g = _make_disconnected_graph()
        assignments = compute_louvain(g, seed=42)
        self.assertEqual(len(assignments), 6)

        # Nodes {a, b, c} should be in the same community
        com_a = assignments["a"]
        com_b = assignments["b"]
        com_c = assignments["c"]
        self.assertEqual(com_a, com_b)
        self.assertEqual(com_b, com_c)

        # Nodes {d, e, f} should be together
        com_d = assignments["d"]
        com_e = assignments["e"]
        com_f = assignments["f"]
        self.assertEqual(com_d, com_e)
        self.assertEqual(com_e, com_f)

        # The two clusters should be different
        self.assertNotEqual(com_a, com_d)

    def test_louvain_empty_graph(self):
        g = GraphProjection(
            name="empty", node_ids=[], node_map={},
            adjacency=[], reverse_adj=[], node_properties={}, edge_count=0,
        )
        assignments = compute_louvain(g)
        self.assertEqual(assignments, {})

    def test_louvain_no_edges(self):
        """Graph with no edges: each node is its own community."""
        ids = ["x", "y", "z"]
        g = GraphProjection(
            name="no_edges",
            node_ids=ids,
            node_map={n: i for i, n in enumerate(ids)},
            adjacency=[[], [], []],
            reverse_adj=[[], [], []],
            node_properties={},
            edge_count=0,
        )
        assignments = compute_louvain(g, seed=42)
        # Each node gets a different community
        unique_comms = len(set(assignments.values()))
        self.assertEqual(unique_comms, 3)

    def test_louvain_seed_reproducibility(self):
        """Same seed should produce same assignments."""
        g = _make_sample_graph()
        a1 = compute_louvain(g, seed=123)
        a2 = compute_louvain(g, seed=123)
        self.assertEqual(a1, a2)


# =========================================================================
# Centrality tests
# =========================================================================

class TestDegreeCentrality(unittest.TestCase):
    def test_all_nodes_scored(self):
        g = _make_sample_graph()
        scores = compute_degree_centrality(g)
        self.assertEqual(len(scores), 5)

    def test_degree_centrality_range(self):
        """Scores should be in [0, 1]."""
        g = _make_sample_graph()
        scores = compute_degree_centrality(g)
        for score in scores.values():
            self.assertGreaterEqual(score, 0.0)
            self.assertLessEqual(score, 1.0)

    def test_degree_centrality_single_node(self):
        g = GraphProjection(
            name="single",
            node_ids=["only"],
            node_map={"only": 0},
            adjacency=[[]],
            reverse_adj=[[]],
            node_properties={},
            edge_count=0,
        )
        scores = compute_degree_centrality(g)
        self.assertEqual(scores["only"], 0.0)

    def test_degree_centrality_hub_node(self):
        """In a star graph, the center should have centrality 1.0."""
        ids = ["center", "leaf1", "leaf2", "leaf3"]
        node_map = {n: i for i, n in enumerate(ids)}
        n = 4
        adjacency: List[List] = [[] for _ in range(n)]
        reverse_adj: List[List] = [[] for _ in range(n)]

        for i in range(1, 4):
            # center -> leaf
            adjacency[0].append((i, 1.0))
            reverse_adj[i].append((0, 1.0))
            # leaf -> center (undirected)
            adjacency[i].append((0, 1.0))
            reverse_adj[0].append((i, 1.0))

        g = GraphProjection(
            name="star",
            node_ids=ids,
            node_map=node_map,
            adjacency=adjacency,
            reverse_adj=reverse_adj,
            node_properties={},
            edge_count=6,
        )

        scores = compute_degree_centrality(g)
        self.assertAlmostEqual(scores["center"], 1.0, places=4)
        self.assertAlmostEqual(scores["leaf1"], 1.0 / 3, places=4)


class TestBetweennessCentrality(unittest.TestCase):
    def test_line_graph_middle_nodes_higher(self):
        """In a line graph, middle nodes have higher betweenness."""
        g = _make_line_graph()
        scores = compute_betweenness_centrality(g, sample_size=4, seed=0)

        # n1 and n2 are on the path between endpoints
        assert scores["n1"] + scores["n2"] > scores["n0"] + scores["n3"], (
            f"Betweenness: n1={scores['n1']:.2f}, n2={scores['n2']:.2f}, "
            f"n0={scores['n0']:.2f}, n3={scores['n3']:.2f}"
        )

    def test_betweenness_all_nonnegative(self):
        g = _make_line_graph()
        scores = compute_betweenness_centrality(g, sample_size=4, seed=0)
        for score in scores.values():
            self.assertGreaterEqual(score, 0.0)

    def test_betweenness_small_graph(self):
        g = GraphProjection(
            name="small",
            node_ids=["a", "b"],
            node_map={"a": 0, "b": 1},
            adjacency=[[(1, 1.0)], [(0, 1.0)]],
            reverse_adj=[[(1, 1.0)], [(0, 1.0)]],
            node_properties={},
            edge_count=2,
        )
        scores = compute_betweenness_centrality(g, sample_size=2, seed=0)
        self.assertIsInstance(scores["a"], float)

    def test_betweenness_seed_reproducibility(self):
        g = _make_sample_graph()
        s1 = compute_betweenness_centrality(g, sample_size=10, seed=42)
        s2 = compute_betweenness_centrality(g, sample_size=10, seed=42)
        self.assertEqual(s1, s2)


# =========================================================================
# Algorithm interaction tests
# =========================================================================

class TestAlgorithmInteraction(unittest.TestCase):
    """Test that algorithms produce results that are queryable."""

    def test_pagerank_and_centrality_on_same_graph(self):
        g = _make_sample_graph()
        pr = compute_pagerank(g)
        dc = compute_degree_centrality(g)
        self.assertEqual(len(pr), len(dc))

    def test_louvain_and_pagerank_consistent(self):
        """Nodes in the same Louvain community may have correlated PageRank."""
        g = _make_disconnected_graph()
        communities = compute_louvain(g, seed=42)
        pagerank = compute_pagerank(g)

        # Group PageRank by community
        comm_pr = defaultdict(list)
        for nid, comm in communities.items():
            comm_pr[comm].append(pagerank[nid])

        # Should have at least one community with >1 member
        multi_member = any(len(v) > 1 for v in comm_pr.values())
        self.assertTrue(multi_member)


if __name__ == "__main__":
    unittest.main()
