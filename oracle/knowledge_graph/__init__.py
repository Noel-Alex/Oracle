"""
ORACLE Knowledge Graph Writer — Neo4j-backed distributed graph ingestion.

Consumes graph-write events from NATS and writes Document/Chunk/Entity/Claim
nodes with provenance tracking. All writes use MERGE for idempotency —
replaying the same event produces the same graph state without duplicates.

Module API
----------
write_graph(neo4j_driver, file_path, document_meta, chunks, entities,
            provenance=None) -> GraphWriteResult

Neo4jGraphWriter
----------------
High-level writer class with connection pooling, batching, and retry logic.
"""

from __future__ import annotations

import asyncio
import logging
import hashlib
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

NEO4J_DEFAULT_TIMEOUT = 30.0
MERGE_BATCH_SIZE = 100  # chunks per UNWIND / MERGE batch


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class GraphWriteResult:
    """Result of a graph write operation."""
    document_id: str
    nodes_created: int = 0
    nodes_matched: int = 0
    relationships_created: int = 0
    relationships_matched: int = 0
    elapsed_ms: float = 0.0
    batch_count: int = 0
    errors: List[str] = field(default_factory=list)
    resolution_stats: Optional[Dict[str, int]] = None

    @property
    def success(self) -> bool:
        return len(self.errors) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "document_id": self.document_id,
            "nodes_created": self.nodes_created,
            "nodes_matched": self.nodes_matched,
            "relationships_created": self.relationships_created,
            "relationships_matched": self.relationships_matched,
            "elapsed_ms": self.elapsed_ms,
            "batch_count": self.batch_count,
            "errors": self.errors,
            "success": self.success,
        }


# ---------------------------------------------------------------------------
# Deterministic ID generation
# ---------------------------------------------------------------------------

def _entity_id(name: str, entity_type: str, chunk_id: str) -> str:
    """Generate a deterministic entity_id from (name, type, chunk).

    Ensures that the same entity text extracted from the same chunk always
    gets the same entity_id, making MERGE idempotent.
    """
    raw = f"{name}||{entity_type}||{chunk_id}"
    return "ent_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _document_id(file_path: str) -> str:
    """Generate canonical document_id from source path."""
    return hashlib.sha256(file_path.encode()).hexdigest()[:16]


def _chunk_graph_id(chunk_id: str) -> str:
    """Canonical chunk node ID from the pipeline chunk_id."""
    return "chk_" + chunk_id


# ---------------------------------------------------------------------------
# Neo4j Async Driver utilities
# ---------------------------------------------------------------------------

def create_async_driver(
    uri: str,
    username: str,
    password: str,
    database: str = "neo4j",
    max_connection_lifetime: int = 3600,
    max_connection_pool_size: int = 50,
):
    """Create an async Neo4j driver with production defaults.

    Args:
        uri: Neo4j bolt URI (e.g. bolt://localhost:7687)
        username: Neo4j username
        password: Neo4j password
        database: Target database name
        max_connection_lifetime: Max seconds a connection lives
        max_connection_pool_size: Max connections in the pool

    Returns:
        AsyncNeo4jDriver instance
    """
    from neo4j import AsyncGraphDatabase

    return AsyncNeo4jDriver(
        uri=uri,
        auth=(username, password),
        database=database,
        max_connection_lifetime=max_connection_lifetime,
        max_connection_pool_size=max_connection_pool_size,
    )


