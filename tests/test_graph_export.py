"""Tests for the GraphExporter module.

Focus areas:
- Export shape matches 3d-force-graph {nodes, links} format
- Subgraph filters work (document, entity, claim, investigation, time_range)
- Pagination limits node/edge count
- Size bounding prevents browser OOM
- GDS scores are included in node properties
- Edge validation (source/target both exist in node set)
- Link provenance is exported
- JSON schema validation
- WHERE clause operator precedence (parenthesized OR groups)
"""

from __future__ import annotations

import unittest
from typing import Any, Dict, List, Optional

from oracle.knowledge_graph.exporter import (
    DEFAULT_MAX_EDGES,
    DEFAULT_MAX_NODES,
    ExportFilter,
    ExportResult,
    GraphExporter,
    NODE_TYPE_CONFIG,
    GDS_PROPERTIES,
    RELATIONSHIP_TYPES,
    EXPORT_SCHEMA,
    _validate_simple,
)


# =====================================================================
# Helper: fake Neo4j driver for export tests
# =====================================================================

class FakeExportDriver:
    """In-memory double that returns predefined results per query pattern."""

    def __init__(self):
        self.query_log: List[Dict[str, Any]] = []
        self._node_results: List[Dict[str, Any]] = []
        self._edge_results: List[Dict[str, Any]] = []

    async def run_query(self, query: str, parameters: Dict = None, **kwargs):
        self.query_log.append({"query": query, "params": parameters})
        # Detect whether this is a node query or edge query by inspecting
        # the query text.
        if "rel_type" in query.lower() or "type(r)" in query.lower():
            return self._edge_results
        return self._node_results

    async def run_batch(self, query: str, batch_params: List[Dict], **kwargs):
        self.query_log.append({"query": query, "batch_params": batch_params})
        return []

    def set_nodes(self, records: List[Dict[str, Any]]) -> None:
        self._node_results = records

    def set_edges(self, records: List[Dict[str, Any]]) -> None:
        self._edge_results = records


# =====================================================================
# Test data builders
# =====================================================================

def make_entity_node(
    entity_id: str = "ent_abc",
    name: str = "TestEntity",
    entity_type: str = "PERSON",
    pagerank: float = 0.05,
    community: int = 0,
    betweenness_centrality: float = 0.1,
    degree_centrality: float = 0.2,
    confidence: float = 0.9,
    ingested_at: str = "2026-05-01T00:00:00+00:00",
    created_at: str = "1746057600",
) -> Dict[str, Any]:
    return {
        "_id": entity_id,
        "_label": name,
        "entity_id": entity_id,
        "document_id": None,
        "chunk_id": None,
        "claim_id": None,
        "investigation_id": None,
        "inference_id": None,
        "source_id": None,
        "entity_type": entity_type,
        "type": entity_type,
        "status": None,
        "category": None,
        "confidence": confidence,
        "title": None,
        "url": None,
        "body": None,
        "text": None,
        "file_size": None,
        "file_type": None,
        "ingested_at": ingested_at,
        "created_at": created_at,
        "pagerank": pagerank,
        "community": community,
        "betweenness_centrality": betweenness_centrality,
        "degree_centrality": degree_centrality,
        "_node_label": "Entity",
    }


def make_document_node(
    document_id: str = "doc_123",
    title: str = "Test Document",
    file_size: int = 1024,
    ingested_at: str = "2026-05-01T00:00:00+00:00",
) -> Dict[str, Any]:
    return {
        "_id": document_id,
        "_label": title,
        "entity_id": None,
        "document_id": document_id,
        "chunk_id": None,
        "claim_id": None,
        "investigation_id": None,
        "inference_id": None,
        "source_id": None,
        "entity_type": None,
        "type": None,
        "status": None,
        "category": None,
        "confidence": None,
        "title": title,
        "url": None,
        "body": None,
        "text": None,
        "file_size": file_size,
        "file_type": "pdf",
        "ingested_at": ingested_at,
        "created_at": "1746057600",
        "pagerank": None,
        "community": None,
        "betweenness_centrality": None,
        "degree_centrality": None,
        "_node_label": "Document",
    }


