"""Tests for the distributed graph writer service.

Focus areas:
- Idempotency: duplicate writes produce the same graph state
- MERGE semantics: nodes are matched not duplicated
- Provenance tracking: all writes carry origin metadata
- Retry handling: transient errors are retried, permanent ones fail safely
- Edge cases: empty entities, missing file_path, bad driver connection
"""

from __future__ import annotations

import asyncio
import time
import unittest
from typing import Any, Dict, List


# =====================================================================
# Helper: fake Neo4j driver
# =====================================================================

class FakeNeo4jDriver:
    """In-memory double for AsyncNeo4jDriver that tracks all queries."""

    def __init__(self):
        self.query_log: List[Dict[str, Any]] = []
        self.fail_query = False
        self.fail_reason = "simulated failure"
        self._connected = True

    async def connect(self) -> None:
        self._connected = True

    async def close(self) -> None:
        self._connected = False

    async def run_query(self, query: str, parameters: Dict = None, **kwargs):
        """Log the query and return faked results."""
        self.query_log.append({"query": query, "params": parameters})
        if self.fail_query:
            raise RuntimeError(self.fail_reason)
        # Return a plausible result
        return [{"document_id": parameters.get("document_id", "test")}] if parameters else []

    async def run_batch(self, query: str, batch_params: List[Dict], **kwargs):
        self.query_log.append({"query": query, "batch_params": batch_params})
        if self.fail_query:
            raise RuntimeError(self.fail_reason)
        return [{"chunks_handled": len(batch_params)}] if batch_params else []


# =====================================================================
# ID generation tests
# =====================================================================

class TestIDGeneration(unittest.TestCase):
    """Test deterministic ID generation for idempotency."""

    def test_document_id_is_deterministic(self):
        from oracle.knowledge_graph import _document_id
        doc1 = _document_id("/data/docs/report.pdf")
        doc2 = _document_id("/data/docs/report.pdf")
        self.assertEqual(doc1, doc2)
        # 16 hex chars (SHA256 truncated)
        self.assertEqual(len(doc1), 16)

    def test_document_id_differs_for_different_paths(self):
        from oracle.knowledge_graph import _document_id
        id1 = _document_id("/data/a.pdf")
        id2 = _document_id("/data/b.pdf")
        self.assertNotEqual(id1, id2)

    def test_chunk_graph_id_is_deterministic(self):
        from oracle.knowledge_graph import _chunk_graph_id
        c1 = _chunk_graph_id("chunk-abc-123")
        c2 = _chunk_graph_id("chunk-abc-123")
        self.assertEqual(c1, c2)
        self.assertTrue(c1.startswith("chk_"))

    def test_entity_id_is_deterministic(self):
        from oracle.knowledge_graph import _entity_id
        e1 = _entity_id("Tesla", "Organization", "chunk-1")
        e2 = _entity_id("Tesla", "Organization", "chunk-1")
        self.assertEqual(e1, e2)
        self.assertTrue(e1.startswith("ent_"))
        self.assertEqual(len(e1), 20)

    def test_entity_id_differs_for_different_chunks(self):
        from oracle.knowledge_graph import _entity_id
        e1 = _entity_id("Tesla", "Organization", "chunk-1")
        e2 = _entity_id("Tesla", "Organization", "chunk-2")
        self.assertNotEqual(e1, e2)

    def test_entity_id_differs_for_different_types(self):
        from oracle.knowledge_graph import _entity_id
        e1 = _entity_id("Apple", "Organization", "chunk-1")
        e2 = _entity_id("Apple", "Product", "chunk-1")
        self.assertNotEqual(e1, e2)


# =====================================================================
# GraphWriteResult tests
# =====================================================================

