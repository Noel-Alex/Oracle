"""Graph quality metrics and validation."""

import logging
import time
from typing import Any

import networkx as nx
from neo4j import GraphDatabase

from oracle.config import settings
from oracle.graph.graph_models import OracleNode

logger = logging.getLogger(__name__)


class GraphQualityChecker:
    """Evaluate graph integrity, connectivity, and data quality."""

    def __init__(self, uri: str | None = None, username: str | None = None, password: str | None = None):
        self.uri = uri or settings.NEO4J_URI
        self.username = username or settings.NEO4J_USERNAME
        self.password = password or settings.NEO4J_PASSWORD

    def run_all_checks(self) -> dict[str, Any]:
        """Run all quality checks and return results."""
        start = time.time()
        results = {
            "check_name": "graph_quality_audit",
            "timestamp": time.time(),
            "checks": {},
            "overall_score": 0.0,
        }

        checks = [
            ("orphan_nodes", self.check_orphan_nodes),
            ("isolated_entities", self.check_isolated_entities),
            ("duplicate_entities", self.check_duplicate_entities),
            ("relationship_integrity", self.check_relationship_integrity),
            ("graph_connectivity", self.check_graph_connectivity),
            ("entity_completeness", self.check_entity_completeness),
            ("embedding_coverage", self.check_embedding_coverage),
        ]

        scores = []
        for name, check_fn in checks:
            try:
                check_result = check_fn()
                results["checks"][name] = check_result
                scores.append(check_result.get("score", 0.0))
            except Exception as e:
                logger.error(f"Quality check '{name}' failed: {e}")
                results["checks"][name] = {"status": "error", "error": str(e), "score": 0.0}
                scores.append(0.0)

        results["overall_score"] = sum(scores) / len(scores) if scores else 0.0
        results["elapsed_seconds"] = time.time() - start
        results["passed_checks"] = sum(1 for s in scores if s >= 80.0)
        results["total_checks"] = len(scores)

        return results

    def check_orphan_nodes(self) -> dict[str, Any]:
        """Find nodes with no relationships."""
        query = """
        MATCH (n)
        WHERE NOT (n)--()
        RETURN labels(n) AS node_type, count(n) AS count
        ORDER BY count DESC
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                orphan_data = [(r["node_type"], r["count"]) for r in result]

        total_orphans = sum(count for _, count in orphan_data)
        total_nodes = self._get_total_node_count()

        orphan_ratio = (total_orphans / total_nodes * 100) if total_nodes > 0 else 0
        # Score: 100 if <1% orphans, 0 if >20% orphans
        score = max(0, 100 - (orphan_ratio - 1) * (100 / 19)) if orphan_ratio > 1 else 100

        return {
            "status": "pass" if orphan_ratio < 5 else "warning" if orphan_ratio < 15 else "fail",
            "total_orphan_nodes": total_orphans,
            "total_nodes": total_nodes,
            "orphan_ratio_percent": round(orphan_ratio, 2),
            "breakdown_by_type": {str(types): count for types, count in orphan_data},
            "score": round(score, 1),
            "recommendation": "Review orphan nodes - they may indicate incomplete ingestion or stale data.",
        }

    def check_isolated_entities(self) -> dict[str, Any]:
        """Find Entity nodes with no connections."""
        query = """
        MATCH (e:Entity)
        WHERE NOT (e)--()
        RETURN count(e) AS isolated_count
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                isolated_count = result.single()["isolated_count"]

        total_entities = self._get_entity_count()
        isolated_ratio = (isolated_count / total_entities * 100) if total_entities > 0 else 0
        score = max(0, 100 - (isolated_ratio - 1) * (100 / 9)) if isolated_ratio > 1 else 100

        return {
            "status": "pass" if isolated_ratio < 2 else "warning" if isolated_ratio < 10 else "fail",
            "isolated_entities": isolated_count,
            "total_entities": total_entities,
            "isolated_ratio_percent": round(isolated_ratio, 2),
            "score": round(score, 1),
        }

    def check_duplicate_entities(self) -> dict[str, Any]:
        """Find potential duplicate entities by name."""
        query = """
        MATCH (e:Entity)
        WITH e.name AS name, e.entity_type AS type, collect(e) AS entities, count(e) AS cnt
        WHERE cnt > 1
        RETURN name, type, cnt, [e IN entities | elementId(e)] AS ids
        ORDER BY cnt DESC
        LIMIT 100
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                duplicates = []
                for r in result:
                    duplicates.append({
                        "name": r["name"],
                        "type": r["type"],
                        "count": r["cnt"],
                        "ids": r["ids"],
                    })

        total_entities = self._get_entity_count()
        duplicate_groups = len(duplicates)
        duplicate_entities = sum(d["count"] for d in duplicates)
        duplicate_ratio = (duplicate_entities / total_entities * 100) if total_entities > 0 else 0
        score = max(0, 100 - duplicate_ratio * 10)

        return {
            "status": "pass" if duplicate_ratio < 1 else "warning" if duplicate_ratio < 5 else "fail",
            "duplicate_groups": duplicate_groups,
            "total_duplicate_entities": duplicate_entities,
            "total_entities": total_entities,
            "duplicate_ratio_percent": round(duplicate_ratio, 2),
            "top_duplicates": duplicates[:10],
            "score": round(score, 1),
        }

    def check_relationship_integrity(self) -> dict[str, Any]:
        """Check for broken relationships (relationships to deleted nodes)."""
        # Neo4j auto-cleans broken relationships, so we check for suspicious patterns
        query = """
        MATCH ()-[r]->()
        RETURN type(r) AS rel_type, count(r) AS count
        ORDER BY count DESC
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                rel_data = {r["rel_type"]: r["count"] for r in result}

        total_rels = sum(rel_data.values())
        
        # Check for self-loops (usually unintended)
        self_loop_query = """
        MATCH (n)-[r]->(n)
        RETURN count(r) AS self_loop_count
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(self_loop_query)
                self_loop_count = result.single()["self_loop_count"]

        self_loop_ratio = (self_loop_count / total_rels * 100) if total_rels > 0 else 0
        score = max(0, 100 - self_loop_ratio * 50)

        return {
            "status": "pass" if self_loop_count == 0 else "warning" if self_loop_ratio < 1 else "fail",
            "total_relationships": total_rels,
            "self_loops": self_loop_count,
            "relationship_types": rel_data,
            "self_loop_ratio_percent": round(self_loop_ratio, 4),
            "score": round(score, 1),
        }

    def check_graph_connectivity(self) -> dict[str, Any]:
        """Measure graph connectivity metrics."""
        # Build a subgraph for analysis (limit for performance)
        query = """
        MATCH (n)
        WITH n LIMIT 5000
        MATCH (n)-[r]-(m)
        RETURN n, r, m
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                G = nx.Graph()
                node_count = 0
                for r in result:
                    n_id = element_id_safe(r["n"])
                    m_id = element_id_safe(r["m"])
                    G.add_edge(n_id, m_id, type=element_id_safe(r["r"]))
                    node_count += 2

        if node_count == 0:
            return {"status": "no_data", "score": 0.0}

        # Connected components
        components = list(nx.connected_components(G))
        largest_component = max(components, key=len) if components else set()
        largest_ratio = len(largest_component) / G.number_of_nodes() * 100 if G.number_of_nodes() > 0 else 0

        # Average degree
        degrees = [d for _, d in G.degree()]
        avg_degree = sum(degrees) / len(degrees) if degrees else 0

        # Graph density
        density = nx.density(G)

        score = min(100, largest_ratio * 0.7 + min(avg_degree * 10, 30))

        return {
            "status": "pass" if largest_ratio > 80 else "warning" if largest_ratio > 50 else "fail",
            "sample_nodes": G.number_of_nodes(),
            "connected_components": len(components),
            "largest_component_size": len(largest_component),
            "largest_component_ratio_percent": round(largest_ratio, 2),
            "average_degree": round(avg_degree, 2),
            "graph_density": round(density, 6),
            "score": round(score, 1),
        }

    def check_entity_completeness(self) -> dict[str, Any]:
        """Check how many entities have full metadata."""
        query = """
        MATCH (e:Entity)
        RETURN 
            count(e) AS total,
            count(CASE WHEN e.description IS NOT NULL THEN e END) AS has_description,
            count(CASE WHEN e.embedding IS NOT NULL THEN e END) AS has_embedding,
            count(CASE WHEN e.metadata IS NOT NULL THEN e END) AS has_metadata,
            count(CASE WHEN (e)--() THEN e END) AS has_relationships
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                row = result.single()
                total = row["total"] or 0
                has_desc = row["has_description"] or 0
                has_embed = row["has_embedding"] or 0
                has_meta = row["has_metadata"] or 0
                has_rels = row["has_relationships"] or 0

        completeness_scores = []
        if total > 0:
            completeness_scores.extend([
                has_desc / total * 100,
                has_embed / total * 100,
                has_meta / total * 100,
                has_rels / total * 100,
            ])

        avg_completeness = sum(completeness_scores) / len(completeness_scores) if completeness_scores else 0

        return {
            "status": "pass" if avg_completeness > 70 else "warning" if avg_completeness > 40 else "fail",
            "total_entities": total,
            "has_description_percent": round(has_desc / total * 100, 1) if total > 0 else 0,
            "has_embedding_percent": round(has_embed / total * 100, 1) if total > 0 else 0,
            "has_metadata_percent": round(has_meta / total * 100, 1) if total > 0 else 0,
            "has_relationships_percent": round(has_rels / total * 100, 1) if total > 0 else 0,
            "avg_completeness_percent": round(avg_completeness, 1),
            "score": round(avg_completeness, 1),
        }

    def check_embedding_coverage(self) -> dict[str, Any]:
        """Check embedding coverage across all node types."""
        query = """
        MATCH (n)
        WITH labels(n) AS node_labels, count(n) AS total,
             count(CASE WHEN n.embedding IS NOT NULL THEN n END) AS embedded
        RETURN node_labels, total, embedded
        """
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                result = session.run(query)
                coverage = {}
                for r in result:
                    label_key = str(r["node_labels"])
                    total = r["total"]
                    embedded = r["embedded"]
                    coverage[label_key] = {
                        "total": total,
                        "embedded": embedded,
                        "coverage_percent": round(embedded / total * 100, 1) if total > 0 else 0,
                    }

        # Overall score
        total_nodes = sum(v["total"] for v in coverage.values())
        total_embedded = sum(v["embedded"] for v in coverage.values())
        overall_coverage = total_embedded / total_nodes * 100 if total_nodes > 0 else 0
        score = overall_coverage

        return {
            "status": "pass" if overall_coverage > 90 else "warning" if overall_coverage > 50 else "fail",
            "total_nodes": total_nodes,
            "total_embedded": total_embedded,
            "overall_coverage_percent": round(overall_coverage, 1),
            "coverage_by_type": coverage,
            "score": round(score, 1),
        }

    def _get_total_node_count(self) -> int:
        query = "MATCH (n) RETURN count(n) AS cnt"
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                return session.run(query).single()["cnt"]

    def _get_entity_count(self) -> int:
        query = "MATCH (e:Entity) RETURN count(e) AS cnt"
        with GraphDatabase.driver(self.uri, auth=(self.username, self.password)) as driver:
            with driver.session() as session:
                return session.run(query).single()["cnt"]


def element_id_safe(record) -> str:
    """Safely extract element ID from a Neo4j record."""
    if hasattr(record, "element_id"):
        return record.element_id
    elif hasattr(record, "id"):
        return str(record.id)
    return str(record)