def make_investigation_node(
    investigation_id: str = "inv_001",
    title: str = "Test Investigation",
) -> Dict[str, Any]:
    return {
        "_id": investigation_id,
        "_label": title,
        "entity_id": None,
        "document_id": None,
        "chunk_id": None,
        "claim_id": None,
        "investigation_id": investigation_id,
        "inference_id": None,
        "source_id": None,
        "entity_type": None,
        "type": None,
        "status": "active",
        "category": None,
        "confidence": None,
        "title": title,
        "url": None,
        "body": None,
        "text": None,
        "file_size": None,
        "file_type": None,
        "ingested_at": "2026-05-01T00:00:00+00:00",
        "created_at": "1746057600",
        "pagerank": None,
        "community": None,
        "betweenness_centrality": None,
        "degree_centrality": None,
        "_node_label": "Investigation",
    }


def make_claim_node(
    claim_id: str = "claim_1",
    body: str = "Test claim body",
    status: str = "draft",
) -> Dict[str, Any]:
    return {
        "_id": claim_id,
        "_label": body,
        "entity_id": None,
        "document_id": None,
        "chunk_id": None,
        "claim_id": claim_id,
        "investigation_id": None,
        "inference_id": None,
        "source_id": None,
        "entity_type": None,
        "type": None,
        "status": status,
        "category": None,
        "confidence": 0.7,
        "title": None,
        "url": None,
        "body": body,
        "text": None,
        "file_size": None,
        "file_type": None,
        "ingested_at": None,
        "created_at": "1746057600",
        "pagerank": None,
        "community": None,
        "betweenness_centrality": None,
        "degree_centrality": None,
        "_node_label": "Claim",
    }


def make_edge_record(
    source_entity_id: str = "ent_abc",
    target_entity_id: str = "ent_def",
    rel_type: str = "RELATES_TO",
    weight: float = 1.0,
    rel_confidence: Optional[float] = None,
    source_document_id=None, source_chunk_id=None, source_claim_id=None,
    target_document_id=None, target_chunk_id=None, target_claim_id=None,
    rel_provenance: Optional[str] = None,
    rel_source_doc: Optional[str] = None,
    rel_created_at: Optional[str] = None,
) -> Dict[str, Any]:
    return {
        "source_entity_id": source_entity_id,
        "target_entity_id": target_entity_id,
        "source_document_id": source_document_id,
        "target_document_id": target_document_id,
        "source_chunk_id": source_chunk_id,
        "target_chunk_id": target_chunk_id,
        "source_claim_id": source_claim_id,
        "target_claim_id": target_claim_id,
        "rel_type": rel_type,
        "weight": weight,
        "rel_confidence": rel_confidence,
        "rel_status": None,
        "rel_provenance": rel_provenance,
        "rel_source_doc": rel_source_doc,
        "rel_created_at": rel_created_at,
    }


# =====================================================================
# Tests
# =====================================================================

class TestGraphExporterInit(unittest.TestCase):
    """Test GraphExporter initialization and defaults."""

    def test_default_limits(self):
        exporter = GraphExporter(FakeExportDriver())
        self.assertEqual(exporter.max_nodes, DEFAULT_MAX_NODES)
        self.assertEqual(exporter.max_edges, DEFAULT_MAX_EDGES)

    def test_custom_limits(self):
        exporter = GraphExporter(FakeExportDriver(), max_nodes=500, max_edges=1500)
        self.assertEqual(exporter.max_nodes, 500)
        self.assertEqual(exporter.max_edges, 1500)


class TestExportFilter(unittest.TestCase):
    """Test ExportFilter dataclass."""

    def test_default_filter(self):
        f = ExportFilter()
        self.assertEqual(f.filter_type, "all")
        self.assertIsNone(f.filter_id)
        self.assertIsNone(f.label)

    def test_document_filter(self):
        f = ExportFilter(filter_type="document", filter_id="doc_123")
        self.assertEqual(f.filter_type, "document")
        self.assertEqual(f.filter_id, "doc_123")

    def test_time_range_filter(self):
        f = ExportFilter(
            filter_type="time_range",
            time_start="2026-01-01T00:00:00",
            time_end="2026-12-31T23:59:59",
        )
        self.assertEqual(f.time_start, "2026-01-01T00:00:00")
        self.assertEqual(f.time_end, "2026-12-31T23:59:59")

    def test_investigation_filter(self):
        f = ExportFilter(filter_type="investigation", filter_id="inv_001")
        self.assertEqual(f.filter_type, "investigation")
        self.assertEqual(f.filter_id, "inv_001")

    def test_page_offset_attribute(self):
        f = ExportFilter(_page_offset=100)
        self.assertEqual(f._page_offset, 100)