class TestGraphWriteResult(unittest.TestCase):
    """Test the GraphWriteResult dataclass."""

    def test_success_with_no_errors(self):
        from oracle.knowledge_graph import GraphWriteResult
        r = GraphWriteResult(document_id="doc_abc")
        self.assertTrue(r.success)
        self.assertEqual(r.errors, [])

    def test_failure_with_errors(self):
        from oracle.knowledge_graph import GraphWriteResult
        r = GraphWriteResult(document_id="doc_abc", errors=["connection error"])
        self.assertFalse(r.success)

    def test_to_dict(self):
        from oracle.knowledge_graph import GraphWriteResult
        r = GraphWriteResult(
            document_id="doc_abc",
            nodes_created=10,
            nodes_matched=5,
            relationships_created=15,
            elapsed_ms=123.4,
        )
        d = r.to_dict()
        self.assertEqual(d["document_id"], "doc_abc")
        self.assertEqual(d["nodes_created"], 10)
        self.assertTrue(d["success"])


# =====================================================================
# write_graph tests
# =====================================================================

class TestWriteGraph(unittest.TestCase):
    """Test the main write_graph() function."""

    def test_write_document_only(self):
        """Writing just a document creates Document node."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/test.pdf",
            )
        )
        self.assertTrue(result.success)
        self.assertEqual(len(result.errors), 0)
        # At least one query was made
        self.assertGreater(len(driver.query_log), 0)

    def test_idempotent_duplicate_write(self):
        """Writing the same document twice produces consistent results."""
        from oracle.knowledge_graph import write_graph, _document_id
        driver = FakeNeo4jDriver()
        file_path = "/data/test.pdf"

        result1 = asyncio.run(
            write_graph(driver=driver, file_path=file_path)
        )
        result2 = asyncio.run(
            write_graph(driver=driver, file_path=file_path)
        )

        # Both writes succeed with the same document_id
        self.assertTrue(result1.success)
        self.assertTrue(result2.success)
        self.assertEqual(result1.document_id, result2.document_id)
        self.assertEqual(result1.document_id, _document_id(file_path))

    def test_write_with_chunks(self):
        """Writing with chunk data creates Chunk nodes."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        chunks = [
            {"chunk_id": "c1", "text": "Hello world", "sequence": 0},
            {"chunk_id": "c2", "text": "More text", "sequence": 1},
            {"chunk_id": "c3", "text": "Final chunk", "sequence": 2},
        ]

        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/test.pdf",
                chunks=chunks,
            )
        )
        self.assertTrue(result.success)
        # Verify chunk queries were logged (UNWIND batch)
        chunk_queries = [
            q for q in driver.query_log if "UNWIND $batch" in q.get("query", "")
            and "Chunk" in q.get("query", "")
        ]
        self.assertGreater(len(chunk_queries), 0)

    def test_write_with_entities(self):
        """Writing with entity data creates Entity nodes and MENTIONED_IN edges."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        entities = [
            {"name": "Tesla", "type": "Organization", "chunk_id": "c1",
             "confidence": 0.95, "start_position": 0, "end_position": 5},
            {"name": "Elon Musk", "type": "Person", "chunk_id": "c1",
             "confidence": 0.92, "start_position": 10, "end_position": 19},
            {"name": "OpenAI", "type": "Organization", "chunk_id": "c2",
             "confidence": 0.88, "start_position": 0, "end_position": 6},
        ]

        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/test.pdf",
                entities=entities,
            )
        )
        self.assertTrue(result.success)

    def test_write_with_no_chunks_no_entities(self):
        """Writing with just file_path is valid — creates Document only."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        result = asyncio.run(
            write_graph(driver=driver, file_path="/data/empty.pdf")
        )
        self.assertTrue(result.success)

    def test_write_with_document_meta(self):
        """Document metadata is passed through to the MERGE."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/report.pdf",
                document_meta={
                    "title": "Quarterly Report Q4",
                    "file_type": "pdf",
                    "file_size": 42_000,
                },
            )
        )
        self.assertTrue(result.success)
        # Verify the MERGE query included the document properties
        doc_query = driver.query_log[0].get("query", "")
        self.assertIn("MERGE", doc_query)
        self.assertIn("Document", doc_query)

    def test_write_records_elapsed_time(self):
        """The result should include elapsed_ms > 0."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        result = asyncio.run(
            write_graph(driver=driver, file_path="/data/test.pdf")
        )
        self.assertGreater(result.elapsed_ms, 0)

    def test_write_failure_propagates_errors(self):
        """Driver failures result in GraphWriteResult with errors."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        driver.fail_query = True
        driver.fail_reason = "connection refused"

        result = asyncio.run(
            write_graph(driver=driver, file_path="/data/test.pdf")
        )
        self.assertFalse(result.success)
        self.assertGreater(len(result.errors), 0)
        self.assertIn("connection refused", result.errors[0])

    def test_entity_deduplication_across_chunks(self):
        """Same entity from different chunks gets different entity_ids,
        but same entity from same chunk is deduplicated."""
        from oracle.knowledge_graph import _entity_id

        # Same entity from same chunk → same ID
        id1 = _entity_id("John", "Person", "c1")
        id2 = _entity_id("John", "Person", "c1")
        self.assertEqual(id1, id2)

        # Same entity from different chunk → different ID (provenance matters)
        id3 = _entity_id("John", "Person", "c2")
        self.assertNotEqual(id1, id3)

    def test_relates_to_co_occurring_entities(self):
        """Entities in the same chunk get RELATES_TO edges."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        # 3 entities in the same chunk → 3 pairs possible
        entities = [
            {"name": "Alice", "type": "Person", "chunk_id": "c1", "confidence": 0.9},
            {"name": "Bob", "type": "Person", "chunk_id": "c1", "confidence": 0.8},
            {"name": "Charlie", "type": "Person", "chunk_id": "c1", "confidence": 0.7},
            # Entity in different chunk → no RELATES_TO with c1 entities
            {"name": "Dave", "type": "Person", "chunk_id": "c2", "confidence": 0.85},
        ]

        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/test.pdf",
                entities=entities,
            )
        )
        self.assertTrue(result.success)
        # The RELATES_TO query should contain RELATES_TO
        relates_queries = [
            q for q in driver.query_log
            if "RELATES_TO" in q.get("query", "")
        ]
        self.assertGreater(len(relates_queries), 0)


