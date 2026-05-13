"""oracle.migrations.schema -- Central registry of all Cypher schema objects.

This single file is the authoritative source of truth for every constraint,
index, node type, and relationship definition in the ORACLE knowledge graph.
It is kept in sync with the migration files.  Use it for:
  - Schema documentation
  - Quick inspection of what labels/properties exist
  - Generating diagrams or ERDs
"""

# ── Node type definitions ───────────────────────────────────────────────────
# Each node has a canonical unique property (used as the UNIQUE constraint).

NODES = {
    "Document": {
        "unique_property": "document_id",
        "description": "An ingested document (PDF, email, article, etc.)",
        "properties": ["document_id", "title", "source_id", "ingested_at", "file_size", "file_type", "summary"],
    },
    "Chunk": {
        "unique_property": "chunk_id",
        "description": "A text segment from a Document, produced by chunker",
        "properties": ["chunk_id", "document_id", "sequence", "text", "embedding_ref"],
    },
    "Entity": {
        "unique_property": "entity_id",
        "description": "Named entity extracted from text (GLiNER2 / spaCy)",
        "properties": ["entity_id", "name", "type", "entity_type", "first_seen",
                      "metadata", "description"],
    },
    "Claim": {
        "unique_property": "claim_id",
        "description": "A factual claim linked to an Entity",
        "properties": ["claim_id", "body", "status", "entity_id", "extracted_at",
                       "confidence"],
    },
    "Inference": {
        "unique_property": "inference_id",
        "description": "A derived relationship between two Entities",
        "properties": ["inference_id", "source_entity_id", "target_entity_id",
                      "category", "confidence", "derived_at"],
    },
    "Investigation": {
        "unique_property": "investigation_id",
        "description": "A user-initiated investigation thread over the graph",
        "properties": ["investigation_id", "title", "query", "status",
                      "created_at", "completed_at", "summary"],
    },
    "Source": {
        "unique_property": "source_id",
        "description": "External knowledge source (URL, API, database)",
        "properties": ["source_id", "url", "type", "name", "last_checked",
                       "metadata"],
    },
}

# ── Relationship type definitions ───────────────────────────────────────────
# Format: (FROM_LABEL) -REL> (TO_LABEL)
# A relationship can connect multiple label pairs; we list the canonical ones.

RELATIONSHIPS = [
    { "type": "CONTAINS",       "from": "Document",     "to": "Chunk",
      "description": "A Document contains ordered Chunks" },
    { "type": "MENTIONED_IN",   "from": "Entity",       "to": "Chunk",
      "description": "An Entity is mentioned in a Chunk" },
    { "type": "RELATES_TO",     "from": "Entity",       "to": "Entity",
      "description": "General relationship between two Entities" },
    { "type": "SUPPORTS",       "from": "Entity",       "to": "Claim",
      "description": "An Entity supports a Claim" },
    { "type": "CONTRADICTS",    "from": "Entity",       "to": "Claim",
      "description": "An Entity contradicts a Claim" },
    { "type": "DERIVED_FROM",   "from": "Inference",    "to": "Entity",
      "description": "An Inference is derived from an Entity" },
    { "type": "INVESTIGATED_BY","from": "Entity",       "to": "Investigation",
      "description": "An Entity is part of an Investigation" },
    { "type": "CITED_BY",       "from": "Document",     "to": "Source",
      "description": "A Document is cited by a Source" },
]

# ── Constraints (auto-created via UNIQUE) ───────────────────────────────────
CONSTRAINTS = [
    { "id": "document_id",        "label": "Document",      "property": "document_id" },
    { "id": "chunk_id",           "label": "Chunk",         "property": "chunk_id" },
    { "id": "entity_id",          "label": "Entity",        "property": "entity_id" },
    { "id": "claim_id",           "label": "Claim",         "property": "claim_id" },
    { "id": "inference_id",       "label": "Inference",     "property": "inference_id" },
    { "id": "investigation_id",   "label": "Investigation", "property": "investigation_id" },
    { "id": "source_id",          "label": "Source",        "property": "source_id" },
    { "id": "migration_history_id", "label": "_MigrationHistory", "property": "migration_id" },
]

# ── Indexes (non-unique query optimisation) ─────────────────────────────────
INDEXES = [
    # Document
    { "id": "document_title",          "label": "Document",      "properties": ["title"] },
    { "id": "document_source_id",      "label": "Document",      "properties": ["source_id"] },
    { "id": "document_ingested_at",    "label": "Document",      "properties": ["ingested_at"] },

    # Chunk
    { "id": "chunk_document_id",       "label": "Chunk",         "properties": ["document_id"] },
    { "id": "chunk_sequence",          "label": "Chunk",         "properties": ["sequence"] },
    { "id": "chunk_doc_sequence",      "label": "Chunk",         "properties": ["document_id", "sequence"] },

    # Entity
    { "id": "entity_name",             "label": "Entity",        "properties": ["name"] },
    { "id": "entity_type",             "label": "Entity",        "properties": ["type"] },
    { "id": "entity_entity_type",      "label": "Entity",        "properties": ["entity_type"] },
    { "id": "entity_type_name",        "label": "Entity",        "properties": ["entity_type", "name"] },

    # Claim
    { "id": "claim_body",              "label": "Claim",         "properties": ["body"] },
    { "id": "claim_status",            "label": "Claim",         "properties": ["status"] },
    { "id": "claim_entity_id",         "label": "Claim",         "properties": ["entity_id"] },

    # Inference
    { "id": "inference_source_id",     "label": "Inference",     "properties": ["source_entity_id"] },
    { "id": "inference_target_id",     "label": "Inference",     "properties": ["target_entity_id"] },
    { "id": "inference_category",      "label": "Inference",     "properties": ["category"] },
    { "id": "inference_source_target", "label": "Inference",     "properties": ["source_entity_id", "target_entity_id"] },

    # Investigation
    { "id": "investigation_status",    "label": "Investigation", "properties": ["status"] },

    # Source
    { "id": "source_url",              "label": "Source",        "properties": ["url"] },
    { "id": "source_type",             "label": "Source",        "properties": ["type"] },
]

# ── Convenient combined registry ─────────────────────────────────────────────
MIGRATIONS = {
    "nodes": NODES,
    "relationships": RELATIONSHIPS,
    "constraints": CONSTRAINTS,
    "indexes": INDEXES,
}