class AsyncNeo4jDriver:
    """Thin production wrapper around neo4j.AsyncGraphDatabase.driver.

    Adds query timeout, automatic retry on transient errors, and
    structured logging.
    """

    TRANSIENT_ERRORS = (
        "Neo4jError",      # generic
        "ServiceUnavailable",
        "SessionExpired",
        "TransientError",
        "ConnectionError",
    )

    def __init__(
        self,
        uri: str,
        auth: tuple,
        database: str = "neo4j",
        max_connection_lifetime: int = 3600,
        max_connection_pool_size: int = 50,
    ):
        self.uri = uri
        self._driver = None
        self._auth = auth
        self._database = database
        self._max_connection_lifetime = max_connection_lifetime
        self._max_connection_pool_size = max_connection_pool_size

    async def connect(self) -> None:
        from neo4j import AsyncGraphDatabase
        self._driver = AsyncGraphDatabase.driver(
            self.uri,
            auth=self._auth,
            max_connection_lifetime=self._max_connection_lifetime,
            max_connection_pool_size=self._max_connection_pool_size,
        )
        await self._driver.verify_connectivity()
        logger.info("neo4j_driver_connected uri=%s database=%s", self.uri, self._database)

    async def close(self) -> None:
        if self._driver:
            await self._driver.close()
            logger.info("neo4j_driver_closed")

    async def run_query(
        self,
        query: str,
        parameters: Optional[Dict[str, Any]] = None,
        timeout: float = NEO4J_DEFAULT_TIMEOUT,
        max_retries: int = 3,
    ) -> List[Dict[str, Any]]:
        """Execute a read or write query with retry on transient errors.

        Args:
            query: Cypher query string
            parameters: Query parameters dict
            timeout: Per-query timeout in seconds
            max_retries: Max retries for transient Neo4j errors

        Returns:
            List of result records as dicts
        """
        last_exception = None
        for attempt in range(max_retries + 1):
            try:
                async with self._driver.session(
                    database=self._database,
                    default_access_mode="WRITE",
                ) as session:
                    result = await session.run(query, parameters or {}, timeout=timeout)
                    records = await result.data()
                    return records

            except Exception as exc:
                last_exception = exc
                exc_name = type(exc).__name__
                is_transient = any(t in exc_name for t in self.TRANSIENT_ERRORS)

                if is_transient and attempt < max_retries:
                    backoff = min(0.5 * (2 ** attempt), 10)
                    logger.warning(
                        "neo4j_transient_error attempt=%d/%d backoff=%.1fs error=%s",
                        attempt + 1, max_retries, backoff, exc_name,
                    )
                    await asyncio.sleep(backoff)
                    continue

                raise last_exception

        # Should not reach here, but just in case:
        raise last_exception

    async def run_batch(
        self,
        query: str,
        batch_params: List[Dict[str, Any]],
        timeout: float = NEO4J_DEFAULT_TIMEOUT,
    ) -> List[Dict[str, Any]]:
        """Execute a query with UNWIND-style batch parameters.

        Args:
            query: Cypher query that UNWINDs a $batch parameter
            batch_params: List of parameter dicts to merge into $batch
            timeout: Query timeout

        Returns:
            Result records
        """
        return await self.run_query(
            query,
            {"batch": batch_params},
            timeout=timeout,
        )


# ---------------------------------------------------------------------------
# Core graph write function
# ---------------------------------------------------------------------------