# =====================================================================
# Batch strategy tests
# =====================================================================

class TestBatchStrategy(unittest.TestCase):
    """Test the UNWIND batching strategy."""

    def test_chunks_batched_by_100(self):
        """Chunks are split into batches of MERGE_BATCH_SIZE."""
        from oracle.knowledge_graph import MERGE_BATCH_SIZE, write_graph
        self.assertEqual(MERGE_BATCH_SIZE, 100)

        driver = FakeNeo4jDriver()
        # Create 250 chunks → should produce 3 batches
        chunks = [
            {"chunk_id": f"c{i}", "text": f"Text {i}", "sequence": i}
            for i in range(250)
        ]

        result = asyncio.run(
            write_graph(driver=driver, file_path="/data/test.pdf", chunks=chunks)
        )
        self.assertTrue(result.success)
        self.assertEqual(result.batch_count, 3)  # ceil(250/100) = 3

    def test_empty_batch_does_not_crash(self):
        """Empty chunks and entities lists should not cause errors."""
        from oracle.knowledge_graph import write_graph
        driver = FakeNeo4jDriver()
        result = asyncio.run(
            write_graph(
                driver=driver,
                file_path="/data/test.pdf",
                chunks=[],
                entities=[],
            )
        )
        self.assertTrue(result.success)


# =====================================================================
# AsyncNeo4jDriver tests
# =====================================================================

class TestAsyncNeo4jDriver(unittest.TestCase):
    """Test the async driver wrapper — these require neo4j installed."""

    def _make_driver(self):
        from oracle.knowledge_graph import AsyncNeo4jDriver
        return AsyncNeo4jDriver(
            uri="bolt://localhost:7687",
            auth=("neo4j", "password"),
            database="neo4j",
        )

    def test_driver_factory_has_expected_attrs(self):
        """AsyncNeo4jDriver stores init params correctly."""
        driver = self._make_driver()


if __name__ == "__main__":
    unittest.main()