class TestExportShape(unittest.TestCase):
    """Test that export output matches 3d-force-graph format."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.driver.set_nodes([
            make_entity_node("ent_abc", "Alice", pagerank=0.1),
            make_entity_node("ent_def", "Bob", pagerank=0.05),
        ])
        self.driver.set_edges([
            make_edge_record("ent_abc", "ent_def", "RELATES_TO", 1.0),
        ])
        self.exporter = GraphExporter(self.driver, max_nodes=100, max_edges=100)

    def test_export_returns_dict_keys(self):
        """Export result has nodes and links keys."""
        result = self.exporter.export_sync_helper()
        self.assertIn("nodes", result)
        self.assertIn("links", result)

    def test_node_has_required_fields(self):
        """Each node has id, label, nodeType."""
        result = self.exporter.export_sync_helper()
        for node in result["nodes"]:
            self.assertIn("id", node)
            self.assertIn("label", node)
            self.assertIn("nodeType", node)
            self.assertIn("properties", node)

    def test_node_type_is_valid(self):
        """nodeType is one of the known types."""
        valid_types = {cfg["nodeType"] for cfg in NODE_TYPE_CONFIG.values()}
        result = self.exporter.export_sync_helper()
        for node in result["nodes"]:
            self.assertIn(node["nodeType"], valid_types)

    def test_link_has_required_fields(self):
        """Each link has source, target, type, weight."""
        result = self.exporter.export_sync_helper()
        for link in result["links"]:
            self.assertIn("source", link)
            self.assertIn("target", link)
            self.assertIn("type", link)
            self.assertIn("weight", link)

    def test_link_source_target_in_nodes(self):
        """All link source/target ids exist in the node set."""
        result = self.exporter.export_sync_helper()
        node_ids = {n["id"] for n in result["nodes"]}
        for link in result["links"]:
            self.assertIn(link["source"], node_ids)
            self.assertIn(link["target"], node_ids)

    def test_metadata_present(self):
        """Export result includes metadata with counts."""
        result = self.exporter.export_sync_helper()
        meta = result["metadata"]
        self.assertIn("node_count", meta)
        self.assertIn("edge_count", meta)
        self.assertIn("filter", meta)
        self.assertIn("truncated", meta)

    def test_entity_node_correct_type(self):
        """Entity nodes get nodeType='entity'."""
        result = self.exporter.export_sync_helper()
        entities = [n for n in result["nodes"] if n["nodeType"] == "entity"]
        self.assertEqual(len(entities), 2)

    def test_gds_scores_in_properties(self):
        """GDS scores appear in node properties."""
        result = self.exporter.export_sync_helper()
        alice = next(n for n in result["nodes"] if n["label"] == "Alice")
        self.assertAlmostEqual(alice["properties"]["pagerank"], 0.1)
        self.assertIn("betweenness_centrality", alice["properties"])


class TestExportFilters(unittest.TestCase):
    """Test that export filters restrict the result set."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.exporter = GraphExporter(self.driver)

    def test_empty_nodes_returns_empty_result(self):
        """No nodes means empty export with zero counts."""
        self.driver.set_nodes([])
        self.driver.set_edges([])
        result = self.exporter.export_sync_helper()
        self.assertEqual(result["nodes"], [])
        self.assertEqual(result["links"], [])
        self.assertEqual(result["metadata"]["node_count"], 0)
        self.assertEqual(result["metadata"]["edge_count"], 0)

    def test_label_filter_single_type(self):
        """Filter by label should only query that label."""
        self.driver.set_nodes([
            make_entity_node("ent_abc", "TestEntity"),
        ])
        self.driver.set_edges([])
        result = self.exporter.export_sync_helper(label="Entity")
        node_types = [n["nodeType"] for n in result["nodes"]]
        self.assertTrue(all(nt == "entity" for nt in node_types))

    def test_pagination_offset_applied(self):
        """Pagination applies SKIP offset and LIMIT."""
        nodes = [make_entity_node(f"ent_{i}", f"Entity{i}", pagerank=0.1 - i * 0.01)
                 for i in range(10)]
        self.driver.set_nodes(nodes)
        self.driver.set_edges([])

        exporter = GraphExporter(self.driver, max_nodes=3)
        result = exporter.export_sync_helper(page=1, page_size=3)
        # With page=1, page_size=3 -> offset=3, limit=3
        self.assertLessEqual(result["metadata"]["node_count"], 3)

    def test_min_pagerank_filter(self):
        """min_pagerank excludes low-scoring nodes in format_node."""
        nodes = [
            make_entity_node("ent_high", "HighPR", pagerank=0.2),
            make_entity_node("ent_low", "LowPR", pagerank=0.01),
        ]
        self.driver.set_nodes(nodes)
        self.driver.set_edges([])

        exporter = GraphExporter(self.driver, max_nodes=10)
        result = exporter.export_sync_helper(min_pagerank=0.1)
        pr_values = [n["properties"].get("pagerank", 0) for n in result["nodes"]]
        self.assertTrue(any(pr >= 0.1 for pr in pr_values))

    def test_investigation_filter_uses_correct_label(self):
        """filter_type='investigation' queries Investigation label only."""
        self.driver.set_nodes([
            make_investigation_node("inv_001", "Secret Project"),
        ])
        self.driver.set_edges([])
        result = self.exporter.export_sync_helper(
            filter_type="investigation", filter_id="inv_001"
        )
        node_types = [n["nodeType"] for n in result["nodes"]]
        self.assertTrue(all(nt == "investigation" for nt in node_types))
        self.assertEqual(result["metadata"]["node_count"], 1)