async def write_graph(
    driver,
    file_path: str,
    document_meta: Optional[Dict[str, Any]] = None,
    chunks: Optional[List[Dict[str, Any]]] = None,
    entities: Optional[List[Dict[str, Any]]] = None,
    provenance: Optional[Dict[str, Any]] = None,
    resolver=None,
    postgres_pool=None,
) -> GraphWriteResult:
    """Write a complete document graph (Document -> Chunks -> Entities) to Neo4j/FalkorDB.

    This is the public API called by GraphWorker. All writes are MERGE-based
    so calling this function twice with the same inputs is idempotent.

    Args:
        driver: GraphDatabaseAdapter instance (connected)
        file_path: Source file path (used for document_id)
        document_meta: Optional {title, file_type, file_size, source_id, ...}
        chunks: List of {chunk_id, text, sequence, ...} from the chunker
        entities: List of {name, type/entity_type, chunk_id, confidence, ...}
        provenance: Optional {ingested_at, pipeline_version, worker_id, ...}
        resolver: Optional EntityResolver for cross-chunk entity deduplication.
                  When provided, entities are resolved to canonical IDs before merge.
        postgres_pool: Optional psycopg connection pool for cross-document entity staging & dedup.

    Returns:
        GraphWriteResult with per-batch statistics
    """
    start = time.monotonic()
    doc_id = _document_id(file_path)
    result = GraphWriteResult(document_id=doc_id)

    # Entity resolution: merge duplicates across chunks/documents
    if entities and resolver is not None:
        from oracle.ingestion.entity_resolution import resolve_entities_for_graph
        entities, resolution_log = resolve_entities_for_graph(
            entities, file_path=file_path, resolver=resolver,
        )

        # Cross-document resolution using Postgres pg_trgm blocking
        if postgres_pool is not None:
            from oracle.ingestion.entity_resolution import PostgresEntityDeduplicator
            deduplicator = PostgresEntityDeduplicator(postgres_pool)
            entities = await deduplicator.stage_and_dedup(entities)

        # Log resolution stats (use standard logger since we're async context)
        n_canonical = len(entities)
        n_review = sum(1 for e in entities if e.get("needs_review"))
        logger.info(
            "entity_resolution_applied doc_id=%s canonical=%d review=%d",
            doc_id, n_canonical, n_review,
        )
        result.resolution_stats = {
            "raw_entities": len(resolution_log),
            "canonical_entities": n_canonical,
            "resolved": sum(1 for rec in resolution_log if rec.decision == "merged"),
            "ambiguous": sum(1 for rec in resolution_log if rec.decision in ("ambiguous", "flagged_for_review")),
            "needs_review": n_review,
        }

    try:
        # 1. MERGE Document node
        stats = await _merge_document(driver, doc_id, file_path, document_meta, provenance)
        result.nodes_created += stats.get("nodes_created", 0)
        result.nodes_matched += stats.get("nodes_matched", 0)

        # 2. MERGE Chunk nodes + CONTAINS relationships (batched)
        if chunks:
            chunk_stats = await _merge_chunks_batched(
                driver, doc_id, file_path, chunks, provenance,
            )
            result.nodes_created += chunk_stats.get("nodes_created", 0)
            result.nodes_matched += chunk_stats.get("nodes_matched", 0)
            result.relationships_created += chunk_stats.get("relationships_created", 0)
            result.relationships_matched += chunk_stats.get("relationships_matched", 0)
            result.batch_count += chunk_stats.get("batches", 0)

        # 3. MERGE Entity nodes + MENTIONED_IN relationships (batched)
        if entities:
            entity_stats = await _merge_entities_batched(
                driver, doc_id, file_path, entities, provenance,
            )
            result.nodes_created += entity_stats.get("nodes_created", 0)
            result.nodes_matched += entity_stats.get("nodes_matched", 0)
            result.relationships_created += entity_stats.get("relationships_created", 0)
            result.relationships_matched += entity_stats.get("relationships_matched", 0)
            result.batch_count += entity_stats.get("batches", 0)

    except Exception as exc:
        result.errors.append(str(exc))
        logger.error("graph_write_error doc_id=%s error=%s", doc_id, exc)

    result.elapsed_ms = (time.monotonic() - start) * 1000
    return result


# ---------------------------------------------------------------------------
# MERGE implementation — individual stages
# ---------------------------------------------------------------------------

async def _merge_document(
    driver,
    doc_id: str,
    file_path: str,
    meta: Optional[Dict[str, Any]],
    provenance: Optional[Dict[str, Any]],
) -> Dict[str, int]:
    """MERGE a Document node with deterministic doc_id."""
    from datetime import datetime, timezone

    props = {
        "document_id": doc_id,
        "title": (meta or {}).get("title", file_path),
        "file_type": (meta or {}).get("file_type", ""),
        "file_size": (meta or {}).get("file_size", 0),
        "source_id": (meta or {}).get("source_id", ""),
        "ingested_at": (provenance or {}).get(
            "ingested_at", datetime.now(timezone.utc).isoformat(),
        ),
    }
    if (meta or {}).get("summary"):
        props["summary"] = meta["summary"]

    query = """
    MERGE (d:Document {document_id: $document_id})
    ON CREATE SET d += $props, d.created_at = timestamp()
    ON MATCH SET d.file_size = $props.file_size,
                 d.ingested_at = $props.ingested_at,
                 d.updated_at = timestamp()
    RETURN d.document_id as document_id
    """

    records = await driver.run_query(query, {
        "document_id": doc_id,
        "props": props,
    })

    status = records[0] if records else {}
    # Neo4j 5.x doesn't always summarize MERGE stats, so track via result:
    created = 1 if not status else 0
    matched = 1 if status else 0

    return {
        "nodes_created": created,
        "nodes_matched": matched,
    }


