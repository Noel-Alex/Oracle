"""Tests for graph visualization endpoints.

Tests the new /api/visualization/* endpoints:
- GET /graph -- full graph export
- GET /investigation -- investigation subgraph
- GET /neighborhood -- entity neighborhood
- GET /provenance -- claim provenance chain
- GET /stats -- graph statistics
"""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

# Ensure project root is on sys.path for import oracle.*
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient

from oracle.knowledge_graph.exporter import ExportResult

# Load the router module from hyphenated path
_CC_API = Path(PROJECT_ROOT) / "command-center" / "api"
_router_path = str(_CC_API / "routers" / "graph_visualization.py")
_spec = importlib.util.spec_from_file_location("graph_visualization", _router_path)
if _spec is None or _spec.loader is None:
    raise RuntimeError(f"Cannot load module from {_router_path}")
viz_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(viz_mod)


def _make_fake_exporter(nodes, links, metadata=None):
    """Create a mock GraphExporter that returns predefined results."""
    exporter = MagicMock()
    result = ExportResult(
        nodes=nodes,
        links=links,
        metadata=metadata or {
            "filter": "all",
            "filter_id": None,
            "node_count": len(nodes),
            "edge_count": len(links),
            "node_types": {},
            "edge_types": {},
            "truncated": False,
            "max_nodes": 1000,
            "max_edges": 3000,
        },
        truncated=False,
        elapsed_ms=42.0,
    )
    exporter.export = AsyncMock(return_value=result)
    return exporter


# Sample node data for tests
SAMPLE_NODES = [
    {
        "id": "ent_001",
        "label": "Alice",
        "nodeType": "entity",
        "properties": {"entity_type": "PERSON", "pagerank": 0.15},
    },
    {
        "id": "ent_002",
        "label": "Bob",
        "nodeType": "entity",
        "properties": {"entity_type": "PERSON", "pagerank": 0.10},
    },
    {
        "id": "doc_001",
        "label": "Test Document",
        "nodeType": "document",
        "properties": {"file_type": "pdf"},
    },
    {
        "id": "claim_001",
        "label": "AI will transform everything",
        "nodeType": "claim",
        "properties": {"confidence": 0.85, "status": "draft"},
    },
    {
        "id": "inv_001",
        "label": "Test Investigation",
        "nodeType": "investigation",
        "properties": {"status": "active"},
    },
]

SAMPLE_LINKS = [
    {
        "source": "ent_001",
        "target": "ent_002",
        "type": "RELATES_TO",
        "weight": 1.0,
        "properties": {"confidence": 0.9},
    },
    {
        "source": "doc_001",
        "target": "ent_001",
        "type": "MENTIONED_IN",
        "weight": 2.0,
        "properties": {
            "provenance": "Section 3.2",
            "source_doc": "doc_001",
            "created_at": "2026-05-01T00:00:00Z",
        },
    },
    {
        "source": "claim_001",
        "target": "doc_001",
        "type": "SUPPORTS",
        "weight": 1.5,
        "properties": {
            "provenance": "Page 5, paragraph 2",
            "source_doc": "doc_001",
            "created_at": "2026-05-01T00:00:00Z",
        },
    },
]