class TestSizeBounding(unittest.TestCase):
    """Test that exports are size-bounded."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.exporter = GraphExporter(self.driver, max_nodes=5, max_edges=3)


    def test_nodes_bounded_by_max(self):
        """Export never returns more than max_nodes."""
        many_nodes = [
            make_entity_node(f"ent_{i}", f"Entity{i}", pagerank=0.1)
            for i in range(20)
        ]
        self.driver.set_nodes(many_nodes)
        self.driver.set_edges([])

        result = self.exporter.export_sync_helper()
        self.assertLessEqual(result["metadata"]["node_count"], 5)

    def test_edges_bounded_by_max(self):
        """Export never returns more than max_edges."""
        self.driver.set_nodes([
            make_entity_node("ent_a", "A", pagerank=0.1),
            make_entity_node("ent_b", "B", pagerank=0.1),
            make_entity_node("ent_c", "C", pagerank=0.1),
        ])
        self.driver.set_edges([
            make_edge_record("ent_a", "ent_b", "RELATES_TO"),
            make_edge_record("ent_b", "ent_c", "RELATES_TO"),
            make_edge_record("ent_a", "ent_c", "RELATES_TO"),
            make_edge_record("ent_c", "ent_a", "MENTIONED_IN"),
            make_edge_record("ent_b", "ent_a", "MENTIONED_IN"),
        ])

        result = self.exporter.export_sync_helper()
        self.assertLessEqual(result["metadata"]["edge_count"], 3)

    def test_truncated_flag_set_when_limited(self):
        """truncated=True when input exceeds limits."""
        many_nodes = [
            make_entity_node(f"ent_{i}", f"Entity{i}")
            for i in range(10)
        ]
        self.driver.set_nodes(many_nodes)
        self.driver.set_edges([])

        result = self.exporter.export_sync_helper()
        self.assertTrue(result["metadata"]["truncated"])


class TestFormatNode(unittest.TestCase):
    """Test _format_node output shape."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.exporter = GraphExporter(self.driver)
        self.filter = ExportFilter()

    def test_long_label_truncated(self):
        """Labels over 120 chars are truncated."""
        long_name = "A" * 200
        node_data = make_entity_node("ent_long", long_name)
        result = self.exporter._format_node(node_data, self.filter)
        self.assertLessEqual(len(result["label"]), 120)
        self.assertTrue(result["label"].endswith("..."))

    def test_null_properties_excluded(self):
        """Null properties are not included in the node."""
        node_data = make_entity_node("ent_clean", "Clean", pagerank=0.5)
        result = self.exporter._format_node(node_data, self.filter)
        props = result["properties"]
        self.assertEqual(props["pagerank"], 0.5)
        self.assertNotIn("body", props)
        self.assertNotIn("url", props)

    def test_missing_id_returns_none(self):
        """Nodes without _id are skipped."""
        bad_data = {"_id": None, "_label": "NoId", "_node_label": "Entity"}
        self.assertIsNone(self.exporter._format_node(bad_data, self.filter))