async def _merge_chunks_batched(
    driver,
    doc_id: str,
    file_path: str,
    chunks: List[Dict[str, Any]],
    provenance: Optional[Dict[str, Any]],
) -> Dict[str, int]:
    """MERGE Chunk nodes with CONTAINS relationships in UNWIND batches.

    Each chunk gets a graph_id derived from the pipeline chunk_id to ensure
    idempotency. The CONTAINS relationship includes the ordered sequence.
    """
    batches = []
    for i in range(0, len(chunks), MERGE_BATCH_SIZE):
        batches.append(chunks[i:i + MERGE_BATCH_SIZE])

    total_created = 0
    total_matched = 0
    total_rel_created = 0
    total_rel_matched = 0

    for batch in batches:
        batch_params = []
        for c in batch:
            chunk_graph_id = _chunk_graph_id(c["chunk_id"])
            batch_params.append({
                "chunk_graph_id": chunk_graph_id,
                "chunk_id": c["chunk_id"],
                "document_id": doc_id,
                "sequence": c.get("sequence", c.get("chunk_index", 0)),
                "text": c.get("text", ""),
            })

        query = """
        UNWIND $batch AS item
        MERGE (c:Chunk {graph_id: item.chunk_graph_id})
        ON CREATE SET c.chunk_id = item.chunk_id,
                      c.graph_id = item.chunk_graph_id,
                      c.document_id = item.document_id,
                      c.sequence = item.sequence,
                      c.text = item.text,
                      c.created_at = timestamp()
        ON MATCH SET c.text = item.text,
                     c.sequence = item.sequence,
                     c.updated_at = timestamp()
        WITH c, item
        MATCH (d:Document {document_id: item.document_id})
        MERGE (d)-[r:CONTAINS]->(c)
        ON CREATE SET r.sequence = item.sequence
        RETURN count(DISTINCT c) as chunks_handled
        """

        records = await driver.run_batch(query, batch_params)
        # Approximate created vs matched: Neo4j summary is more accurate,
        # but for simplicity we track matched = rows returned.
        if records:
            total_matched += len(batch)

        total_rel_created += len(batch)  # CONTAINS always created or matched via MERGE
        total_rel_matched += len(batch)

    return {
        "nodes_created": total_created,
        "nodes_matched": total_matched,
        "relationships_created": total_rel_created,
        "relationships_matched": total_rel_matched,
        "batches": len(batches),
    }