class TestGraphVisualizationEndpoints(unittest.TestCase):
    """Test all /api/visualization/* endpoints."""

    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(viz_mod.router)
        self.client = TestClient(self.app)
        self.mock_exporter = None

    def _setup_mock_exporter(self, nodes=None, links=None, exporter=None):
        """Use FastAPI's dependency_overrides to inject a mock exporter."""
        if nodes is None:
            nodes = SAMPLE_NODES
        if links is None:
            links = SAMPLE_LINKS
        if exporter is None:
            exporter = _make_fake_exporter(nodes, links)
        self.mock_exporter = exporter
        
        # FastAPI's dependency override
        self.app.dependency_overrides[viz_mod._get_exporter] = lambda: exporter

    def _setup_no_exporter(self):
        """Override to simulate Neo4j not connected."""
        self.mock_exporter = None
        self.app.dependency_overrides[viz_mod._get_exporter] = lambda: None

    def tearDown(self):
        self.app.dependency_overrides.clear()

    # -- GET /api/visualization/graph --

    def test_full_graph_returns_nodes_and_links(self):
        """Full graph endpoint returns {nodes, links} structure."""
        self._setup_mock_exporter()
        resp = self.client.get("/api/visualization/graph")
        assert resp.status_code == 200
        data = resp.json()
        assert "nodes" in data
        assert "links" in data
        assert "metadata" in data
        assert len(data["nodes"]) == len(SAMPLE_NODES)
        assert len(data["links"]) == len(SAMPLE_LINKS)

    def test_full_graph_empty_on_no_exporter(self):
        """Returns 200 with error in body when Neo4j not connected."""
        self._setup_no_exporter()
        resp = self.client.get("/api/visualization/graph")
        assert resp.status_code == 200
        data = resp.json()
        assert data["error"] == "Neo4j not connected"
        assert data["nodes"] == []
        assert data["links"] == []

    def test_full_graph_filter_params_passed(self):
        """Filter params are passed to exporter.export()."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/graph",
            params={"filter_type": "entity", "min_pagerank": 0.1, "community_id": 5},
        )
        assert resp.status_code == 200
        mock_export = self.mock_exporter.export
        mock_export.assert_called_once()
        call_kwargs = mock_export.call_args[1]
        assert call_kwargs["filter_type"] == "entity"
        assert call_kwargs["min_pagerank"] == 0.1
        assert call_kwargs["community_id"] == 5

    # -- GET /api/visualization/investigation --

    def test_investigation_graph_returns_subgraph(self):
        """Investigation endpoint returns filtered subgraph."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/investigation",
            params={"investigation_id": "inv_001"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "nodes" in data
        assert "links" in data
        assert "metadata" in data
        assert data["metadata"]["investigation_id"] == "inv_001"

    def test_investigation_graph_filters_node_types(self):
        """include_entities=False excludes entity nodes."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/investigation",
            params={
                "investigation_id": "inv_001",
                "include_entities": False,
                "include_claims": False,
                "include_documents": False,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        node_types = {n["nodeType"] for n in data["nodes"]}
        assert "entity" not in node_types
        assert "claim" not in node_types
        assert "document" not in node_types

    def test_investigation_graph_missing_param(self):
        """422 when investigation_id is not provided."""
        resp = self.client.get("/api/visualization/investigation")
        assert resp.status_code == 422

    # -- GET /api/visualization/neighborhood --

    def test_entity_neighborhood_returns_center(self):
        """Neighborhood endpoint returns center node info."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/neighborhood",
            params={"entity_id": "ent_001"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "center" in data
        assert data["center"]["id"] == "ent_001"
        assert data["center"]["label"] == "Alice"

    def test_entity_neighborhood_not_found(self):
        """Returns empty graph when entity has no nodes."""
        self._setup_mock_exporter(nodes=[])
        resp = self.client.get(
            "/api/visualization/neighborhood",
            params={"entity_id": "nonexistent"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["nodes"] == []
        assert data["links"] == []
        assert "error" in data

    def test_entity_neighborhood_depth_param(self):
        """Accepts depth parameter from 1 to 3."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/neighborhood",
            params={"entity_id": "ent_001", "depth": 2},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["metadata"]["depth"] == 2

    # -- GET /api/visualization/provenance --

    def test_claim_provenance_returns_provenance_links(self):
        """Provenance endpoint extracts links with provenance data."""
        # Use claim-specific sample data so the first node is a claim
        claim_nodes = [SAMPLE_NODES[3]]  # claim_001
        claim_links = [SAMPLE_LINKS[2]]  # claim_001 -> doc_001
        self._setup_mock_exporter(nodes=claim_nodes, links=claim_links)
        resp = self.client.get(
            "/api/visualization/provenance",
            params={"claim_id": "claim_001"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "claim" in data
        assert data["claim"]["id"] == "claim_001"
        assert "provenance_links" in data
        pl = data["provenance_links"]
        assert len(pl) >= 1

    def test_claim_provenance_not_found(self):
        """Returns empty graph when claim not found."""
        self._setup_mock_exporter(nodes=[])
        resp = self.client.get(
            "/api/visualization/provenance",
            params={"claim_id": "nonexistent"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["nodes"] == []
        assert "error" in data

    def test_claim_provenance_extracts_source_docs(self):
        """Provenance links include source_doc from link properties."""
        self._setup_mock_exporter()
        resp = self.client.get(
            "/api/visualization/provenance",
            params={"claim_id": "claim_001", "include_source_documents": True},
        )
        assert resp.status_code == 200
        data = resp.json()
        provenance = data["provenance_links"]
        has_source_doc = any(p.get("source_doc") for p in provenance)
        assert has_source_doc

    # -- GET /api/visualization/stats --

    def test_graph_stats_returns_on_connected(self):
        """Stats endpoint returns data when Neo4j connected."""
        self._setup_mock_exporter()
        resp = self.client.get("/api/visualization/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert data["connected"] is True

    def test_graph_stats_returns_disconnected(self):
        """Stats endpoint returns connected=False when Neo4j unavailable."""
        self._setup_no_exporter()
        resp = self.client.get("/api/visualization/stats")
        assert resp.status_code == 200
        data = resp.json()
        assert data["connected"] is False


if __name__ == "__main__":
    unittest.main()
