"""Graph export for visualization — frontend-friendly JSON for 3d-force-graph.

Exports subgraphs from Neo4j into the {nodes, links} format expected by
vasturiano/3d-force-graph. Supports filtering by investigation, entity,
claim, document, and time range. Export size is bounded via max_nodes and
edge-sampling to keep browser rendering performant.

Node types exported: Document, Chunk, Entity, Claim, Investigation, Inference, Source
Edge types exported: CONTAINS, MENTIONED_IN, RELATES_TO, SUPPORTS,
                     REFUTES, PART_OF, DERIVED_FROM, LINKED_TO, CITED_BY

3d-force-graph format:
{
  "nodes": [
    {
      "id": "<unique id>",
      "label": "<human readable name>",
      "nodeType": "document|chunk|entity|claim|investigation|inference|source",
      "properties": { ... gds scores, provenance, etc. }
    }
  ],
  "links": [
    {
      "source": "<source node id>",
      "target": "<target node id>",
      "type": "<relationship type>",
      "weight": <float>,
      "properties": { ... }
    }
  ]
}

Usage
-----
exporter = GraphExporter(driver, max_nodes=1000, max_edges=3000)
data = await exporter.export(filter_type="document", filter_id="abc123")

Or for a full graph with bounds:
data = await exporter.export_all()

Paginated export for large graphs:
data = await exporter.export_all(page=0, page_size=500)
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)

# Default limits to prevent browser OOM
DEFAULT_MAX_NODES = 1000
DEFAULT_MAX_EDGES = 3000
DEFAULT_PAGE_SIZE = 500

# GDS score properties to include in node export
GDS_PROPERTIES = {
    "pagerank", "community", "betweenness_centrality",
    "degree_centrality",
}

# Node types and their Neo4j labels in priority order for visual weight
NODE_TYPE_CONFIG = {
    "Document": {"nodeType": "document", "id_field": "document_id", "label_field": "title"},
    "Chunk":    {"nodeType": "chunk",    "id_field": "chunk_id",    "label_field": "text"},
    "Entity":   {"nodeType": "entity",   "id_field": "entity_id",   "label_field": "name"},
    "Claim":    {"nodeType": "claim",    "id_field": "claim_id",    "label_field": "body"},
    "Investigation": {"nodeType": "investigation", "id_field": "investigation_id", "label_field": "title"},
    "Inference": {"nodeType": "inference", "id_field": "inference_id", "label_field": "category"},
    "Source":   {"nodeType": "source",   "id_field": "source_id",   "label_field": "url"},
}

# Relationship types to export
RELATIONSHIP_TYPES = [
    "CONTAINS", "MENTIONED_IN", "RELATES_TO",
    "SUPPORTS", "REFUTES", "PART_OF",
    "DERIVED_FROM", "LINKED_TO", "CITED_BY",
]

# JSON schema for validating export output
EXPORT_SCHEMA = {
    "type": "object",
    "required": ["nodes", "links", "metadata"],
    "properties": {
        "nodes": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "label", "nodeType"],
                "properties": {
                    "id": {"type": "string"},
                    "label": {"type": "string"},
                    "nodeType": {
                        "enum": ["document", "chunk", "entity", "claim",
                                 "investigation", "inference", "source"],
                    },
                    "properties": {"type": "object"},
                },
            },
        },
        "links": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["source", "target", "type", "weight"],
                "properties": {
                    "source": {"type": "string"},
                    "target": {"type": "string"},
                    "type": {"type": "string"},
                    "weight": {"type": "number"},
                    "properties": {"type": "object"},
                },
            },
        },
        "metadata": {
            "type": "object",
            "properties": {
                "filter": {"type": "string"},
                "filter_id": {"type": ["string", "null"]},
                "node_count": {"type": "integer"},
                "edge_count": {"type": "integer"},
                "node_types": {"type": "object"},
                "edge_types": {"type": "object"},
                "truncated": {"type": "boolean"},
                "max_nodes": {"type": "integer"},
                "max_edges": {"type": "integer"},
            },
        },
        "truncated": {"type": "boolean"},
        "elapsed_ms": {"type": "number"},
    },
}


@dataclass
class ExportFilter:
    """Defines a subgraph filter for export."""
    filter_type: str = "all"          # all | document | entity | claim | investigation | time_range
    filter_id: Optional[str] = None    # ID of the filter target
    label: Optional[str] = None        # Neo4j node label override
    relationship_type: Optional[str] = None  # Neo4j relationship type override
    time_start: Optional[str] = None   # ISO 8601 start
    time_end: Optional[str] = None     # ISO 8601 end
    min_pagerank: Optional[float] = None  # Minimum PageRank threshold
    community_id: Optional[int] = None    # Only nodes from this community
    max_nodes: int = DEFAULT_MAX_NODES
    max_edges: int = DEFAULT_MAX_EDGES
    _page_offset: int = 0


@dataclass
class ExportResult:
    """Result of a graph export operation."""
    nodes: List[Dict[str, Any]]
    links: List[Dict[str, Any]]
    metadata: Dict[str, Any] = field(default_factory=dict)
    truncated: bool = False
    elapsed_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodes": self.nodes,
            "links": self.links,
            "metadata": self.metadata,
            "truncated": self.truncated,
            "elapsed_ms": self.elapsed_ms,
        }

    def to_json(self) -> str:
        """Serialize to JSON string for 3d-force-graph consumption."""
        return json.dumps(self.to_dict(), indent=2, default=str)

    def validate_schema(self) -> List[str]:
        """Validate export output against EXPORT_SCHEMA.

        Returns a list of validation error messages (empty if valid).
        Uses a simple recursive validator to avoid jsonschema dependency.
        """
        return _validate_simple(self.to_dict(), EXPORT_SCHEMA, "")


class GraphExporter:
    """Exports Neo4j graph data to 3d-force-graph compatible JSON.

    All exports are size-bounded. Large graphs are handled via
    filter-based subgraph extraction and pagination.

    Args:
        driver: AsyncNeo4jDriver instance (connected)
        max_nodes: Maximum nodes in a single export (default 1000)
        max_edges: Maximum edges in a single export (default 3000)
    """

    def __init__(
        self,
        driver,
        max_nodes: int = DEFAULT_MAX_NODES,
        max_edges: int = DEFAULT_MAX_EDGES,
    ):
        self.driver = driver
        self.max_nodes = max_nodes
        self.max_edges = max_edges

    async def export(
        self,
        filter_type: str = "all",
        filter_id: Optional[str] = None,
        label: Optional[str] = None,
        relationship_type: Optional[str] = None,
        time_start: Optional[str] = None,
        time_end: Optional[str] = None,
        min_pagerank: Optional[float] = None,
        community_id: Optional[int] = None,
    ) -> ExportResult:
        """Export a subgraph matching the given filter.

        Args:
            filter_type: One of 'all', 'document', 'entity', 'claim',
                         'investigation', 'time_range'.
            filter_id: ID of the filter target (document_id, entity_id, etc.)
            label: Neo4j node label to filter by (e.g. 'Entity')
            relationship_type: Neo4j relationship type for edges
            time_start: ISO 8601 earliest ingested_at
            time_end: ISO 8601 latest ingested_at
            min_pagerank: Minimum PageRank score for node inclusion
            community_id: Only include nodes in this community

        Returns:
            ExportResult with nodes/links for 3d-force-graph
        """
        f = ExportFilter(
            filter_type=filter_type,
            filter_id=filter_id,
            label=label,
            relationship_type=relationship_type,
            time_start=time_start,
            time_end=time_end,
            min_pagerank=min_pagerank,
            community_id=community_id,
            max_nodes=self.max_nodes,
            max_edges=self.max_edges,
        )
        return await self._export_filtered(f)

    async def export_all(
        self,
        page: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> ExportResult:
        """Export the full graph, paginated to prevent browser OOM.

        Args:
            page: Page number (0-indexed)
            page_size: Nodes per page (default 500)

        Returns:
            ExportResult for the given page
        """
        f = ExportFilter(
            filter_type="all",
            max_nodes=min(page_size, self.max_nodes),
            max_edges=self.max_edges,
            _page_offset=page * page_size,
        )
        return await self._export_filtered(f)

    # ------------------------------------------------------------------
    # Internal implementation
    # ------------------------------------------------------------------

    async def _export_filtered(self, f: ExportFilter) -> ExportResult:
        start = time.monotonic()

        # Build and run the appropriate Cypher query
        node_query, node_params = self._build_node_query(f)
        edge_query, edge_params = self._build_edge_query(f)

        # Fetch nodes
        node_records = await self.driver.run_query(node_query, node_params)
        if not node_records:
            logger.info("export_no_nodes filter_type=%s", f.filter_type)
            return ExportResult(
                nodes=[], links=[],
                metadata={"filter": f.filter_type, "node_count": 0, "edge_count": 0},
            )

        # Build node export list
        nodes = []
        node_ids: Set[str] = set()
        for rec in node_records:
            node = self._format_node(rec, f)
            if node:
                nodes.append(node)
                node_ids.add(node["id"])

            if len(nodes) >= f.max_nodes:
                break

        # Fetch edges between the selected nodes
        link_query, link_params = self._build_link_query(f, node_ids)
        edge_records = await self.driver.run_query(link_query, link_params)

        # Build edge export list
        links = []
        for rec in edge_records or []:
            link = self._format_link(rec)
            if link and link["source"] in node_ids and link["target"] in node_ids:
                links.append(link)
                if len(links) >= f.max_edges:
                    break

        elapsed = (time.monotonic() - start) * 1000
        truncated = len(node_records) > f.max_nodes or (edge_records and len(links) >= f.max_edges)

        metadata = {
            "filter": f.filter_type,
            "filter_id": f.filter_id,
            "node_count": len(nodes),
            "edge_count": len(links),
            "node_types": self._count_node_types(nodes),
            "edge_types": self._count_edge_types(links),
            "truncated": truncated,
            "max_nodes": f.max_nodes,
            "max_edges": f.max_edges,
        }

        result = ExportResult(
            nodes=nodes,
            links=links,
            metadata=metadata,
            truncated=truncated,
            elapsed_ms=elapsed,
        )

        logger.info(
            "graph_exported nodes=%d edges=%d filter=%s elapsed=%.0fms",
            len(nodes), len(links), f.filter_type, elapsed,
        )
        return result

    def _build_node_query(self, f: ExportFilter) -> Tuple[str, Dict[str, Any]]:
        """Build Cypher query for fetching filtered nodes."""
        params: Dict[str, Any] = {}

        # Determine which labels to query
        if f.label:
            labels = [f.label]
        elif f.filter_type == "document":
            labels = ["Document"]
        elif f.filter_type == "entity":
            labels = ["Entity"]
        elif f.filter_type == "claim":
            labels = ["Claim"]
        elif f.filter_type == "investigation":
            labels = ["Investigation"]
        else:
            labels = list(NODE_TYPE_CONFIG.keys())

        # Build query: each label gets its own MATCH + UNION
        clauses = []
        for i, label in enumerate(labels):
            cfg = NODE_TYPE_CONFIG.get(label)
            if not cfg:
                continue

            id_field = cfg["id_field"]
            label_field = cfg["label_field"]

            clause = f"MATCH (n:{label})"

            conditions = []

            # Filter by specific ID
            if f.filter_id and i == 0:
                param_name = f"filter_id_{i}"
                conditions.append(f"n.{id_field} = ${param_name}")
                params[param_name] = f.filter_id

            # Time range filter (on ingested_at or created_at)
            if f.time_start:
                conditions.append("n.ingested_at >= $time_start OR n.created_at >= $time_start")
                params["time_start"] = f.time_start
            if f.time_end:
                conditions.append("n.ingested_at <= $time_end OR n.created_at <= $time_end")
                params["time_end"] = f.time_end

            # PageRank filter
            if f.min_pagerank is not None:
                conditions.append("n.pagerank >= $min_pagerank")
                params["min_pagerank"] = f.min_pagerank

            # Community filter
            if f.community_id is not None:
                conditions.append("n.community = $community_id")
                params["community_id"] = f.community_id

            if conditions:
                clause += " WHERE " + " AND ".join(conditions)

            # RETURN clause
            ret = f"""
            RETURN n.{id_field} AS _id,
                   n.{label_field} AS _label,
                   n.entity_id AS entity_id,
                   n.document_id AS document_id,
                   n.chunk_id AS chunk_id,
                   n.claim_id AS claim_id,
                   n.investigation_id AS investigation_id,
                   n.inference_id AS inference_id,
                   n.source_id AS source_id,
                   n.entity_type AS entity_type,
                   n.type AS type,
                   n.status AS status,
                   n.category AS category,
                   n.confidence AS confidence,
                   n.title AS title,
                   n.url AS url,
                   n.body AS body,
                   n.text AS text,
                   n.pagerank AS pagerank,
                   n.community AS community,
                   n.betweenness_centrality AS betweenness_centrality,
                   n.degree_centrality AS degree_centrality,
                   n.file_size AS file_size,
                   n.file_type AS file_type,
                   n.ingested_at AS ingested_at,
                   n.created_at AS created_at,
                   "{label}" AS _node_label
            """
            clause += ret
            clauses.append(clause)

            # Add LIMIT to the last clause to cap results
            if label == labels[-1]:
                offset = f._page_offset
                order = "coalesce(n.pagerank, 0)"
                if f.filter_type == "time_range":
                    order = "coalesce(n.ingested_at, n.created_at, '')"
                clauses[-1] += f"\nORDER BY {order} DESC\nSKIP {offset}\nLIMIT {f.max_nodes}"

        if not clauses:
            return "RETURN [] AS nodes", params

        node_query = "\nUNION ALL\n".join(clauses)
        return node_query, params

    def _build_edge_query(self, f: ExportFilter) -> Tuple[str, Dict[str, Any]]:
        """Build Cypher query for fetching all edges among nodes to pre-compute IDs.

        This is a placeholder — the actual edge query is built in _build_link_query
        after we know which node IDs exist.
        """
        params: Dict[str, Any] = {}
        return "RETURN 1", params

    def _build_link_query(
        self, f: ExportFilter, node_ids: Set[str]
    ) -> Tuple[str, Dict[str, Any]]:
        """Build Cypher query for fetching edges between selected nodes.

        FIX: Uses explicit parentheses around the OR groups to prevent
        operator precedence bugs (AND binds tighter than OR).
        """
        if not node_ids:
            return "RETURN 1", {}

        params: Dict[str, Any] = {"node_ids": list(node_ids)}
        rel_filter = ""
        if f.relationship_type:
            rel_filter = f":{f.relationship_type}"

        # Properly parenthesized WHERE clause: (source_conditions) AND (target_conditions)
        query = f"""
        MATCH (a)-[r{rel_filter}]->(b)
        WHERE (a.entity_id IN $node_ids
            OR a.document_id IN $node_ids
            OR a.chunk_id IN $node_ids
            OR a.claim_id IN $node_ids
            OR a.investigation_id IN $node_ids
            OR a.inference_id IN $node_ids
            OR a.source_id IN $node_ids)
          AND (b.entity_id IN $node_ids
            OR b.document_id IN $node_ids
            OR b.chunk_id IN $node_ids
            OR b.claim_id IN $node_ids
            OR b.investigation_id IN $node_ids
            OR b.inference_id IN $node_ids
            OR b.source_id IN $node_ids)
        RETURN a.entity_id   AS source_entity_id,
               a.document_id AS source_document_id,
               a.chunk_id    AS source_chunk_id,
               a.claim_id    AS source_claim_id,
               a.investigation_id AS source_investigation_id,
               a.inference_id   AS source_inference_id,
               a.source_id      AS source_source_id,
               b.entity_id   AS target_entity_id,
               b.document_id AS target_document_id,
               b.chunk_id    AS target_chunk_id,
               b.claim_id    AS target_claim_id,
               b.investigation_id AS target_investigation_id,
               b.inference_id   AS target_inference_id,
               b.source_id      AS target_source_id,
               type(r)       AS rel_type,
               r.weight      AS weight,
               r.confidence  AS rel_confidence,
               r.status      AS rel_status,
               r.provenance  AS rel_provenance,
               r.source_doc  AS rel_source_doc,
               r.created_at  AS rel_created_at
        LIMIT {self.max_edges}
        """
        return query, params

    def _format_node(self, rec: Dict[str, Any], f: ExportFilter) -> Optional[Dict[str, Any]]:
        """Format a Neo4j record into a 3d-force-graph node."""
        node_id = rec.get("_id")
        if not node_id:
            return None

        label = rec.get("_label", "")
        node_label = rec.get("_node_label", "Entity")
        cfg = NODE_TYPE_CONFIG.get(node_label, NODE_TYPE_CONFIG["Entity"])
        node_type = cfg["nodeType"]

        # Truncate text labels for readability
        if len(label) > 120:
            label = label[:117] + "..."

        # Build properties dict — only include non-null fields
        properties: Dict[str, Any] = {}
        for key in (
            "entity_type", "type", "status", "category",
            "confidence", "title", "url", "body", "text",
            "file_size", "file_type", "ingested_at", "created_at",
            "pagerank", "community", "betweenness_centrality",
            "degree_centrality",
        ):
            val = rec.get(key)
            if val is not None and val != "":
                properties[key] = val

        return {
            "id": str(node_id),
            "label": label or node_id,
            "nodeType": node_type,
            "properties": properties,
        }

    def _format_link(self, rec: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Format a Neo4j record into a 3d-force-graph link."""
        source = self._resolve_id(rec, "source")
        target = self._resolve_id(rec, "target")
        if not source or not target:
            return None

        link = {
            "source": str(source),
            "target": str(target),
            "type": rec.get("rel_type", "RELATED"),
            "weight": rec.get("weight", 1.0) or 1.0,
        }

        properties: Dict[str, Any] = {}
        if rec.get("rel_confidence") is not None:
            properties["confidence"] = rec["rel_confidence"]
        if rec.get("rel_status") is not None:
            properties["status"] = rec["rel_status"]
        if rec.get("rel_provenance") is not None:
            properties["provenance"] = rec["rel_provenance"]
        if rec.get("rel_source_doc") is not None:
            properties["source_doc"] = rec["rel_source_doc"]
        if rec.get("rel_created_at") is not None:
            properties["created_at"] = rec["rel_created_at"]
        if properties:
            link["properties"] = properties

        return link

    @staticmethod
    def _resolve_id(rec: Dict[str, Any], prefix: str) -> Optional[str]:
        """Resolve a node id from prefixed record fields."""
        for suffix in ("entity_id", "chunk_id", "claim_id",
                       "investigation_id", "inference_id", "source_id", "document_id"):
            field_name = f"{prefix}_{suffix}"
            val = rec.get(field_name)
            if val:
                return str(val)
        return None

    @staticmethod
    def _count_node_types(nodes: List[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for n in nodes:
            nt = n.get("nodeType", "unknown")
            counts[nt] = counts.get(nt, 0) + 1
        return counts

    @staticmethod
    def _count_edge_types(links: List[Dict[str, Any]]) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for l in links:
            et = l.get("type", "unknown")
            counts[et] = counts.get(et, 0) + 1
        return counts

    # ------------------------------------------------------------------
    # Sync-friendly helper for unit tests (bypasses async driver)
    # ------------------------------------------------------------------

    def export_sync_helper(
        self,
        filter_type: str = "all",
        filter_id: Optional[str] = None,
        label: Optional[str] = None,
        min_pagerank: Optional[float] = None,
        page: int = 0,
        page_size: int = DEFAULT_PAGE_SIZE,
    ) -> Dict[str, Any]:
        """Synchronous export wrapper for unit tests.

        When the driver is a FakeExportDriver (returns plain lists
        instead of awaiting), this method calls _export_filtered
        directly without asyncio.
        """
        f = ExportFilter(
            filter_type=filter_type,
            filter_id=filter_id,
            label=label,
            min_pagerank=min_pagerank,
            max_nodes=self.max_nodes,
            max_edges=self.max_edges,
        )
        if page > 0:
            f._page_offset = page * page_size
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            # Already in an event loop — schedule and block
            fut = asyncio.ensure_future(self._export_filtered(f))
            return loop.run_until_complete(fut).to_dict()
        except RuntimeError:
            pass
        # Fresh or no loop — run synchronously
        loop = asyncio.new_event_loop()
        try:
            result = loop.run_until_complete(self._export_filtered(f))
            return result.to_dict()
        finally:
            loop.close()


# ------------------------------------------------------------------
# Simple JSON schema validator (avoids jsonschema dependency)
# ------------------------------------------------------------------

def _validate_simple(data: Any, schema: Dict[str, Any], path: str) -> List[str]:
    """Recursively validate data against a simplified JSON schema.

    Supports: type, required, properties, items, enum.
    Returns a list of error strings (empty if valid).
    """
    errors: List[str] = []

    # Type check
    expected_type = schema.get("type")
    if expected_type:
        if expected_type == "object" and not isinstance(data, dict):
            errors.append(f"{path or 'root'}: expected object, got {type(data).__name__}")
            return errors
        elif expected_type == "array" and not isinstance(data, list):
            errors.append(f"{path or 'root'}: expected array, got {type(data).__name__}")
            return errors
        elif expected_type == "string" and not isinstance(data, str):
            # Allow None for nullable
            if data is not None:
                errors.append(f"{path}: expected string, got {type(data).__name__}")
                return errors
        elif expected_type == "integer" and not isinstance(data, int):
            errors.append(f"{path}: expected integer, got {type(data).__name__}")
            return errors
        elif expected_type == "number" and not isinstance(data, (int, float)):
            errors.append(f"{path}: expected number, got {type(data).__name__}")
            return errors
        elif expected_type == "boolean" and not isinstance(data, bool):
            errors.append(f"{path}: expected boolean, got {type(data).__name__}")
            return errors

    # Enum check
    enum_vals = schema.get("enum")
    if enum_vals and data not in enum_vals:
        errors.append(f"{path}: value {data!r} not in {enum_vals}")

    # Required fields for objects
    if expected_type == "object" and isinstance(data, dict):
        for req_field in schema.get("required", []):
            if req_field not in data:
                errors.append(f"{path}: missing required field '{req_field}'")

        # Validate properties
        properties = schema.get("properties", {})
        for key, value_schema in properties.items():
            if key in data:
                errors.extend(_validate_simple(data[key], value_schema, f"{path}.{key}"))

    # Items for arrays
    if expected_type == "array" and isinstance(data, list):
        items_schema = schema.get("items")
        if items_schema:
            for i, item in enumerate(data):
                errors.extend(_validate_simple(item, items_schema, f"{path}[{i}]"))

    return errors