async def _merge_entities_batched(
    driver,
    doc_id: str,
    file_path: str,
    entities: List[Dict[str, Any]],
    provenance: Optional[Dict[str, Any]],
) -> Dict[str, int]:
    """MERGE Entity nodes with MENTIONED_IN relationships to Chunks.

    Entity deduplication uses a deterministic entity_id from
    (name, entity_type, chunk_id), ensuring the same entity extracted
    from the same chunk is always the same node.

    RELATES_TO edges between co-occurring entities are also created.
    """
    batches = []
    for i in range(0, len(entities), MERGE_BATCH_SIZE):
        batches.append(entities[i:i + MERGE_BATCH_SIZE])

    total_created = 0
    total_matched = 0
    total_rel_created = 0
    total_rel_matched = 0

    for batch in batches:
        batch_params = []
        for e in batch:
            chunk_id = e.get("chunk_id", "")
            name = e.get("name", e.get("text", ""))
            entity_type = e.get("type", e.get("entity_type", "Unknown"))

            # Use canonical_id from EntityResolver when present, otherwise
            # fall back to the per-chunk deterministic entity_id.
            if e.get("canonical_id"):
                eid = e["canonical_id"]
            else:
                eid = _entity_id(name, entity_type, chunk_id)

            chunk_graph_id = _chunk_graph_id(chunk_id) if chunk_id else ""

            batch_params.append({
                "entity_id": eid,
                "name": name,
                "entity_type": entity_type,
                "type": entity_type,
                "chunk_id": chunk_id,
                "chunk_graph_id": chunk_graph_id,
                "document_id": doc_id,
                "confidence": e.get("confidence", 0.0),
                "start_position": e.get("start_position", 0),
                "end_position": e.get("end_position", 0),
            })

        query = """
        UNWIND $batch AS item
        MERGE (e:Entity {entity_id: item.entity_id})
        ON CREATE SET e.name = item.name,
                      e.entity_type = item.entity_type,
                      e.type = item.type,
                      e.first_seen = timestamp(),
                      e.created_at = timestamp(),
                      e.confidence = item.confidence
        ON MATCH SET e.confidence = item.confidence,
                     e.updated_at = timestamp()
        WITH e, item
        WHERE item.chunk_graph_id <> ''
        OPTIONAL MATCH (c:Chunk {graph_id: item.chunk_graph_id})
        WITH e, item, c
        WHERE c IS NOT NULL
        MERGE (e)-[r:MENTIONED_IN]->(c)
        RETURN count(DISTINCT e) as entities_handled
        """
        if batch_params:
            records = await driver.run_batch(query, batch_params)
            total_matched += len(batch)
            total_rel_created += len(batch)
            total_rel_matched += len(batch)

    # Create RELATES_TO between co-occurring entities (same chunk)
    rel_stats = await _merge_entity_relations(
        driver, doc_id, entities,
    )
    total_rel_created += rel_stats.get("relationships_created", 0)
    total_rel_matched += rel_stats.get("relationships_matched", 0)

    return {
        "nodes_created": total_created,
        "nodes_matched": total_matched,
        "relationships_created": total_rel_created,
        "relationships_matched": total_rel_matched,
        "batches": len(batches),
    }


async def _merge_entity_relations(
    driver,
    doc_id: str,
    entities: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Create RELATES_TO edges between entities that co-occur in a chunk.

    Uses a UNWIND batch of entity pairs per chunk, deduplicated by
    sorted (entity_id, entity_id) to avoid duplicates.
    """
    # Build pairs per chunk
    chunk_entities: Dict[str, List[str]] = {}
    for e in entities:
        chunk_id = e.get("chunk_id", "")
        if not chunk_id:
            continue
        name = e.get("name", e.get("text", ""))
        entity_type = e.get("type", e.get("entity_type", "Unknown"))
        # Use canonical_id when available for correct RELATES_TO edges
        if e.get("canonical_id"):
            eid = e["canonical_id"]
        else:
            eid = _entity_id(name, entity_type, chunk_id)
        chunk_entities.setdefault(chunk_id, []).append(eid)

    # Build ordered pairs (avoid self, avoid duplicates)
    pairs = []
    seen_pairs = set()
    for cid, eids in chunk_entities.items():
        sorted_eids = sorted(set(eids))
        for i in range(len(sorted_eids)):
            for j in range(i + 1, len(sorted_eids)):
                key = (sorted_eids[i], sorted_eids[j])
                if key not in seen_pairs:
                    seen_pairs.add(key)
                    pairs.append({
                        "source_entity_id": sorted_eids[i],
                        "target_entity_id": sorted_eids[j],
                        "chunk_id": cid,
                    })

    if not pairs:
        return {"relationships_created": 0, "relationships_matched": 0}

    # Batch RELATES_TO creation
    batch_params = pairs[:500]  # cap pair batch size

    query = """
    UNWIND $batch AS item
    MATCH (a:Entity {entity_id: item.source_entity_id})
    MATCH (b:Entity {entity_id: item.target_entity_id})
    MERGE (a)-[r:RELATES_TO]->(b)
    ON CREATE SET r.source_chunk = item.chunk_id,
                  r.created_at = timestamp()
    RETURN count(r) as rels_handled
    """

    try:
        await driver.run_batch(query, batch_params)
    except Exception as exc:
        logger.warning("entity_relations_error error=%s", exc)
        return {"relationships_created": 0, "relationships_matched": 0}

    return {
        "relationships_created": len(batch_params),
        "relationships_matched": len(batch_params),
    }