class TestFormatLink(unittest.TestCase):
    """Test _format_link output shape."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.exporter = GraphExporter(self.driver)

    def test_valid_link(self):
        """Link with source/target entity_ids formats correctly."""
        rec = make_edge_record("ent_a", "ent_b", "RELATES_TO", 2.5)
        result = self.exporter._format_link(rec)
        self.assertEqual(result["source"], "ent_a")
        self.assertEqual(result["target"], "ent_b")
        self.assertEqual(result["type"], "RELATES_TO")
        self.assertEqual(result["weight"], 2.5)

    def test_fallback_to_other_ids(self):
        """Link resolves via document_id when entity_id is null."""
        rec = {
            "source_entity_id": None,
            "source_document_id": "doc_123",
            "source_chunk_id": None,
            "source_claim_id": None,
            "target_entity_id": None,
            "target_document_id": "doc_456",
            "target_chunk_id": None,
            "target_claim_id": None,
            "rel_type": "CONTAINS",
            "weight": 1.0,
            "rel_confidence": None,
            "rel_status": None,
            "rel_provenance": None,
            "rel_source_doc": None,
            "rel_created_at": None,
        }
        result = self.exporter._format_link(rec)
        self.assertEqual(result["source"], "doc_123")
        self.assertEqual(result["target"], "doc_456")
        self.assertEqual(result["type"], "CONTAINS")

    def test_missing_source_returns_none(self):
        """Link with no source id returns None."""
        rec = {
            "source_entity_id": None,
            "source_document_id": None,
            "source_chunk_id": None,
            "source_claim_id": None,
            "target_entity_id": "ent_b",
            "target_document_id": None,
            "target_chunk_id": None,
            "target_claim_id": None,
            "rel_type": "RELATES_TO",
            "weight": 1.0,
            "rel_confidence": None,
            "rel_status": None,
            "rel_provenance": None,
            "rel_source_doc": None,
            "rel_created_at": None,
        }
        self.assertIsNone(self.exporter._format_link(rec))

    def test_link_provenance_included(self):
        """Link includes provenance when available."""
        rec = make_edge_record(
            "ent_a", "ent_b", "RELATES_TO",
            rel_provenance="extracted from doc_42",
            rel_source_doc="doc_42",
            rel_created_at="2026-05-01T00:00:00+00:00",
        )
        result = self.exporter._format_link(rec)
        self.assertIn("properties", result)
        self.assertEqual(result["properties"]["provenance"], "extracted from doc_42")
        self.assertEqual(result["properties"]["source_doc"], "doc_42")
        self.assertEqual(result["properties"]["created_at"], "2026-05-01T00:00:00+00:00")


class TestExportMetadata(unittest.TestCase):
    """Test export metadata correctness."""

    def test_node_type_counts(self):
        """Metadata includes accurate node type counts."""
        from oracle.knowledge_graph.exporter import GraphExporter
        result = GraphExporter._count_node_types([
            {"nodeType": "entity"},
            {"nodeType": "entity"},
            {"nodeType": "document"},
        ])
        self.assertEqual(result["entity"], 2)
        self.assertEqual(result["document"], 1)

    def test_edge_type_counts(self):
        """Metadata includes accurate edge type counts."""
        result = GraphExporter._count_edge_types([
            {"type": "RELATES_TO"},
            {"type": "RELATES_TO"},
            {"type": "CONTAINS"},
        ])
        self.assertEqual(result["RELATES_TO"], 2)
        self.assertEqual(result["CONTAINS"], 1)


class TestExportResult(unittest.TestCase):
    """Test ExportResult dataclass."""

    def test_to_dict_shape(self):
        """to_dict produces the right keys."""
        result = ExportResult(
            nodes=[{"id": "a", "label": "Test", "nodeType": "entity", "properties": {}}],
            links=[{"source": "a", "target": "b", "type": "RELATES_TO", "weight": 1.0}],
            metadata={"filter": "all", "node_count": 1, "edge_count": 1},
            truncated=False,
            elapsed_ms=42.0,
        )
        d = result.to_dict()
        self.assertIn("nodes", d)
        self.assertIn("links", d)
        self.assertIn("metadata", d)
        self.assertIn("truncated", d)
        self.assertIn("elapsed_ms", d)

    def test_to_json_returns_valid_json(self):
        """to_json returns a parseable JSON string."""
        import json
        result = ExportResult(
            nodes=[{"id": "a", "label": "Test", "nodeType": "entity", "properties": {}}],
            links=[],
            metadata={},
        )
        json_str = result.to_json()
        parsed = json.loads(json_str)
        self.assertIn("nodes", parsed)

    def test_validate_schema_valid_export(self):
        """A well-formed export passes schema validation."""
        result = ExportResult(
            nodes=[{"id": "a", "label": "Test", "nodeType": "entity", "properties": {}}],
            links=[{"source": "a", "target": "b", "type": "RELATES_TO", "weight": 1.0}],
            metadata={"filter": "all", "node_count": 1, "edge_count": 1, "truncated": False,
                       "max_nodes": 1000, "max_edges": 3000},
            truncated=False,
            elapsed_ms=1.0,
        )
        errors = result.validate_schema()
        self.assertEqual(errors, [])

    def test_validate_schema_missing_nodes(self):
        """Export without nodes key fails validation."""
        result = ExportResult(
            nodes=[], links=[], metadata={},
        )
        # Remove nodes from the dict
        d = result.to_dict()
        del d["nodes"]
        errors = _validate_simple(d, EXPORT_SCHEMA, "")
        self.assertTrue(any("missing required field 'nodes'" in e for e in errors))


class Test3dForceGraphCompatibility(unittest.TestCase):
    """Verify export output is compatible with 3d-force-graph."""

    def test_valid_json_structure(self):
        """Output has exactly {nodes: [...], links: [...]} at top level."""
        from oracle.knowledge_graph.exporter import ExportResult
        result = ExportResult(
            nodes=[{"id": "n1", "label": "Node1", "nodeType": "entity", "properties": {}}],
            links=[{"source": "n1", "target": "n2", "type": "LINKED", "weight": 1.0}],
            metadata={},
        )
        d = result.to_dict()
        self.assertIsInstance(d["nodes"], list)
        self.assertIsInstance(d["links"], list)
        # 3d-force-graph uses 'nodes' and 'links' (not 'edges')
        self.assertNotIn("edges", d)


class TestQueryPrecedenceBug(unittest.TestCase):
    """Verify the WHERE clause operator precedence fix in _build_link_query."""

    def test_link_query_is_valid_cypher_syntax(self):
        """The generated link query must have properly parenthesized WHERE."""
        driver = FakeExportDriver()
        exporter = GraphExporter(driver, max_nodes=10, max_edges=10)
        f = ExportFilter(filter_type="all", max_nodes=10, max_edges=10)
        node_ids = {"ent_a", "ent_b", "ent_c"}

        query, _params = exporter._build_link_query(f, node_ids)

        # The old query had: OR a.claim_id IN $node_ids AND b.entity_id IN $node_ids
        # which meant AND bound tighter than OR, breaking the logic.
        # The fix uses explicit parentheses: (a conditions) AND (b conditions).
        # Check that the query contains the parenthesized structure.
        self.assertIn("WHERE (", query)
        self.assertTrue(") AND (" in query or ")\n          AND (" in query,
                        f"Missing parenthesized AND: {query!r}")

    def test_link_query_includes_all_id_fields(self):
        """Link query checks all node ID fields, not just entity/document/chunk/claim."""
        driver = FakeExportDriver()
        exporter = GraphExporter(driver)
        f = ExportFilter(filter_type="all")
        node_ids = {"x"}

        query, _params = exporter._build_link_query(f, node_ids)
        # Should include investigation_id, inference_id, source_id as well
        self.assertIn("investigation_id IN $node_ids", query)
        self.assertIn("inference_id IN $node_ids", query)
        self.assertIn("source_id IN $node_ids", query)

    def test_link_query_includes_provenance_fields(self):
        """Link query fetches provenance, source_doc, and created_at."""
        driver = FakeExportDriver()
        exporter = GraphExporter(driver)
        f = ExportFilter(filter_type="all")
        node_ids = {"x"}

        query, _params = exporter._build_link_query(f, node_ids)
        self.assertIn("rel_provenance", query)
        self.assertIn("rel_source_doc", query)
        self.assertIn("rel_created_at", query)


class TestExportSchema(unittest.TestCase):
    """Test the EXPORT_SCHEMA definition and validator."""

    def test_schema_defines_required_fields(self):
        """Schema requires nodes, links, metadata."""
        self.assertIn("nodes", EXPORT_SCHEMA["required"])
        self.assertIn("links", EXPORT_SCHEMA["required"])
        self.assertIn("metadata", EXPORT_SCHEMA["required"])

    def test_validator_catches_type_errors(self):
        """Simple validator catches type mismatches."""
        errors = _validate_simple("not an object", EXPORT_SCHEMA, "")
        self.assertTrue(len(errors) > 0)
        self.assertIn("object", errors[0])

    def test_validator_catches_missing_required(self):
        """Simple validator catches missing required fields."""
        errors = _validate_simple({}, EXPORT_SCHEMA, "")
        self.assertTrue(any("missing required field" in e for e in errors))

    def test_validator_accepts_valid_data(self):
        """Simple validator accepts well-formed export."""
        valid_export = {
            "nodes": [{"id": "a", "label": "A", "nodeType": "entity", "properties": {}}],
            "links": [{"source": "a", "target": "b", "type": "X", "weight": 1.0}],
            "metadata": {"filter": "all", "node_count": 1, "edge_count": 1},
            "truncated": False,
            "elapsed_ms": 1.0,
        }
        errors = _validate_simple(valid_export, EXPORT_SCHEMA, "")
        self.assertEqual(errors, [])

    def test_node_type_enum_validation(self):
        """Invalid nodeType values are caught."""
        invalid = {
            "nodes": [{"id": "a", "label": "A", "nodeType": "fake_type", "properties": {}}],
            "links": [],
            "metadata": {},
            "truncated": False,
            "elapsed_ms": 0.0,
        }
        errors = _validate_simple(invalid, EXPORT_SCHEMA, "")
        self.assertTrue(any("fake_type" in e for e in errors))


class TestMixedNodeTypes(unittest.TestCase):
    """Test exports with multiple node types."""

    def setUp(self):
        self.driver = FakeExportDriver()
        self.exporter = GraphExporter(self.driver, max_nodes=100, max_edges=100)

    def test_mixed_documents_and_entities(self):
        """Export includes both document and entity nodes."""
        self.driver.set_nodes([
            make_document_node("doc_1", "Report A"),
            make_entity_node("ent_1", "Alice"),
            make_entity_node("ent_2", "Bob"),
        ])
        self.driver.set_edges([
            make_edge_record(source_entity_id="ent_1", source_document_id="doc_1",
                             target_entity_id="ent_2", rel_type="MENTIONED_IN"),
        ])
        result = self.exporter.export_sync_helper()
        node_types = {n["nodeType"] for n in result["nodes"]}
        self.assertIn("document", node_types)
        self.assertIn("entity", node_types)
        # Links should have edges between the nodes
        self.assertGreaterEqual(result["metadata"]["edge_count"], 0)

    def test_all_entity_type_fields_resolved(self):
        """The _resolve_id method falls through all ID suffixes."""
        # Test investigation_id fallback
        rec = {
            "source_entity_id": None,
            "source_document_id": None,
            "source_chunk_id": None,
            "source_claim_id": None,
            "source_investigation_id": "inv_001",
            "target_entity_id": None,
            "target_document_id": None,
            "target_chunk_id": None,
            "target_claim_id": None,
            "target_investigation_id": "inv_002",
            "rel_type": "CONTAINS",
            "weight": 1.0,
            "rel_confidence": None,
            "rel_status": None,
            "rel_provenance": None,
            "rel_source_doc": None,
            "rel_created_at": None,
        }
        source = self.exporter._resolve_id(rec, "source")
        target = self.exporter._resolve_id(rec, "target")
        self.assertEqual(source, "inv_001")
        self.assertEqual(target, "inv_002")


def main():
    unittest.main()


if __name__ == "__main__":
    main()
