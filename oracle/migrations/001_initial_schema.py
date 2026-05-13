"""
Initial ORACLE knowledge graph schema: constraints and indexes for all node and
relationship types required by the ingestion, investigation, and reporting
subsystems.

Constraints use Neo4j 5 UNIQUE semantics -- each node type has a unique
property that doubles as the primary identifier.  Indexes are added on foreign-
key-like properties and high-cardinality query fields.

Migration version is encoded in the file name (001_...). The filename is the
migration_id returned by the migration runner.
"""

# ── 001_initial_schema.py ──────────────────────────────────────────────

MIGRATION_ID = "001_initial_schema"
DEPENDS_ON: list[str] = []          # first migration; no dependencies
DESCRIPTION = "Create all ORACLE knowledge graph constraints, indexes, and node types."

# Forward Cypher statements -------------------------------------------------
FORWARD = [
    # ── Constraints ───────────────────────────────────────────────────────
    # Each node type gets a UNIQUE constraint on its canonical id field.
    # Neo4j automatically creates a backing B-tree index -- DO NOT also
    # call CREATE INDEX on the same label+property pair (causes error in 5.x).

    "CREATE CONSTRAINT document_id IF NOT EXISTS FOR (d:Document) REQUIRE d.document_id IS UNIQUE",
    "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (c:Chunk) REQUIRE c.chunk_id IS UNIQUE",
    "CREATE CONSTRAINT entity_id IF NOT EXISTS FOR (e:Entity) REQUIRE e.entity_id IS UNIQUE",
    "CREATE CONSTRAINT claim_id IF NOT EXISTS FOR (cl:Claim) REQUIRE cl.claim_id IS UNIQUE",
    "CREATE CONSTRAINT inference_id IF NOT EXISTS FOR (i:Inference) REQUIRE i.inference_id IS UNIQUE",
    "CREATE CONSTRAINT investigation_id IF NOT EXISTS FOR (inv:Investigation) REQUIRE inv.investigation_id IS UNIQUE",
    "CREATE CONSTRAINT source_id IF NOT EXISTS FOR (s:Source) REQUIRE s.source_id IS UNIQUE",

    # ── Indexes (non-unique, property-level query optimisation) ────────────
    # Foreign-key-like fields used in MATCH WHERE clauses.

    "CREATE INDEX document_title IF NOT EXISTS FOR (d:Document) ON (d.title)",
    "CREATE INDEX document_source_id IF NOT EXISTS FOR (d:Document) ON (d.source_id)",
    "CREATE INDEX document_ingested_at IF NOT EXISTS FOR (d:Document) ON (d.ingested_at)",

    "CREATE INDEX chunk_document_id IF NOT EXISTS FOR (c:Chunk) ON (c.document_id)",
    "CREATE INDEX chunk_sequence IF NOT EXISTS FOR (c:Chunk) ON (c.sequence)",

    "CREATE INDEX entity_name IF NOT EXISTS FOR (e:Entity) ON (e.name)",
    "CREATE INDEX entity_type IF NOT EXISTS FOR (e:Entity) ON (e.type)",
    "CREATE INDEX entity_entity_type IF NOT EXISTS FOR (e:Entity) ON (e.entity_type)",   # GLiNER label

    "CREATE INDEX claim_body IF NOT EXISTS FOR (cl:Claim) ON (cl.body)",
    "CREATE INDEX claim_status IF NOT EXISTS FOR (cl:Claim) ON (cl.status)",
    "CREATE INDEX claim_entity_id IF NOT EXISTS FOR (cl:Claim) ON (cl.entity_id)",

    "CREATE INDEX inference_source_id IF NOT EXISTS FOR (i:Inference) ON (i.source_entity_id)",
    "CREATE INDEX inference_target_id IF NOT EXISTS FOR (i:Inference) ON (i.target_entity_id)",
    "CREATE INDEX inference_category IF NOT EXISTS FOR (i:Inference) ON (i.category)",

    "CREATE INDEX investigation_status IF NOT EXISTS FOR (inv:Investigation) ON (inv.status)",

    "CREATE INDEX source_url IF NOT EXISTS FOR (s:Source) ON (s.url)",
    "CREATE INDEX source_type IF NOT EXISTS FOR (s:Source) ON (s.type)",

    # ── Composite indexes for common join patterns ────────────────────────
    "CREATE INDEX chunk_doc_sequence IF NOT EXISTS FOR (c:Chunk) ON (c.document_id, c.sequence)",
    "CREATE INDEX entity_type_name IF NOT EXISTS FOR (e:Entity) ON (e.entity_type, e.name)",
    "CREATE INDEX inference_source_target IF NOT EXISTS FOR (i:Inference) ON (i.source_entity_id, i.target_entity_id)",
]

# Rollback Cypher statements ------------------------------------------------
# Drops everything in reverse dependency order.  Safe to re-run after FORWARD.
ROLLBACK = [
    # Unique constraints (dropping implicitly removes the backing index)
    "DROP CONSTRAINT document_id IF EXISTS",
    "DROP CONSTRAINT chunk_id IF EXISTS",
    "DROP CONSTRAINT entity_id IF EXISTS",
    "DROP CONSTRAINT claim_id IF EXISTS",
    "DROP CONSTRAINT inference_id IF EXISTS",
    "DROP CONSTRAINT investigation_id IF EXISTS",
    "DROP CONSTRAINT source_id IF EXISTS",

    # Manual indexes (the ones NOT auto-created by constraints)
    "DROP INDEX document_title IF EXISTS",
    "DROP INDEX document_source_id IF EXISTS",
    "DROP INDEX document_ingested_at IF EXISTS",
    "DROP INDEX chunk_document_id IF EXISTS",
    "DROP INDEX chunk_sequence IF EXISTS",
    "DROP INDEX entity_name IF EXISTS",
    "DROP INDEX entity_type IF EXISTS",
    "DROP INDEX entity_entity_type IF EXISTS",
    "DROP INDEX claim_body IF EXISTS",
    "DROP INDEX claim_status IF EXISTS",
    "DROP INDEX claim_entity_id IF EXISTS",
    "DROP INDEX inference_source_id IF EXISTS",
    "DROP INDEX inference_target_id IF EXISTS",
    "DROP INDEX inference_category IF EXISTS",
    "DROP INDEX investigation_status IF EXISTS",
    "DROP INDEX source_url IF EXISTS",
    "DROP INDEX source_type IF EXISTS",
    "DROP INDEX chunk_doc_sequence IF EXISTS",
    "DROP INDEX entity_type_name IF EXISTS",
    "DROP INDEX inference_source_target IF EXISTS",
]


def forward_queries() -> list[str]:
    return FORWARD


def rollback_queries() -> list[str]:
    return ROLLBACK
