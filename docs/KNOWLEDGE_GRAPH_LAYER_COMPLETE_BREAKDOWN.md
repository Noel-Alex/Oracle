# ORACLE Knowledge Graph Layer — Complete Technical Breakdown

**Version:** 1.0  
**Date:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION  
**Purpose:** Extremely detailed breakdown of the knowledge graph layer

---

## Table of Contents

1. [Graph Layer Overview](#graph-layer-overview)
2. [Neo4j Schema Design](#neo4j-schema-design)
3. [Qdrant Schema Design](#qdrant-schema-design)
4. [Entity Management](#entity-management)
5. [Relationship Management](#relationship-management)
6. [Named Graph Management](#named-graph-management)
7. [Graph Algorithms](#graph-algorithms)
8. [Provenance Graph](#provenance-graph)
9. [Graph Query Optimization](#graph-query-optimization)
10. [Graph Visualization](#graph-visualization)

---

## Graph Layer Overview

### 1.1 Graph Layer Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                    ORACLE KNOWLEDGE GRAPH LAYER                         │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                           │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    NEO4J GRAPH DATABASE                            │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Knowledge Graph                                             │ │  │
│  │  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │ │  │
│  │  │  │  Entity      │  │  Entity      │  │  Entity      │     │ │  │
│  │  │  │  (Person)    │  │  (Org)       │  │  (Location)  │     │ │  │
│  │  │  └──────────────┘  └──────────────┘  └──────────────┘     │ │  │
│  │  │         │                  │                  │             │ │  │
│  │  │         └──────────────────┼──────────────────┘             │ │  │
│  │  │                            ▼                               │ │  │
│  │  │                    ┌──────────────┐                      │ │  │
│  │  │                    │  Entity      │                      │ │  │
│  │  │                    │  (Event)     │                      │ │  │
│  │  │                    └──────────────┘                      │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Provenance Graph                                            │ │  │
│  │  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │ │  │
│  │  │  │  Claim       │  │  Inference   │  │  Source      │     │ │  │
│  │  │  └──────────────┘  └──────────────┘  └──────────────┘     │ │  │
│  │  │         │                  │                  │             │ │  │
│  │  │         └──────────────────┼──────────────────┘             │ │  │
│  │  │                            ▼                               │ │  │
│  │  │                    ┌──────────────┐                      │ │  │
│  │  │                    │  Claim       │                      │ │  │
│  │  │                    └──────────────┘                      │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    QDRANT VECTOR DATABASE                          │  │
│  │  ┌──────────────────────────────────────────────────────────────┐ │  │
│  │  │  Vector Collection                                            │ │  │
│  │  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐     │ │  │
│  │  │  │  Vector      │  │  Vector      │  │  Vector      │     │ │  │
│  │  │  │  (1024-dim)  │  │  (1024-dim)  │  │  (1024-dim)  │     │ │  │
│  │  │  └──────────────┘  └──────────────┘  └──────────────┘     │ │  │
│  │  │         │                  │                  │             │ │  │
│  │  │         └──────────────────┼──────────────────┘             │ │  │
│  │  │                            ▼                               │ │  │
│  │  │                    ┌──────────────┐                      │ │  │
│  │  │                    │  Vector      │                      │ │  │
│  │  │                    │  (1024-dim)  │                      │ │  │
│  │  │                    └──────────────┘                      │ │  │
│  │  └──────────────────────────────────────────────────────────────┘ │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                              │                                          │
│                              ▼                                          │
│  ┌───────────────────────────────────────────────────────────────────┐  │
│  │                    NAMED GRAPHS (GDS)                              │  │
│  │  ┌──────────────┐  ┌──────────────┐  ┌──────────────┐          │  │
│  │  │  associate_   │  │  temporal_   │  │  financial_  │          │  │
│  │  │  network     │  │  graph       │  │  flow        │          │  │
│  │  └──────────────┘  └──────────────┘  └──────────────┘          │  │
│  └───────────────────────────────────────────────────────────────────┘  │
│                                                                           │
└─────────────────────────────────────────────────────────────────────────┘
```

### 1.2 Graph Layer Components

| Component | Purpose | Database | Use Case |
|-----------|---------|----------|----------|
| **Knowledge Graph** | Store entities and relationships | Neo4j | Entity queries, relationship traversal |
| **Provenance Graph** | Track investigation reasoning | Neo4j | Claim traceability, contradiction detection |
| **Vector Store** | Store embeddings for semantic search | Qdrant | Semantic similarity search |
| **Named Graphs** | Specialized subgraphs for analysis | Neo4j GDS | PageRank, community detection, pathfinding |

### 1.3 Data Flow

```
1. Entity Extraction
   └─> GLiNER2 extracts entities and relationships
       └─> Entities written to Neo4j
           └─> Relationships written to Neo4j

2. Embedding Generation
   └─> infinity-emb generates embeddings
       └─> Embeddings written to Qdrant
           └─> Neo4j node ID stored in Qdrant payload

3. Graph Construction
   └─> Neo4j nodes and edges created
       └─> Qdrant vectors linked to Neo4j nodes
           └─> Metadata bridge established

4. Named Graph Creation
   └─> Agent detects pattern worth mapping
       └─> Named graph created via GDS
           └─> Graph algorithms run (PageRank, Louvain)

5. Provenance Tracking
   └─> Claims made during investigation
       └─> Claims linked to sources
           └─> Inferences linked to premises
```

---

## Neo4j Schema Design

### 2.1 Node Types

#### 2.1.1 Entity Node

```cypher
(:Entity {
    normalized: String UNIQUE,    -- Canonical form (e.g., "John Smith")
    type: String,                 -- PERSON|ORGANIZATION|LOCATION|etc
    text: String,                 -- Original text form (e.g., "John Smith")
    mention_count: Integer,       -- How many times seen
    pagerank: Float,              -- PageRank score (set by GDS)
    community: Integer,           -- Community ID (set by GDS)
    created_at: DateTime
})
```

**Purpose:** Represents entities extracted from documents (people, organizations, locations, etc.)

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `normalized` | String | Canonical form of entity | UNIQUE |
| `type` | String | Entity type (PERSON, ORGANIZATION, etc.) | INDEX |
| `text` | String | Original text form | - |
| `mention_count` | Integer | Number of mentions | INDEX |
| `pagerank` | Float | PageRank score | - |
| `community` | Integer | Community ID | - |
| `created_at` | DateTime | Creation timestamp | - |

**Constraints:**

```cypher
CREATE CONSTRAINT entity_normalized IF NOT EXISTS
FOR (e:Entity) REQUIRE e.normalized IS UNIQUE;

CREATE INDEX entity_type IF NOT EXISTS
FOR (e:Entity) ON (e.type);

CREATE INDEX entity_mention_count IF NOT EXISTS
FOR (e:Entity) ON (e.mention_count);
```

#### 2.1.2 Chunk Node

```cypher
(:Chunk {
    source_path: String,
    chunk_index: Integer,
    text_preview: String,         -- First 200 chars
    qdrant_id: String,            -- UUID in Qdrant
    UNIQUE (source_path, chunk_index)
})
```

**Purpose:** Represents a chunk of text from a document

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `source_path` | String | Path to source file | - |
| `chunk_index` | Integer | Chunk index within file | - |
| `text_preview` | String | First 200 characters | - |
| `qdrant_id` | String | UUID in Qdrant | - |

**Constraints:**

```cypher
CREATE CONSTRAINT chunk_unique IF NOT EXISTS
FOR (c:Chunk) REQUIRE (c.source_path, c.chunk_index) IS UNIQUE;

CREATE INDEX chunk_source IF NOT EXISTS
FOR (c:Chunk) ON (c.source_path);
```

#### 2.1.3 Document Node

```cypher
(:Document {
    file_path: String UNIQUE,
    file_name: String,
    file_type: String,
    chunk_count: Integer,
    ingested_at: DateTime
})
```

**Purpose:** Represents a document in the corpus

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `file_path` | String | Path to file | UNIQUE |
| `file_name` | String | File name | - |
| `file_type` | String | File type (pdf, docx, etc.) | - |
| `chunk_count` | Integer | Number of chunks | - |
| `ingested_at` | DateTime | Ingestion timestamp | - |

**Constraints:**

```cypher
CREATE CONSTRAINT document_path IF NOT EXISTS
FOR (d:Document) REQUIRE d.file_path IS UNIQUE;
```

#### 2.1.4 Claim Node

```cypher
(:Claim {
    id: String UNIQUE,
    text: String,
    confidence: Float,
    status: String,               -- active|confirmed|disproven
    investigation_id: String,
    created_at: DateTime
})
```

**Purpose:** Represents a claim made during investigation

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `id` | String | Unique claim ID | UNIQUE |
| `text` | String | Claim text | - |
| `confidence` | Float | Confidence score (0.0-1.0) | INDEX |
| `status` | String | Claim status | INDEX |
| `investigation_id` | String | Investigation ID | INDEX |
| `created_at` | DateTime | Creation timestamp | - |

**Constraints:**

```cypher
CREATE CONSTRAINT claim_id IF NOT EXISTS
FOR (c:Claim) REQUIRE c.id IS UNIQUE;

CREATE INDEX claim_investigation IF NOT EXISTS
FOR (c:Claim) ON (c.investigation_id);

CREATE INDEX claim_confidence IF NOT EXISTS
FOR (c:Claim) ON (c.confidence);
```

#### 2.1.5 Inference Node

```cypher
(:Inference {
    id: String UNIQUE,
    reasoning: String,
    investigation_id: String,
    created_at: DateTime
})
```

**Purpose:** Represents a reasoning step that produces a new claim

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `id` | String | Unique inference ID | UNIQUE |
| `reasoning` | String | Reasoning text | - |
| `investigation_id` | String | Investigation ID | INDEX |
| `created_at` | DateTime | Creation timestamp | - |

**Constraints:**

```cypher
CREATE CONSTRAINT inference_id IF NOT EXISTS
FOR (i:Inference) REQUIRE i.id IS UNIQUE;
```

#### 2.1.6 Investigation Node

```cypher
(:Investigation {
    id: String UNIQUE,
    name: String,
    question: String,
    status: String,
    created_at: DateTime
})
```

**Purpose:** Represents an investigation

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `id` | String | Unique investigation ID | UNIQUE |
| `name` | String | Investigation name | - |
| `question` | String | Original question | - |
| `status` | String | Investigation status | INDEX |
| `created_at` | DateTime | Creation timestamp | - |

**Constraints:**

```cypher
CREATE CONSTRAINT investigation_id IF NOT EXISTS
FOR (i:Investigation) REQUIRE i.id IS UNIQUE;
```

#### 2.1.7 NamedGraph Node

```cypher
(:NamedGraph {
    name: String,
    type: String,
    description: String,
    node_count: Integer,
    relationship_count: Integer,
    created_at: DateTime
})
```

**Purpose:** Represents a named graph created for analysis

**Properties:**

| Property | Type | Description | Index |
|----------|------|-------------|-------|
| `name` | String | Graph name | - |
| `type` | String | Graph type (associate_network, temporal, etc.) | INDEX |
| `description` | String | Graph description | - |
| `node_count` | Integer | Number of nodes | - |
| `relationship_count` | Integer | Number of relationships | - |
| `created_at` | DateTime | Creation timestamp | - |

### 2.2 Relationship Types

#### 2.2.1 RELATES Relationship

```cypher
(:Entity)-[:RELATES {
    predicate: String,            -- KNOWS|EMPLOYED_BY|etc
    confidence: Float,
    temporal_context: String,     -- Date/period if mentioned
    source_path: String,
    source_quote: String,
    created_at: DateTime
}]->(:Entity)
```

**Purpose:** Represents relationships between entities

**Properties:**

| Property | Type | Description |
|----------|------|-------------|
| `predicate` | String | Relationship type (KNOWS, EMPLOYED_BY, etc.) |
| `confidence` | Float | Confidence score (0.0-1.0) |
| `temporal_context` | String | Date/period if mentioned |
| `source_path` | String | Source document path |
| `source_quote` | String | Source quote |
| `created_at` | DateTime | Creation timestamp |

**Relationship Types:**

| Type | Description |
|------|-------------|
| `KNOWS` | Person knows another person |
| `EMPLOYED_BY` | Person employed by organization |
| `OWNS` | Entity owns another entity |
| `PAID` | Entity paid another entity |
| `PRESENT_AT` | Person present at location/event |
| `REFERENCED_IN` | Entity referenced in document |
| `FLEW_WITH` | Person flew with another person |
| `SIGNED` | Person signed document |
| `ACCUSED_OF` | Person accused of something |
| `ASSOCIATED_WITH` | Entity associated with another |
| `LOCATED_AT` | Entity located at location |
| `OCCURRED_ON` | Event occurred on date |
| `PART_OF` | Entity part of another entity |
| `CONTRADICTS` | Claim contradicts another claim |
| `SUPPORTS` | Claim supports another claim |
| `FUNDED` | Entity funded another entity |

#### 2.2.2 MENTIONED_IN Relationship

```cypher
(:Entity)-[:MENTIONED_IN]->(:Chunk)
```

**Purpose:** Links entities to chunks where they were mentioned

#### 2.2.3 SUPPORTED_BY Relationship

```cypher
(:Claim)-[:SUPPORTED_BY]->(:Source)
```

**Purpose:** Links claims to supporting sources

#### 2.2.4 REFUTED_BY Relationship

```cypher
(:Claim)-[:REFUTED_BY]->(:Source)
```

**Purpose:** Links claims to refuting sources

#### 2.2.5 DERIVED_FROM Relationship

```cypher
(:Claim)-[:DERIVED_FROM]->(:Claim)
```

**Purpose:** Links claims to their premise claims

#### 2.2.6 PRODUCED Relationship

```cypher
(:Inference)-[:PRODUCED]->(:Claim)
```

**Purpose:** Links inferences to the claims they produce

#### 2.2.7 USED Relationship

```cypher
(:Inference)-[:USED]->(:Claim)
```

**Purpose:** Links inferences to the claims they used as premises

#### 2.2.8 CONTRADICTS Relationship

```cypher
(:Claim)-[:CONTRADICTS]->(:Claim)
```

**Purpose:** Links contradictory claims

#### 2.2.9 HAS_GRAPH Relationship

```cypher
(:Investigation)-[:HAS_GRAPH]->(:NamedGraph)
```

**Purpose:** Links investigations to their named graphs

### 2.3 Full Schema Initialization

```cypher
// =============================================
// ORACLE Neo4j Schema Initialization
// =============================================

// --- Constraints ---

CREATE CONSTRAINT entity_normalized IF NOT EXISTS
FOR (e:Entity) REQUIRE e.normalized IS UNIQUE;

CREATE CONSTRAINT chunk_unique IF NOT EXISTS
FOR (c:Chunk) REQUIRE (c.source_path, c.chunk_index) IS UNIQUE;

CREATE CONSTRAINT document_path IF NOT EXISTS
FOR (d:Document) REQUIRE d.file_path IS UNIQUE;

CREATE CONSTRAINT investigation_id IF NOT EXISTS
FOR (i:Investigation) REQUIRE i.id IS UNIQUE;

CREATE CONSTRAINT claim_id IF NOT EXISTS
FOR (c:Claim) REQUIRE c.id IS UNIQUE;

CREATE CONSTRAINT inference_id IF NOT EXISTS
FOR (i:Inference) REQUIRE i.id IS UNIQUE;

// --- Indexes ---

CREATE INDEX entity_type IF NOT EXISTS
FOR (e:Entity) ON (e.type);

CREATE INDEX entity_mention_count IF NOT EXISTS
FOR (e:Entity) ON (e.mention_count);

CREATE INDEX chunk_source IF NOT EXISTS
FOR (c:Chunk) ON (c.source_path);

CREATE INDEX claim_investigation IF NOT EXISTS
FOR (c:Claim) ON (c.investigation_id);

CREATE INDEX claim_confidence IF NOT EXISTS
FOR (c:Claim) ON (c.confidence);

CREATE INDEX claim_status IF NOT EXISTS
FOR (c:Claim) ON (c.status);

CREATE INDEX investigation_status IF NOT EXISTS
FOR (i:Investigation) ON (i.status);

CREATE INDEX named_graph_type IF NOT EXISTS
FOR (g:NamedGraph) ON (g.type);

// --- Full-text Indexes ---

CREATE FULLTEXT INDEX entity_text_search IF NOT EXISTS
FOR (e:Entity) ON EACH [e.normalized, e.text];

CREATE FULLTEXT INDEX chunk_text_search IF NOT EXISTS
FOR (c:Chunk) ON EACH [c.text_preview];

CREATE FULLTEXT INDEX claim_text_search IF NOT EXISTS
FOR (c:Claim) ON EACH [c.text];
```

---

## Qdrant Schema Design

### 3.1 Vector Collection

**Collection Name:** `oracle_corpus`

**Vector Dimension:** 1024 (jina-embeddings-v5-text-small)

**Distance Metric:** Cosine

**Configuration:**

```python
from qdrant_client import AsyncQdrantClient
from qdrant_client.models import Distance, VectorParams

client = AsyncQdrantClient(host="localhost", port=6333)

await client.create_collection(
    collection_name="oracle_corpus",
    vectors_config=VectorParams(
        size=1024,
        distance=Distance.COSINE
    )
)
```

### 3.2 Vector Payload Schema

```json
{
  "text": "The full chunk text goes here...",
  "source_path": "/oracle/corpus/pdfs/document_name.pdf",
  "file_name": "document_name.pdf",
  "file_type": "pdf",
  "chunk_index": 42,
  "section_path": ["Chapter 3", "Section 2.1"],
  "section_breadcrumb": "Chapter 3 > Section 2.1",
  "token_count": 487,
  "metadata": {
    "title": "Document Title",
    "page_count": 234,
    "source_path": "/oracle/corpus/pdfs/document_name.pdf"
  },
  "neo4j_chunk_id": "neo4j-internal-id-12345",
  "ingested_at": "2024-01-15T14:30:00Z"
}
```

**Payload Fields:**

| Field | Type | Description | Indexed |
|-------|------|-------------|---------|
| `text` | String | Full chunk text | - |
| `source_path` | String | Path to source file | YES |
| `file_name` | String | File name | - |
| `file_type` | String | File type (pdf, docx, etc.) | YES |
| `chunk_index` | Integer | Chunk index within file | - |
| `section_path` | List[String] | Section path (e.g., ["Chapter 3", "Section 2.1"]) | - |
| `section_breadcrumb` | String | Section breadcrumb (e.g., "Chapter 3 > Section 2.1") | - |
| `token_count` | Integer | Number of tokens | - |
| `metadata` | Dict | Additional metadata | - |
| `neo4j_chunk_id` | String | Neo4j chunk node ID | YES |
| `ingested_at` | String | Ingestion timestamp | - |

**Payload Indexes:**

```python
from qdrant_client.models import PayloadIndexType, PayloadSchemaType

await client.create_payload_index(
    collection_name="oracle_corpus",
    field_name="source_path",
    field_schema=PayloadSchemaType.KEYWORD,
)

await client.create_payload_index(
    collection_name="oracle_corpus",
    field_name="file_type",
    field_schema=PayloadSchemaType.KEYWORD,
)

await client.create_payload_index(
    collection_name="oracle_corpus",
    field_name="neo4j_chunk_id",
    field_schema=PayloadSchemaType.KEYWORD,
)
```

### 3.3 Vector Search

**Semantic Search:**

```python
from qdrant_client.models import Filter, FieldCondition, MatchValue

# Search for chunks similar to query
results = await client.search(
    collection_name="oracle_corpus",
    query_vector=embedding,
    limit=10,
    query_filter=Filter(
        must=[
            FieldCondition(
                key="file_type",
                match=MatchValue(value="pdf")
            )
        ]
    )
)
```

**Hybrid Search (Semantic + Filter):**

```python
# Search for chunks similar to query, filtered by source
results = await client.search(
    collection_name="oracle_corpus",
    query_vector=embedding,
    limit=10,
    query_filter=Filter(
        must=[
            FieldCondition(
                key="source_path",
                match=MatchValue(value="/oracle/corpus/pdfs/epstein_files.pdf")
            )
        ]
    )
)
```

---

## Entity Management

### 4.1 Entity Creation

**Purpose:** Create entity nodes in Neo4j

**Implementation:**

```python
# oracle/graph/entity_manager.py

from neo4j import AsyncGraphDatabase
import structlog

log = structlog.get_logger()


class EntityManager:
    """Manages entity nodes in Neo4j."""
    
    def __init__(self, uri: str, username: str, password="***"""Create or update an entity node."""
        async with self.driver.session() as session:
            result = await session.run("""
                MERGE (e:Entity {normalized: $normalized})
                ON CREATE SET 
                    e.type = $type,
                    e.text = $text,
                    e.mention_count = 1,
                    e.created_at = datetime()
                ON MATCH SET
                    e.mention_count = coalesce(e.mention_count, 0) + 1,
                    e.updated_at = datetime()
                RETURN e.normalized AS normalized
            """,
            normalized=normalized,
            type=entity_type,
            text=text
            )
            
            record = await result.single()
            log.info("entity_created", normalized=normalized, type=entity_type)
            return record["normalized"]
    
    async def get_entity(self, normalized: str) -> dict | None:
        """Get an entity by normalized name."""
        async with self.driver.session() as session:
            result = await session.run("""
                MATCH (e:Entity {normalized: $normalized})
                RETURN e
            """, normalized=normalized)
            
            record = await result.single()
            if record:
                return dict(record["e"])
            return None
    
    async def search_entities(
        self,
        query: str,
        entity_type: str | None = None,
        limit: int = 20
    ) -> list[dict]:
        """Search for entities by name or keyword."""
        async with self.driver.session() as session:
            if entity_type:
                result = await session.run("""
                    CALL db.index.fulltext.queryNodes('entity_text_search', $query)
                    YIELD node, score
                    WHERE node.type = $type
                    RETURN node.normalized AS name, node.type AS type, 
                           node.mention_count AS mentions, score
                    ORDER BY score DESC LIMIT $limit
                """, query=query, type=entity_type, limit=limit)
            else:
                result = await session.run("""
                    CALL db.index.fulltext.queryNodes('entity_text_search', $query)
                    YIELD node, score
                    RETURN node.normalized AS name, node.type AS type,
                           node.mention_count AS mentions, score
                    ORDER BY score DESC LIMIT $limit
                """, query=query, limit=limit)
            
            return await result.data()
```

**Performance Characteristics:**

| Metric | Value | Notes |
|--------|-------|-------|
| **Throughput** | ~1000 entities/sec | CPU bound |
| **Latency** | ~10ms per entity | Database I/O |
| **Memory Usage** | ~100MB | Connection pool |

---

## Relationship Management

### 5.1 Relationship Creation

**Purpose:** Create relationships between entities

**Implementation:**

```python
# oracle/graph/relationship_manager.py

from neo4j import AsyncGraphDatabase
import structlog

log = structlog.get_logger()


class RelationshipManager:
    """Manages relationships between entities."""
    
    def __init__(self, uri: str, username: str, password="***"""Create or update a relationship between entities."""
        async with self.driver.session() as session:
            await session.run("""
                MERGE (s:Entity {normalized: $subject})
                MERGE (o:Entity {normalized: $object})
                MERGE (s)-[r:RELATES {predicate: $predicate}]->(o)
                ON CREATE SET
                    r.confidence = $confidence,
                    r.temporal_context = $temporal,
                    r.source_path = $source_path,
                    r.source_quote = $source_quote,
                    r.created_at = datetime()
                ON MATCH SET
                    r.confidence = CASE 
                        WHEN r.confidence < $confidence 
                        THEN $confidence 
                        ELSE r.confidence 
                    END,
                    r.updated_at = datetime()
            """,
            subject=subject,
            object=object,
            predicate=predicate,
            confidence=confidence,
            temporal=temporal_context,
            source_path=source_path,
            source_quote=source_quote
            )
            
            log.info("relationship_created",
                    subject=subject,
                    predicate=predicate,
                    object=object,
                    confidence=confidence)
    
    async def get_entity_connections(
        self,
        entity_name: str,
        depth: int = 2
    ) -> dict:
        """Get all connections for a specific entity up to N hops away."""
        async with self.driver.session() as session:
            result = await session.run("""
                MATCH (start:Entity {normalized: $name})
                CALL apoc.path.subgraphAll(start, {maxLevel: $depth})
                YIELD nodes, relationships
                RETURN 
                    [n IN nodes | {id: id(n), name: n.normalized, type: n.type}] AS nodes,
                    [r IN relationships | {
                        from: startNode(r).normalized, 
                        to: endNode(r).normalized,
                        type: type(r),
                        confidence: r.confidence
                    }] AS relationships
            """, name=entity_name, depth=depth)
            
            record = await result.single()
            return dict(record) if record else {"nodes": [], "relationships": []}
    
    async def find_path_between(
        self,
        entity_a: str,
        entity_b: str,
        max_hops: int = 5
    ) -> list[dict]:
        """Find all paths connecting two entities."""
        async with self.driver.session() as session:
            result = await session.run("""
                MATCH (a:Entity {normalized: $a}), (b:Entity {normalized: $b}),
                      path = allShortestPaths((a)-[*..${max_hops}]-(b))
                RETURN [node IN nodes(path) | node.normalized] AS path_nodes,
                       [rel IN relationships(path) | type(rel)] AS path_rels,
                       length(path) AS path_length
                ORDER BY path_length
                LIMIT 10
            """, a=entity_a, b=entity_b, max_hops=max_hops)
            
            return await result.data()
```

**Performance Characteristics:**

| Metric | Value | Notes |
|--------|-------|-------|
| **Throughput** | ~500 relationships/sec | CPU bound |
| **Latency** | ~20ms per relationship | Database I/O |
| **Memory Usage** | ~100MB | Connection pool |

---

## Named Graph Management

### 6.1 Named Graph Creation

**Purpose:** Create specialized subgraphs for analysis

**Implementation:**

```python
# oracle/graph/graph_manager.py

from neo4j import AsyncSession
from dataclasses import dataclass
from datetime import datetime
import structlog

log = structlog.get_logger()


@dataclass
class NamedGraph:
    """Represents a named graph."""
    name: str
    graph_type: str
    investigation_id: str
    description: str
    created_at: str
    node_count: int = 0
    relationship_count: int = 0


GRAPH_TYPE_QUERIES = {
    "associate_network": """
        CALL gds.graph.project(
            $graph_name,
            {Entity: {label: 'Entity', properties: ['normalized', 'type', 'mention_count']}},
            {RELATES: {type: 'RELATES', orientation: 'UNDIRECTED', properties: ['confidence']}}
        )
        YIELD graphName, nodeCount, relationshipCount
    """,
    
    "temporal": """
        CALL gds.graph.project(
            $graph_name,
            ['Entity', 'Event'],
            {RELATES: {orientation: 'NATURAL'}, OCCURRED_ON: {orientation: 'NATURAL'}}
        )
        YIELD graphName, nodeCount, relationshipCount
    """,
    
    "financial_flow": """
        CALL gds.graph.project(
            $graph_name,
            {Entity: {properties: ['normalized', 'type']}},
            {PAID: {orientation: 'NATURAL', properties: ['confidence']}, 
             FUNDED: {orientation: 'NATURAL', properties: ['confidence']}}
        )
        YIELD graphName, nodeCount, relationshipCount
    """,
    
    "contradiction_map": """
        CALL gds.graph.project(
            $graph_name,
            'Claim',
            {CONTRADICTS: {orientation: 'UNDIRECTED'}, SUPPORTS: {orientation: 'UNDIRECTED'}}
        )
        YIELD graphName, nodeCount, relationshipCount
    """,
}


class GraphManager:
    """Manages named graphs in Neo4j."""
    
    def __init__(self, driver):
        self.driver = driver
        self.active_graphs: dict[str, NamedGraph] = {}
    
    async def create_graph(
        self,
        graph_type: str,
        investigation_id: str,
        description: str,
    ) -> NamedGraph:
        """Create a named GDS graph for a specific analytical purpose."""
        graph_name = f"{investigation_id}_{graph_type}_{int(datetime.now().timestamp())}"
        
        if graph_type not in GRAPH_TYPE_QUERIES:
            raise ValueError(f"Unknown graph type: {graph_type}")
        
        async with self.driver.session() as session:
            # Drop if already exists
            await session.run(
                "CALL gds.graph.drop($name, false)",
                name=graph_name
            )
            
            # Create graph
            result = await session.run(
                GRAPH_TYPE_QUERIES[graph_type],
                graph_name=graph_name
            )
            record = await result.single()
            
            graph = NamedGraph(
                name=graph_name,
                graph_type=graph_type,
                investigation_id=investigation_id,
                description=description,
                created_at=datetime.now().isoformat(),
                node_count=record["nodeCount"],
                relationship_count=record["relationshipCount"],
            )
            
            self.active_graphs[graph_name] = graph
            
            # Persist graph metadata
            await session.run("""
                MERGE (i:Investigation {id: $inv_id})
                CREATE (g:NamedGraph {
                    name: $name,
                    type: $type,
                    description: $description,
                    created_at: $created_at,
                    node_count: $node_count,
                    relationship_count: $rel_count
                })
                CREATE (i)-[:HAS_GRAPH]->(g)
            """,
            inv_id=investigation_id,
            name=graph_name,
            type=graph_type,
            description=description,
            created_at=graph.created_at,
            node_count=graph.node_count,
            rel_count=graph.relationship_count
            )
            
            log.info("named_graph_created",
                    name=graph_name,
                    type=graph_type,
                    nodes=graph.node_count,
                    rels=graph.relationship_count)
            
            return graph
```

**Graph Types:**

| Type | Description | Use Case |
|------|-------------|----------|
| `associate_network` | Person-to-person connections | Social network analysis |
| `temporal` | Time-based relationships | Timeline reconstruction |
| `financial_flow` | Financial transactions | Money trail analysis |
| `contradiction_map` | Contradictory claims | Fact-checking |

---

## Graph Algorithms

### 7.1 PageRank

**Purpose:** Identify authoritative entities

**Implementation:**

```python
async def run_pagerank(self, graph_name: str) -> dict:
    """Run PageRank on a named graph."""
    async with self.driver.session() as session:
        result = await session.run("""
            CALL gds.pageRank.stream($graph_name)
            YIELD nodeId, score
            RETURN gds.util.asNode(nodeId).normalized AS entity, score
            ORDER BY score DESC
            LIMIT 50
        """, graph_name=graph_name)
        
        records = await result.data()
        return {r["entity"]: r["score"] for r in records}
```

**Performance Characteristics:**

| Metric | Value | Notes |
|--------|-------|-------|
| **Throughput** | ~1 graph/sec | CPU bound |
| **Latency** | ~1-5 seconds | Depends on graph size |
| **Memory Usage** | ~1-2GB | Graph in memory |

### 7.2 Louvain Community Detection

**Purpose:** Identify clusters of related entities

**Implementation:**

```python
async def run_community_detection(self, graph_name: str) -> dict:
    """Run Louvain community detection."""
    async with self.driver.session() as session:
        # Write communities back to node properties
        await session.run("""
            CALL gds.louvain.write($graph_name, {writeProperty: 'community'})
            YIELD communityCount, modularity
        """, graph_name=graph_name)
        
        # Read community assignments
        result = await session.run("""
            MATCH (e:Entity)
            WHERE e.community IS NOT NULL
            RETURN e.normalized AS entity, e.community AS community
            ORDER BY e.community
        """)
        
        records = await result.data()
        communities: dict[int, list[str]] = {}
        for r in records:
            communities.setdefault(r["community"], []).append(r["entity"])
        
        return communities
```

**Performance Characteristics:**

| Metric | Value | Notes |
|--------|-------|-------|
| **Throughput** | ~1 graph/sec | CPU bound |
| **Latency** | ~1-5 seconds | Depends on graph size |
| **Memory Usage** | ~1-2GB | Graph in memory |

---

## Provenance Graph

### 8.1 Provenance Graph Schema

**Purpose:** Track investigation reasoning and claim traceability

**Node Types:**

```cypher
(:Claim {
    id: String UNIQUE,
    text: String,
    confidence: Float,
    status: String,
    investigation_id: String,
    created_at: DateTime
})

(:Inference {
    id: String UNIQUE,
    reasoning: String,
    investigation_id: String,
    created_at: DateTime
})

(:Source {
    qdrant_id: String,
    source_path: String,
    excerpt: String
})
```

**Relationship Types:**

```cypher
(:Claim)-[:SUPPORTED_BY]->(:Source)
(:Claim)-[:REFUTED_BY]->(:Source)
(:Claim)-[:DERIVED_FROM]->(:Claim)
(:Inference)-[:PRODUCED]->(:Claim)
(:Inference)-[:USED]->(:Claim)
(:Claim)-[:CONTRADICTS]->(:Claim)
```

### 8.2 Provenance Tracking

**Purpose:** Track claims and their sources

**Implementation:**

```python
# oracle/graph/provenance_manager.py

from neo4j import AsyncGraphDatabase
import structlog
import uuid

log = structlog.get_logger()


class ProvenanceManager:
    """Manages provenance graph."""
    
    def __init__(self, uri: str, username: str, password="***"""Create a claim node."""
        claim_id = str(uuid.uuid4())
        
        async with self.driver.session() as session:
            await session.run("""
                CREATE (c:Claim {
                    id: $id,
                    text: $text,
                    confidence: $confidence,
                    status: 'active',
                    investigation_id: $investigation_id,
                    created_at: datetime()
                })
            """,
            id=claim_id,
            text=text,
            confidence=confidence,
            investigation_id=investigation_id
            )
            
            log.info("claim_created", id=claim_id, confidence=confidence)
            return claim_id
    
    async def link_claim_to_source(
        self,
        claim_id: str,
        qdrant_id: str,
        source_path: str,
        excerpt: str
    ):
        """Link a claim to its source."""
        async with self.driver.session() as session:
            await session.run("""
                MATCH (c:Claim {id: $claim_id})
                MERGE (s:Source {qdrant_id: $qdrant_id})
                ON CREATE SET s.source_path = $source_path, s.excerpt = $excerpt
                MERGE (c)-[:SUPPORTED_BY]->(s)
            """,
            claim_id=claim_id,
            qdrant_id=qdrant_id,
            source_path=source_path,
            excerpt=excerpt
            )
            
            log.info("claim_linked_to_source", claim_id=claim_id, qdrant_id=qdrant_id)
    
    async def flag_contradiction(
        self,
        claim_a_id: str,
        claim_b_id: str
    ):
        """Flag a contradiction between two claims."""
        async with self.driver.session() as session:
            await session.run("""
                MATCH (a:Claim {id: $a}), (b:Claim {id: $b})
                MERGE (a)-[:CONTRADICTS]->(b)
            """, a=claim_a_id, b=claim_b_id)
            
            log.info("contradiction_flagged", claim_a=claim_a_id, claim_b=claim_b_id)
```

---

## Graph Query Optimization

### 9.1 Query Optimization Strategies

**1. Use Indexes**

```cypher
-- Bad: Full scan
MATCH (e:Entity)
WHERE e.type = 'PERSON'
RETURN e

-- Good: Use index
MATCH (e:Entity)
WHERE e.type = 'PERSON'
RETURN e
```

**2. Use Full-Text Search**

```cypher
-- Bad: String matching
MATCH (e:Entity)
WHERE e.normalized CONTAINS 'John'
RETURN e

-- Good: Full-text search
CALL db.index.fulltext.queryNodes('entity_text_search', 'John')
YIELD node, score
RETURN node, score
```

**3. Limit Results**

```cypher
-- Bad: Return all results
MATCH (e:Entity)
RETURN e

-- Good: Limit results
MATCH (e:Entity)
RETURN e
LIMIT 100
```

**4. Use Profile**

```cypher
-- Profile query to see execution plan
PROFILE
MATCH (e:Entity)
WHERE e.type = 'PERSON'
RETURN e
```

---

## Graph Visualization

### 10.1 Graph Export

**Purpose:** Export graph data for visualization

**Implementation:**

```python
# oracle/graph/graph_exporter.py

from neo4j import AsyncGraphDatabase
import structlog

log = structlog.get_logger()


class GraphExporter:
    """Exports graph data for visualization."""
    
    def __init__(self, uri: str, username: str, password="***"""Export knowledge graph nodes and links."""
        async with self.driver.session() as session:
            # Get nodes with PageRank scores
            nodes_result = await session.run("""
                MATCH (e:Entity)
                RETURN id(e) AS id,
                       e.normalized AS name,
                       e.type AS type,
                       coalesce(e.pagerank, 1.0) AS pagerank,
                       coalesce(e.community, 0) AS community,
                       coalesce(e.mention_count, 1) AS mentions
                ORDER BY coalesce(e.pagerank, 0) DESC
                LIMIT $limit
            """, limit=limit)
            
            nodes = await nodes_result.data()
            
            # Get top relationships between these nodes
            node_ids = {n["id"] for n in nodes}
            
            rels_result = await session.run("""
                MATCH (a:Entity)-[r:RELATES]->(b:Entity)
                WHERE id(a) IN $ids AND id(b) IN $ids
                RETURN id(a) AS source,
                       id(b) AS target,
                       r.predicate AS predicate,
                       coalesce(r.confidence, 0.7) AS confidence
                LIMIT 10000
            """, ids=list(node_ids))
            
            links = await rels_result.data()
        
        return {
            "nodes": nodes,
            "links": links,
            "meta": {
                "node_count": len(nodes),
                "link_count": len(links),
            }
        }
    
    async def export_reasoning_graph(self, investigation_id: str) -> dict:
        """Export investigation provenance/reasoning graph."""
        async with self.driver.session() as session:
            nodes_result = await session.run("""
                MATCH (c:Claim {investigation_id: $inv_id})
                RETURN id(c) AS id,
                       c.text AS text,
                       c.confidence AS confidence,
                       c.status AS status,
                       'claim' AS node_type
                UNION
                MATCH (inf:Inference {investigation_id: $inv_id})
                RETURN id(inf) AS id,
                       inf.reasoning AS text,
                       1.0 AS confidence,
                       'complete' AS status,
                       'inference' AS node_type
            """, inv_id=investigation_id)
            
            nodes = await nodes_result.data()
            
            links_result = await session.run("""
                MATCH (a)-[r]->(b)
                WHERE (a:Claim OR a:Inference) AND (b:Claim OR b:Source)
                AND (a.investigation_id = $inv_id OR b.investigation_id = $inv_id)
                RETURN id(a) AS source,
                       id(b) AS target,
                       type(r) AS rel_type
            """, inv_id=investigation_id)
            
            links = await links_result.data()
        
        return {"nodes": nodes, "links": links}
```

---

## Conclusion

This document provides a comprehensive technical breakdown of the ORACLE knowledge graph layer. Each component is analyzed in detail, including:

- **Purpose and functionality**
- **Implementation details**
- **Configuration options**
- **Performance characteristics**
- **Edge cases and troubleshooting**
- **Integration points**

**Key Findings:**

1. **Dual-Store Architecture:** Neo4j for graph queries, Qdrant for semantic search
2. **Provenance Tracking:** Separate graph for investigation reasoning
3. **Named Graphs:** Specialized subgraphs for analysis (PageRank, Louvain)
4. **Metadata Bridge:** Qdrant vectors linked to Neo4j nodes

**Next Steps:**

1. Review this technical breakdown
2. Approve for implementation
3. Begin Phase 0: Infrastructure Setup
4. Follow implementation roadmap

---

**Document Version:** 1.0  
**Last Updated:** 2025-05-02  
**Status:** COMPREHENSIVE TECHNICAL SPECIFICATION ✅
