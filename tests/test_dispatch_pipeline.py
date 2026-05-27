"""
Unit tests for the NATS dispatch pipeline.

Tests dispatcher components, stage handlers, and pipeline worker logic
without requiring live NATS or PostgreSQL.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import tempfile
import uuid
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# ── Project root ──────────────────────────────────────────────────────────
PROJECT_ROOT = Path(__file__).parent.parent
PROJECT_ROOT_STR = str(PROJECT_ROOT)
if PROJECT_ROOT_STR not in os.sys.path:
    __import__("sys").path.insert(0, PROJECT_ROOT_STR)

from oracle.ingestion.dispatcher import (
    FileDiscoveryDispatcher,
    PipelineContext,
    PipelineRouter,
    PipelineStageHandler,
    ParseResultHandler,
    ChunkResultHandler,
    EmbedResultHandler,
    ExtractResultHandler,
    GraphResultHandler,
    STAGE_PARSE, STAGE_CHUNK, STAGE_EXTRACT, STAGE_EMBED,
    STAGE_QDRANT, STAGE_GRAPH,
    CAPABILITY_GRAPH,
    _file_hash, _new_id,
)
from oracle.ingestion.nats_protocol import (
    TaskCommandMessage,
    TaskResultMessage,
    TaskAction,
)


# ============================================================================
# Fixtures
# ============================================================================

@pytest.fixture
def mock_bus():
    """Mock OracleNATSBus."""
    bus = MagicMock()
    bus.publish_task_command = AsyncMock(return_value=MagicMock())
    bus.publish_task_result = AsyncMock(return_value=MagicMock())
    bus.js = MagicMock()
    bus.js.subscribe = AsyncMock()
    return bus


@pytest.fixture
def mock_ledger():
    """Mock IngestionLedger."""
    ledger = MagicMock()
    ledger.upsert_file = AsyncMock(return_value=MagicMock(id="ledger-entry-1"))
    ledger.should_skip = AsyncMock(return_value=False)
    ledger.set_stage_status = AsyncMock(return_value=MagicMock())
    return ledger


@pytest.fixture
def tmp_corpus(tmp_path):
    """Create a temporary corpus with test files."""
    for i in range(3):
        (tmp_path / f"doc_{i}.txt").write_text(f"Test document {i}\n" * 10)
    return tmp_path


def make_task_command(
    file_path: str = "/tmp/test.txt",
    investigation_id: str = "test-inv",
    capability: str = "ingestion",
    content: str = "some content",
    extra: dict = None,
) -> TaskCommandMessage:
    ctx = PipelineContext(
        file_path=file_path,
        file_hash=_file_hash(file_path) if os.path.isfile(file_path) else "hash-123",
        file_size=100,
        file_type="text",
        investigation_id=investigation_id,
    )
    payload = {
        "file_path": file_path,
        "pipeline_context": ctx.to_dict(),
    }
    if content:
        payload["content"] = content
    if extra:
        payload.update(extra)
    return TaskCommandMessage(
        correlation_id=ctx.correlation_id,
        investigation_id=investigation_id,
        action=TaskAction.CREATE,
        capability=capability,
        payload=payload,
    )


def make_task_result(
    correlation_id: str = "corr-1",
    investigation_id: str = "test-inv",
    status: str = "success",
    result: dict = None,
    error: str = None,
    source_stage: str = STAGE_PARSE,
    file_path: str = "/tmp/test.txt",
) -> TaskResultMessage:
    return TaskResultMessage(
        correlation_id=correlation_id,
        investigation_id=investigation_id,
        task_id="task-1",
        status=status,
        result=result or {},
        error=error,
        worker_id="test-worker",
        metadata={"source_stage": source_stage, "file_path": file_path},
    )


# ============================================================================
# Tests: Utilities
# ============================================================================

class TestUtilities:
    def test_new_id_unique(self):
        ids = {_new_id() for _ in range(100)}
        assert len(ids) == 100

    def test_new_id_length(self):
        assert len(_new_id()) == 16

    def test_file_hash_real_file(self, tmp_path):
        p = tmp_path / "test.txt"
        p.write_text("hello world\n")
        h = _file_hash(p)
        assert h is not None
        assert len(h) == 64  # SHA-256 hex

    def test_file_hash_idempotent(self, tmp_path):
        p = tmp_path / "test.txt"
        p.write_text("same content")
        h1 = _file_hash(p)
        h2 = _file_hash(p)
        assert h1 == h2

    def test_file_hash_different_content(self, tmp_path):
        p1 = tmp_path / "a.txt"
        p2 = tmp_path / "b.txt"
        p1.write_text("content A")
        p2.write_text("content B")
        assert _file_hash(p1) != _file_hash(p2)


# ============================================================================
# Tests: PipelineContext
# ============================================================================

class TestPipelineContext:
    def test_to_dict_and_back(self):
        ctx = PipelineContext(
            file_path="/test/doc.txt",
            file_hash="abc123",
            file_size=1024,
            file_type="text",
            investigation_id="inv-001",
        )
        d = ctx.to_dict()
        assert d["file_path"] == "/test/doc.txt"
        assert d["file_hash"] == "abc123"
        assert d["investigation_id"] == "inv-001"

        ctx2 = PipelineContext.from_dict(d)
        assert ctx2.file_path == ctx.file_path
        assert ctx2.file_hash == ctx.file_hash
        assert ctx2.investigation_id == ctx.investigation_id


# ============================================================================
# Tests: FileDiscoveryDispatcher
# ============================================================================

class TestFileDiscoveryDispatcher:
    @pytest.mark.asyncio
    async def test_dispatch_publishes_tasks(self, mock_bus, mock_ledger, tmp_corpus):
        dispatcher = FileDiscoveryDispatcher(
            corpus_path=tmp_corpus,
            ledger=mock_ledger,
            bus=mock_bus,
            investigation_id="test-dispatch",
        )
        stats = await dispatcher.dispatch()

        assert stats["discovered"] == 3
        assert stats["published"] == 3
        assert stats["skipped"] == 0
        assert stats["errors"] == 0

        assert mock_ledger.upsert_file.call_count == 3
        assert mock_bus.publish_task_command.call_count == 3

    @pytest.mark.asyncio
    async def test_dispatch_skips_already_processed(self, mock_bus, mock_ledger, tmp_corpus):
        mock_ledger.should_skip = AsyncMock(return_value=True)

        dispatcher = FileDiscoveryDispatcher(
            corpus_path=tmp_corpus,
            ledger=mock_ledger,
            bus=mock_bus,
            investigation_id="test-dispatch",
        )
        stats = await dispatcher.dispatch()

        assert stats["discovered"] == 3
        assert stats["published"] == 0
        assert stats["skipped"] == 3

    @pytest.mark.asyncio
    async def test_dispatch_cancel(self, mock_bus, mock_ledger, tmp_corpus):
        dispatcher = FileDiscoveryDispatcher(
            corpus_path=tmp_corpus,
            ledger=mock_ledger,
            bus=mock_bus,
            investigation_id="test-dispatch",
        )
        dispatcher.cancel()
        stats = await dispatcher.dispatch()

        # Should stop early
        assert stats["published"] < 3


# ============================================================================
# Tests: ParseResultHandler
# ============================================================================

class TestParseResultHandler:
    @pytest.mark.asyncio
    async def test_success_publishes_chunk_task(self, mock_bus, mock_ledger):
        handler = ParseResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_PARSE,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "content": "This is parsed content.\n" * 10,
                "pages": 5,
                "pipeline_context": {
                    "file_path": "/tmp/test.txt",
                    "file_hash": "hash-123",
                    "file_size": 200,
                    "file_type": "text",
                    "investigation_id": "test-inv",
                    "ledger_id": "entry-1",
                    "correlation_id": "corr-1",
                },
            },
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 1
        assert tasks[0].capability == "ingestion.chunk"
        assert tasks[0].correlation_id == "corr-1"

    @pytest.mark.asyncio
    async def test_failure_no_next_tasks(self, mock_bus, mock_ledger):
        handler = ParseResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_PARSE,
            status="failure",
            error="Parse error",
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0

    @pytest.mark.asyncio
    async def test_empty_content_no_tasks(self, mock_bus, mock_ledger):
        handler = ParseResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_PARSE,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "content": "",
                "pages": 0,
                "pipeline_context": {},
            },
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0


# ============================================================================
# Tests: ChunkResultHandler
# ============================================================================

class TestChunkResultHandler:
    @pytest.mark.asyncio
    async def test_success_publishes_embed_only(self, mock_bus, mock_ledger):
        handler = ChunkResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_CHUNK,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "chunks": [
                    {"chunk_id": "chunk-1", "text": "First chunk text", "metadata": {}},
                    {"chunk_id": "chunk-2", "text": "Second chunk text", "metadata": {}},
                    {"chunk_id": "chunk-3", "text": "Third chunk text", "metadata": {}},
                ],
                "pipeline_context": {
                    "file_path": "/tmp/test.txt",
                    "file_hash": "hash-123",
                    "file_size": 200,
                    "file_type": "text",
                    "investigation_id": "test-inv",
                    "ledger_id": "entry-1",
                    "correlation_id": "corr-1",
                },
            },
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 1

        # The task should be embedding
        assert tasks[0].capability == "embedding"
        assert len(tasks[0].payload["texts"]) == 3

    @pytest.mark.asyncio
    async def test_empty_chunks_no_tasks(self, mock_bus, mock_ledger):
        handler = ChunkResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_CHUNK,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "chunks": [],
                "pipeline_context": {},
            },
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0

    @pytest.mark.asyncio
    async def test_failure_no_tasks(self, mock_bus, mock_ledger):
        handler = ChunkResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_CHUNK,
            status="failure",
            error="Chunking failed",
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0


# ============================================================================
# Tests: EmbedResultHandler
# ============================================================================

class TestEmbedResultHandler:
    @pytest.mark.asyncio
    async def test_success_publishes_extract_task(self, mock_bus, mock_ledger):
        handler = EmbedResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_EMBED,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "embedded": 10,
                "stored": 10,
                "failed": 0,
                "chunk_ids": ["chunk-1", "chunk-2"],
                "texts": ["text 1", "text 2"],
                "pipeline_context": {
                    "file_path": "/tmp/test.txt",
                    "file_hash": "hash-123",
                    "file_size": 200,
                    "file_type": "text",
                    "investigation_id": "test-inv",
                    "ledger_id": "entry-1",
                    "correlation_id": "corr-1",
                },
            },
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 1
        assert tasks[0].capability == "extraction"

    @pytest.mark.asyncio
    async def test_failure_no_tasks(self, mock_bus, mock_ledger):
        handler = EmbedResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_EMBED,
            status="failure",
            error="Embedding failed",
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0


# ============================================================================
# Tests: ExtractResultHandler
# ============================================================================

class TestExtractResultHandler:
    @pytest.mark.asyncio
    async def test_publishes_graph_write_with_entities(self, mock_bus, mock_ledger):
        handler = ExtractResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_EXTRACT,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "extracted": 5,
                "entities": [{"type": "PERSON", "name": "John", "chunk_id": "c1"}],
                "pipeline_context": {},
            },
        )

        tasks = await handler.handle_result(result)
        # Extract now publishes a graph write event with entities
        assert len(tasks) == 1
        task = tasks[0]
        assert task.capability == CAPABILITY_GRAPH
        assert task.payload["file_path"] == "/tmp/test.txt"
        assert len(task.payload["entities"]) == 1
        assert task.payload["entities"][0]["name"] == "John"
        assert mock_ledger.set_stage_status.called

    @pytest.mark.asyncio
    async def test_graph_write_published_even_without_entities(self, mock_bus, mock_ledger):
        handler = ExtractResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_EXTRACT,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "extracted": 0,
                "entities": [],
                "chunk_ids": ["chunk-1", "chunk-2"],
                "pipeline_context": {},
            },
        )

        tasks = await handler.handle_result(result)
        # Always publish graph write even if no entities are extracted
        assert len(tasks) == 1
        assert tasks[0].capability == "graph_writes"

    @pytest.mark.asyncio
    async def test_failure(self, mock_bus, mock_ledger):
        handler = ExtractResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_EXTRACT,
            status="failure",
            error="Extraction failed",
        )

        tasks = await handler.handle_result(result)
        assert len(tasks) == 0


# ============================================================================
# Tests: GraphResultHandler
# ============================================================================

class TestGraphResultHandler:
    @pytest.mark.asyncio
    async def test_final_stage(self, mock_bus, mock_ledger):
        handler = GraphResultHandler(bus=mock_bus, ledger=mock_ledger)

        result = make_task_result(
            source_stage=STAGE_GRAPH,
            status="success",
            result={
                "file_path": "/tmp/test.txt",
                "graph_written": True,
            },
        )

        tasks = await handler.handle_result(result)
        # Graph is the final stage
        assert len(tasks) == 0


# ============================================================================
# Tests: Qdrant Idempotency
# ============================================================================

class TestQdrantIdempotency:
    def test_deterministic_point_ids(self):
        """Same chunk_id must always produce the same UUID point ID."""
        chunk_id = "chunk-test-deterministic-idempotency"

        id1 = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id))
        id2 = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id))
        id3 = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id))

        assert id1 == id2 == id3
        # Different chunk_ids produce different point IDs
        id_other = str(uuid.uuid5(uuid.NAMESPACE_DNS, "different-chunk-id"))
        assert id1 != id_other

    def test_point_id_format(self):
        """Point IDs should be valid UUIDs."""
        chunk_id = "chunk-test-format"
        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk_id))
        # Should not throw
        uuid.UUID(point_id)


# ============================================================================
# Tests: Pipeline Stage Constants
# ============================================================================

class TestStageConstants:
    def test_stages_defined(self):
        assert STAGE_PARSE == "parse"
        assert STAGE_CHUNK == "chunk"
        assert STAGE_EXTRACT == "extract"
        assert STAGE_EMBED == "embed"
        assert STAGE_QDRANT == "qdrant"
        assert STAGE_GRAPH == "graph"

    def test_handler_mapping(self):
        from oracle.ingestion.dispatcher import STAGE_HANDLERS
        handlers = STAGE_HANDLERS
        assert STAGE_PARSE in handlers
        assert STAGE_CHUNK in handlers
        assert STAGE_EXTRACT in handlers
        assert STAGE_EMBED in handlers
        assert STAGE_GRAPH in handlers


# ============================================================================
# Tests: Graph Idempotency — full document lifecycle
# ============================================================================

class TestGraphIdempotency:
    """Test that the full graph write flow (extract → embed → graph) is idempotent.

    These simulate the scenario where two graph write events arrive for the same
    document — one from the embed worker (carrying chunk IDs) and one from the
    extract worker (carrying entities).  Because both use MERGE, the second write
    should update without duplicating nodes.
    """

    def test_same_document_id_from_both_paths(self):
        """Both the embed-triggered and extract-triggered graph writes use
        the same file_path, so they must resolve to the same document_id."""
        from oracle.knowledge_graph import _document_id

        file_path = "/data/corpus/2024/report.pdf"
        doc_id = _document_id(file_path)

        # Simulate embed path graph write
        embed_payload = {"file_path": file_path, "chunk_ids": ["c1", "c2"]}
        assert _document_id(embed_payload["file_path"]) == doc_id

        # Simulate extract path graph write
        extract_payload = {
            "file_path": file_path,
            "entities": [{"name": "Tesla", "type": "Organization", "chunk_id": "c1"}],
        }
        assert _document_id(extract_payload["file_path"]) == doc_id

    def test_entity_merge_uses_deterministic_ids(self):
        """Entities from extraction must map to the same entity_id across
        duplicate events."""
        from oracle.knowledge_graph import _entity_id

        entity_a = {"name": "Tesla", "type": "Organization", "chunk_id": "c1"}
        entity_b = {"name": "Tesla", "entity_type": "Organization", "chunk_id": "c1"}

        eid_a = _entity_id(entity_a["name"], entity_a["type"], entity_a["chunk_id"])
        eid_b = _entity_id(entity_b["name"], entity_b["entity_type"], entity_b["chunk_id"])

        assert eid_a == eid_b


# ============================================================================
# Tests: Pipeline Router
# ============================================================================

class TestPipelineRouter:
    def test_router_instantiates_all_handlers(self, mock_bus, mock_ledger):
        router = PipelineRouter(
            bus=mock_bus, ledger=mock_ledger,
            investigation_id="test-router",
        )
        assert STAGE_PARSE in router.handlers
        assert STAGE_CHUNK in router.handlers
        assert STAGE_EXTRACT in router.handlers
        assert STAGE_EMBED in router.handlers
        assert STAGE_GRAPH in router.handlers

    def test_router_stats(self, mock_bus, mock_ledger):
        router = PipelineRouter(
            bus=mock_bus, ledger=mock_ledger,
            investigation_id="test-router",
        )
        stats = router.get_stats()
        assert stats["processed"] == 0
        assert stats["errors"] == 0
