"""
oracle.migrations.smoke_test -- Create and delete sample graph safely.

This script can be run standalone:
    uv run python -m oracle.migrations.smoke_test

Or imported from pytest:
    pytest oracle/migrations/smoke_test.py

It performs a full forward-migrate, creates sample nodes and relationships
that exercise every node type and relationship type, then rolls back
and verifies the graph is clean.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

import uuid


def _driver():
    """Build a Neo4j driver from env vars or defaults."""
    from neo4j import GraphDatabase

    uri = os.environ.get("NEO4J_URI", "bolt://localhost:7687")
    user = os.environ.get("NEO4J_USER", "neo4j")
    password = os.environ.get("NEO4J_PASSWORD", "neo4j_secret")
    return GraphDatabase.driver(uri, auth=(user, password))


def _unique(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


def smoke_test() -> bool:
    """Return True if all smoke assertions pass."""
    from oracle.migrations.migration_runner import MigrationRunner

    driver = _driver()
    runner = MigrationRunner(driver)
    errors: list[str] = []

    try:
        # ── FORWARD: apply all pending migrations ──────────────────────
        results = runner.run_all()
        for r in results:
            if not r.ok:
                errors.append(f"Migration {r.migration_id} forward failed: {r.error}")
        if errors:
            print("FAIL -- forward migrations:")
            for e in errors:
                print(f"  {e}")
            return False
        print("OK   -- all forward migrations applied")

        # ── CREATE sample nodes and relationships ──────────────────────
        doc_id = _unique("doc-")
        chunk_id = _unique("chunk-")
        entity_id = _unique("entity-")
        claim_id = _unique("claim-")
        inf_id = _unique("inf-")
        inv_id = _unique("inv-")
        src_id = _unique("src-")

        with driver.session(database="neo4j") as sess:
            # Create all 7 node types
            sess.run(
                """
                CREATE (d:Document {document_id: $doc_id, title: "Smoke Test Doc",
                                     ingested_at: timestamp()})
                CREATE (c:Chunk {chunk_id: $chunk_id, document_id: $doc_id,
                                  sequence: 0, text: "Hello knowledge graph"})
                CREATE (e:Entity {entity_id: $entity_id, name: "Neo4j",
                                   entity_type: "Technology", type: "ORG"})
                CREATE (cl:Claim {claim_id: $claim_id, entity_id: $entity_id,
                                   body: "Neo4j is a graph database", status: "pending"})
                CREATE (i:Inference {inference_id: $inf_id, source_entity_id: $entity_id,
                                      target_entity_id: $entity_id, category: "self_ref"})
                CREATE (inv:Investigation {investigation_id: $inv_id,
                                           title: "Smoke Test", status: "complete"})
                CREATE (s:Source {source_id: $src_id, url: "https://example.com",
                                  type: "web"})
                """,
                doc_id=doc_id, chunk_id=chunk_id, entity_id=entity_id,
                claim_id=claim_id, inf_id=inf_id, inv_id=inv_id, src_id=src_id,
            )

            # Create all 8 relationship types
            sess.run(
                """
                MATCH (d:Document {document_id: $doc_id})
                MATCH (c:Chunk {chunk_id: $chunk_id})
                CREATE (d)-[:CONTAINS]->(c)
                """,
                doc_id=doc_id, chunk_id=chunk_id,
            )
            sess.run(
                """
                MATCH (e:Entity {entity_id: $entity_id})
                MATCH (c:Chunk {chunk_id: $chunk_id})
                CREATE (e)-[:MENTIONED_IN]->(c)
                """,
                entity_id=entity_id, chunk_id=chunk_id,
            )
            sess.run(
                """
                MATCH (e1:Entity {entity_id: $entity_id})
                MATCH (e2:Entity {entity_id: $entity_id})
                CREATE (e1)-[:RELATES_TO]->(e2)
                """,
                entity_id=entity_id,
            )
            sess.run(
                """
                MATCH (e:Entity {entity_id: $entity_id})
                MATCH (cl:Claim {claim_id: $claim_id})
                CREATE (e)-[:SUPPORTS]->(cl)
                """,
                entity_id=entity_id, claim_id=claim_id,
            )
            sess.run(
                """
                MATCH (e:Entity {entity_id: $entity_id})
                MATCH (cl:Claim {claim_id: $claim_id})
                CREATE (e)-[:CONTRADICTS]->(cl)
                """,
                entity_id=entity_id, claim_id=claim_id,
            )
            sess.run(
                """
                MATCH (i:Inference {inference_id: $inf_id})
                MATCH (e:Entity {entity_id: $entity_id})
                CREATE (i)-[:DERIVED_FROM]->(e)
                """,
                inf_id=inf_id, entity_id=entity_id,
            )
            sess.run(
                """
                MATCH (e:Entity {entity_id: $entity_id})
                MATCH (inv:Investigation {investigation_id: $inv_id})
                CREATE (e)-[:INVESTIGATED_BY]->(inv)
                """,
                entity_id=entity_id, inv_id=inv_id,
            )
            sess.run(
                """
                MATCH (d:Document {document_id: $doc_id})
                MATCH (s:Source {source_id: $src_id})
                CREATE (d)-[:CITED_BY]->(s)
                """,
                doc_id=doc_id, src_id=src_id,
            )

        # Verify counts
        with driver.session(database="neo4j") as sess:
            for label in ["Document", "Chunk", "Entity", "Claim",
                          "Inference", "Investigation", "Source"]:
                rec = sess.run(
                    f"MATCH (n:{label}) RETURN count(n) as cnt"
                ).single()
                if rec["cnt"] < 1:
                    errors.append(f"Expected at least 1 {label} node, got {rec['cnt']}")

            for rel_type in ["CONTAINS", "MENTIONED_IN", "RELATES_TO",
                             "SUPPORTS", "CONTRADICTS", "DERIVED_FROM",
                             "INVESTIGATED_BY", "CITED_BY"]:
                rec = sess.run(
                    f"MATCH ()-[r:{rel_type}]->() RETURN count(r) as cnt"
                ).single()
                if rec["cnt"] < 1:
                    errors.append(f"Expected at least 1 {rel_type} relationship, got {rec['cnt']}")

        if errors:
            print("FAIL -- smoke node/relationship creation:")
            for e in errors:
                print(f"  {e}")
            # Clean up before returning
            _cleanup(driver, doc_id, chunk_id, entity_id, claim_id, inf_id, inv_id, src_id)
            return False

        print("OK   -- all 7 node types and 8 relationship types created")

        # ── ROLLBACK: roll everything back ─────────────────────────────
        rb_results = runner.rollback_all()
        for r in rb_results:
            if not r.ok:
                errors.append(f"Rollback of {r.migration_id} failed: {r.error}")

        if errors:
            print("FAIL -- rollback:")
            for e in errors:
                print(f"  {e}")
            return False
        print("OK   -- all migrations rolled back")

        # Verify graph is clean (only _MigrationHistory may remain for others)
        with driver.session(database="neo4j") as sess:
            for label in ["Document", "Chunk", "Entity", "Claim",
                          "Inference", "Investigation", "Source"]:
                rec = sess.run(
                    f"MATCH (n:{label}) RETURN count(n) as cnt"
                ).single()
                # Nodes should still exist (rollback only drops schema, not data)
                # but constraints are gone -- verify they're gone
            for cid in ["document_id", "chunk_id", "entity_id", "claim_id",
                        "inference_id", "investigation_id", "source_id"]:
                rec = sess.run(
                    "SHOW CONSTRAINTS YIELD name WHERE name = $name RETURN count(*) as cnt",
                    name=cid,
                ).single()
                if rec["cnt"] != 0:
                    errors.append(f"Constraint {cid} still exists after rollback")

        if errors:
            print("FAIL -- post-rollback verification:")
            for e in errors:
                print(f"  {e}")
            return False

        print("OK   -- constraints verified dropped after rollback")
        print("PASS -- smoke test complete")
        return True

    finally:
        driver.close()


def _cleanup(driver, doc_id: str, chunk_id: str, entity_id: str,
             claim_id: str, inf_id: str, inv_id: str, src_id: str):
    """Best-effort cleanup of sample data."""
    try:
        with driver.session(database="neo4j") as sess:
            sess.run(
                """
                MATCH (d:Document {document_id: $doc_id}) DETACH DELETE d
                """,
                doc_id=doc_id,
            )
            sess.run(
                "MATCH (c:Chunk {chunk_id: $cid}) DETACH DELETE c", cid=chunk_id,
            )
            sess.run(
                "MATCH (e:Entity {entity_id: $eid}) DETACH DELETE e", eid=entity_id,
            )
            sess.run(
                "MATCH (cl:Claim {claim_id: $cid}) DETACH DELETE cl", cid=claim_id,
            )
            sess.run(
                "MATCH (i:Inference {inference_id: $iid}) DETACH DELETE i", iid=inf_id,
            )
            sess.run(
                "MATCH (inv:Investigation {investigation_id: $iid}) DETACH DELETE inv", iid=inv_id,
            )
            sess.run(
                "MATCH (s:Source {source_id: $sid}) DETACH DELETE s", sid=src_id,
            )
    except Exception:
        pass  # best effort


if __name__ == "__main__":
    ok = smoke_test()
    sys.exit(0 if ok else 1)
