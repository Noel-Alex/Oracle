"""Tests for ORACLE tool registry and adapter nodes.

Covers:
1. Schema validation for all 8 tools (valid and invalid inputs).
2. Tool registry operations (list, get, run_tool, register_executor).
3. Structured error handling.
4. Adapter nodes with mock state.
5. Custom executor wiring.

Run::

    pytest tests/test_tools.py -v
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict

import pytest


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def reset_reg():
    """Reset the singleton registry before each test for isolation."""
    from oracle.tools.registry import reset_registry
    reset_registry()
    yield
    reset_registry()


# ---------------------------------------------------------------------------
# 1. Schema validation tests
# ---------------------------------------------------------------------------

class TestSchemaValidation:
    """All 8 tools validate valid inputs and reject invalid ones."""

    def test_graph_search_input_valid(self):
        from oracle.tools.schemas import GraphSearchInput
        inp = GraphSearchInput(query="find connections between Alice and Bob")
        assert inp.query == "find connections between Alice and Bob"
        assert inp.max_depth == 3
        assert inp.max_results == 20

    def test_graph_search_input_limits(self):
        from oracle.tools.schemas import GraphSearchInput
        with pytest.raises(Exception):  # pydantic.ValidationError
            GraphSearchInput(query="test", max_depth=0)
        with pytest.raises(Exception):
            GraphSearchInput(query="test", max_depth=11)

    def test_vector_search_input_valid(self):
        from oracle.tools.schemas import VectorSearchInput
        inp = VectorSearchInput(query="machine learning applications")
        assert inp.collection == "oracle_embeddings"
        assert inp.limit == 10

    def test_vector_search_input_filter(self):
        from oracle.tools.schemas import VectorSearchInput
        inp = VectorSearchInput(
            query="test",
            collection="custom_collection",
            limit=50,
            score_threshold=0.7,
            filter_metadata={"source": "papers"},
        )
        assert inp.collection == "custom_collection"
        assert inp.score_threshold == 0.7

    def test_entity_lookup_input_by_id(self):
        from oracle.tools.schemas import EntityLookupInput
        inp = EntityLookupInput(entity_id="node-123", include_relationships=False)
        assert inp.entity_id == "node-123"
        assert inp.include_relationships is False

    def test_entity_lookup_input_by_name(self):
        from oracle.tools.schemas import EntityLookupInput
        inp = EntityLookupInput(entity_name="Tesla", entity_type="Person")
        assert inp.entity_name == "Tesla"
        assert inp.entity_type == "Person"

    def test_claim_trace_input_valid(self):
        from oracle.tools.schemas import ClaimTraceInput
        inp = ClaimTraceInput(claim_id="claim-001")
        assert inp.claim_id == "claim-001"
        assert inp.max_depth == 10

    def test_source_fetch_input_valid(self):
        from oracle.tools.schemas import SourceFetchInput
        inp = SourceFetchInput(source_id="doc-456", retrieval_type="corpus")
        assert inp.source_id == "doc-456"
        assert inp.retrieval_type == "corpus"

    def test_source_fetch_length_limits(self):
        from oracle.tools.schemas import SourceFetchInput
        inp = SourceFetchInput(source_id="doc-1", retrieval_type="file", length=50000)
        assert inp.length == 50000

    def test_contradiction_check_input_valid(self):
        from oracle.tools.schemas import ContradictionCheckInput
        inp = ContradictionCheckInput(claim_ids=["a", "b"], check_method="llm")
        assert len(inp.claim_ids) == 2
        assert inp.check_method == "llm"

    def test_contradiction_check_min_claims(self):
        from oracle.tools.schemas import ContradictionCheckInput
        with pytest.raises(Exception):
            ContradictionCheckInput(claim_ids=["only_one"])

    def test_model_call_input_valid(self):
        from oracle.tools.schemas import ModelCallInput, LLMMessage, MessageRole
        inp = ModelCallInput(
            messages=[LLMMessage(role=MessageRole.USER, content="Hello")],
            task_class="reasoning",
            temperature=0.7,
        )
        assert inp.messages[0].content == "Hello"
        assert inp.task_class == "reasoning"

    def test_model_call_input_min_messages(self):
        from oracle.tools.schemas import ModelCallInput
        with pytest.raises(Exception):
            ModelCallInput(messages=[])

    def test_report_note_input_valid(self):
        from oracle.tools.schemas import ReportNoteInput, NoteType
        inp = ReportNoteInput(
            note_type=NoteType.FINDING,
            title="Key discovery",
            content="Found a pattern...",
            confidence=0.9,
            tags=["important"],
        )
        assert inp.note_type == NoteType.FINDING
        assert inp.confidence == 0.9

    def test_report_note_confidence_bounds(self):
        from oracle.tools.schemas import ReportNoteInput, NoteType
        with pytest.raises(Exception):
            ReportNoteInput(note_type=NoteType.SUMMARY, title="t", content="c", confidence=1.5)


# ---------------------------------------------------------------------------
# 2. Tool registry tests
# ---------------------------------------------------------------------------

class TestToolRegistry:
    """Registry operations: list, get, run_tool."""

    def test_list_tools(self):
        from oracle.tools.registry import get_registry
        reg = get_registry()
        tools = reg.list_tools()
        assert len(tools) == 8
        names = {t.name for t in tools}
        expected = {
            "graph_search", "vector_search", "entity_lookup",
            "claim_trace", "source_fetch", "contradiction_check",
            "model_call", "report_note",
        }
        assert names == expected

    def test_get_tool(self):
        from oracle.tools.registry import get_tool
        t = get_tool("graph_search")
        assert t.name == "graph_search"
        assert t.executor is not None  # demo executor seeded

    def test_get_tool_unknown(self):
        from oracle.tools.registry import get_tool
        with pytest.raises(ValueError, match="Unknown tool"):
            get_tool("nonexistent_tool")

    def test_register_executor(self):
        from oracle.tools.registry import get_registry

        async def my_exec(params):
            return {"custom": True}

        reg = get_registry()
        reg.register_executor("vector_search", my_exec)
        t = reg.get_tool("vector_search")
        assert t.executor is my_exec

    def test_register_executor_unknown_tool(self):
        from oracle.tools.registry import get_registry

        async def my_exec(params):
            return {}

        reg = get_registry()
        with pytest.raises(ValueError, match="Unknown tool"):
            reg.register_executor("nonexistent", my_exec)


# ---------------------------------------------------------------------------
# 3. run_tool with validated input and error handling
# ---------------------------------------------------------------------------

class TestRunTool:
    """Integration: run_tool validates input and returns structured results."""

    @pytest.mark.asyncio
    async def test_run_graph_search_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("graph_search", {"query": "find entities"})
        assert result.success is True
        assert "paths" in result.data
        assert "query_exec_time_ms" in result.data

    @pytest.mark.asyncio
    async def test_run_vector_search_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("vector_search", {
            "query": "research topics",
            "limit": 5,
        })
        assert result.success is True
        assert "hits" in result.data

    @pytest.mark.asyncio
    async def test_run_entity_lookup_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("entity_lookup", {
            "entity_name": "Einstein",
            "entity_type": "Person",
        })
        assert result.success is True
        assert "lookup_method" in result.data

    @pytest.mark.asyncio
    async def test_run_claim_trace_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("claim_trace", {
            "claim_id": "claim-abc123",
        })
        assert result.success is True
        assert "chains" in result.data

    @pytest.mark.asyncio
    async def test_run_source_fetch_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("source_fetch", {
            "source_id": "doc-789",
            "retrieval_type": "corpus",
        })
        assert result.success is True

    @pytest.mark.asyncio
    async def test_run_contradiction_check_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("contradiction_check", {
            "claim_ids": ["c1", "c2", "c3"],
            "check_method": "both",
        })
        assert result.success is True
        assert result.data["checked_pairs"] == 0

    @pytest.mark.asyncio
    async def test_run_model_call_demo(self):
        from oracle.tools.registry import run_tool
        from oracle.tools.schemas import LLMMessage, MessageRole
        result = await run_tool("model_call", {
            "messages": [{"role": "user", "content": "What is 2+2?"}],
            "max_tokens": 100,
        })
        assert result.success is True
        assert result.data["model_used"] == "demo"

    @pytest.mark.asyncio
    async def test_run_report_note_demo(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("report_note", {
            "note_type": "finding",
            "title": "Test note",
            "content": "Some content",
            "confidence": 0.8,
        })
        assert result.success is True
        assert result.data["note_id"] is not None
        assert result.data["title"] == "Test note"

    @pytest.mark.asyncio
    async def test_run_tool_invalid_input(self):
        from oracle.tools.registry import run_tool
        result = await run_tool("graph_search", {"query_invalid_param": True})
        assert result.success is False
        assert result.error is not None
        assert result.error.code.value == "invalid_input"

    @pytest.mark.asyncio
    async def test_run_tool_unknown(self):
        from oracle.tools.registry import run_tool
        with pytest.raises(ValueError, match="Unknown tool"):
            await run_tool("unknown_tool_xyz", {})

    @pytest.mark.asyncio
    async def test_run_tool_no_executor(self):
        from oracle.tools.registry import get_registry

        reg = get_registry()
        # Remove the demo executor for this tool
        reg._tools["graph_search"].executor = None

        from oracle.tools.registry import run_tool
        result = await run_tool("graph_search", {"query": "test"})
        assert result.success is False
        assert result.error is not None
        assert result.error.code.value == "service_unavailable"

    @pytest.mark.asyncio
    async def test_run_tool_executor_exception(self):
        from oracle.tools.registry import get_registry, run_tool

        async def failing_exec(params):
            raise ConnectionError("Neo4j is down")

        reg = get_registry()
        reg.register_executor("graph_search", failing_exec)

        result = await run_tool("graph_search", {"query": "test"})
        assert result.success is False
        assert result.error.code.value == "internal_error"
        assert "Neo4j is down" in result.error.message

    @pytest.mark.asyncio
    async def test_run_tool_result_ok_helper(self):
        from oracle.tools.schemas import ToolResult
        result = ToolResult.ok(data={"key": "value"}, tool="test", elapsed_ms=10.0)
        assert result.success is True
        assert result.data == {"key": "value"}
        assert result.metadata["tool"] == "test"

    @pytest.mark.asyncio
    async def test_run_tool_result_fail_helper(self):
        from oracle.tools.schemas import ToolResult, ErrorCode
        result = ToolResult.fail(
            code=ErrorCode.TIMEOUT,
            message="Connection timed out",
            metadata={"tool": "test"},
        )
        assert result.success is False
        assert result.error.code == ErrorCode.TIMEOUT


# ---------------------------------------------------------------------------
# 4. Custom executor wiring
# ---------------------------------------------------------------------------

class TestCustomExecutor:
    """Tests with real-feeling mock executors."""

    @pytest.mark.asyncio
    async def test_graph_search_custom_executor(self):
        from oracle.tools.registry import get_registry, run_tool
        from oracle.tools.schemas import GraphSearchInput

        async def custom_graph(params):
            assert isinstance(params, GraphSearchInput)
            return {
                "paths": [{"nodes": [], "edges": [], "score": 0.9}],
                "total_matched": 1,
                "query_exec_time_ms": 5.0,
                "cypher_query": "MATCH (a)-[r]->(b) RETURN a, r, b",
            }

        reg = get_registry()
        reg.register_executor("graph_search", custom_graph)

        result = await run_tool("graph_search", {"query": "find connections"})
        assert result.success
        assert result.data["total_matched"] == 1
        assert "cypher_query" in result.data

    @pytest.mark.asyncio
    async def test_vector_search_custom_executor_with_hits(self):
        from oracle.tools.registry import get_registry, run_tool
        from oracle.tools.schemas import VectorSearchInput

        async def custom_vec(params):
            assert isinstance(params, VectorSearchInput)
            return {
                "hits": [
                    {
                        "id": "vec-001",
                        "score": 0.92,
                        "payload": {"source": "paper-123", "section": "abstract"},
                        "text_snippet": "Machine learning has advanced significantly...",
                    },
                ],
                "query_embedding_dim": 768,
                "search_time_ms": 45.0,
                "collection_size": 1_000_000,
            }

        reg = get_registry()
        reg.register_executor("vector_search", custom_vec)

        result = await run_tool("vector_search", {"query": "machine learning", "limit": 5})
        assert result.success
        assert len(result.data["hits"]) == 1
        assert result.data["hits"][0]["score"] == 0.92

    @pytest.mark.asyncio
    async def test_model_call_custom_executor(self):
        from oracle.tools.registry import get_registry, run_tool

        async def custom_llm(params):
            return {
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": "42"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
                "model_used": "gpt-4o",
                "fallback_chain": [],
                "call_time_ms": 1200.0,
            }

        reg = get_registry()
        reg.register_executor("model_call", custom_llm)

        result = await run_tool("model_call", {
            "messages": [{"role": "user", "content": "2+2?"}],
        })
        assert result.success
        assert result.data["model_used"] == "gpt-4o"
        assert result.data["choices"][0]["message"]["content"] == "42"


# ---------------------------------------------------------------------------
# 5. Adapter node tests
# ---------------------------------------------------------------------------

class TestAdapterNodes:
    """Test that adapter nodes correctly read state and write results."""

    @pytest.mark.asyncio
    async def test_graph_search_node_reads_question(self):
        from oracle.tools.adapters import graph_search_node
        state = {"question": "What is the capital of France?"}
        result = await graph_search_node(state)
        assert "evidence" in result
        assert result["evidence"][0]["source"] == "graph_search"

    @pytest.mark.asyncio
    async def test_graph_search_node_override_query(self):
        from oracle.tools.adapters import graph_search_node
        state = {
            "question": "ignored question",
            "graph_query": "MATCH (n:City) RETURN n",
        }
        result = await graph_search_node(state)
        assert "evidence" in result

    @pytest.mark.asyncio
    async def test_vector_search_node_reads_question(self):
        from oracle.tools.adapters import vector_search_node
        state = {"question": "Tell me about AI safety"}
        result = await vector_search_node(state)
        assert "evidence" in result
        assert result["evidence"][0]["source"] == "vector_search"

    @pytest.mark.asyncio
    async def test_vector_search_node_custom_collection(self):
        from oracle.tools.adapters import vector_search_node
        state = {
            "question": "test",
            "search_collection": "my_custom_collection",
            "search_limit": 3,
        }
        result = await vector_search_node(state)
        assert "evidence" in result

    @pytest.mark.asyncio
    async def test_claim_trace_node_no_claims(self):
        from oracle.tools.adapters import claim_trace_node
        state = {"claims": []}
        result = await claim_trace_node(state)
        assert result == {}

    @pytest.mark.asyncio
    async def test_claim_trace_node_with_claims(self):
        from oracle.tools.adapters import claim_trace_node
        state = {
            "claims": [
                {"claim_id": "claim-001", "statement": "Test claim"},
                {"claim_id": "claim-002", "statement": "Another claim"},
            ],
        }
        result = await claim_trace_node(state)
        assert "provenance" in result
        assert len(result["provenance"]) == 2

    @pytest.mark.asyncio
    async def test_source_fetch_node_no_evidence(self):
        from oracle.tools.adapters import source_fetch_node
        state = {"evidence": []}
        result = await source_fetch_node(state)
        assert result == {}

    @pytest.mark.asyncio
    async def test_source_fetch_node_with_sources(self):
        from oracle.tools.adapters import source_fetch_node
        state = {
            "evidence": [
                {"source_id": "src-001"},
                {"source_id": "src-002", "retrieval_type": "url"},
            ],
        }
        result = await source_fetch_node(state)
        assert result == {}  # demo source_fetch returns None source

    @pytest.mark.asyncio
    async def test_contradiction_check_node_insufficient_claims(self):
        from oracle.tools.adapters import contradiction_check_node
        state = {"claims": [{"claim_id": "only-one"}]}
        result = await contradiction_check_node(state)
        assert result == {}

    @pytest.mark.asyncio
    async def test_contradiction_check_node_with_claims(self):
        from oracle.tools.adapters import contradiction_check_node
        state = {
            "claims": [
                {"claim_id": "c1", "statement": "A is true"},
                {"claim_id": "c2", "statement": "A is false"},
            ],
        }
        result = await contradiction_check_node(state)
        assert "claims" in result

    @pytest.mark.asyncio
    async def test_report_note_node(self):
        from oracle.tools.adapters import report_note_node
        state = {
            "note_type": "finding",
            "note_title": "Discovery",
            "note_content": "Found something interesting",
        }
        result = await report_note_node(state)
        assert "citations" in result
        assert result["citations"][0]["title"] == "Discovery"

    @pytest.mark.asyncio
    async def test_build_tool_node(self):
        from oracle.tools.adapters import build_tool_node

        node = build_tool_node(
            tool_name="vector_search",
            params={
                "query": lambda s: s.get("question", ""),
                "limit": 3,
            },
            state_update_key="evidence",
        )

        state = {"question": "quantum computing"}
        result = await node(state)
        assert "evidence" in result


# ---------------------------------------------------------------------------
# 6. all_schemas utility
# ---------------------------------------------------------------------------

class TestSchemaUtils:
    """Test the all_schemas() utility function."""

    def test_all_schemas_returns_all_tools(self):
        from oracle.tools.registry import all_schemas
        schemas = all_schemas()
        assert len(schemas) == 8

        for name, s in schemas.items():
            assert "input" in s
            assert "output" in s
            # Both should be Pydantic BaseModel subclasses
            from pydantic import BaseModel
            assert issubclass(s["input"], BaseModel)
            assert issubclass(s["output"], BaseModel)


# ---------------------------------------------------------------------------
# 7. ToolError structured output
# ---------------------------------------------------------------------------

class TestToolError:
    """Verify ToolError serialization."""

    def test_tool_error_all_fields(self):
        from oracle.tools.schemas import ToolError, ErrorCode
        err = ToolError(
            code=ErrorCode.CONNECTION_FAILED,
            message="Neo4j refused connection",
            details={"host": "localhost", "port": 7687},
            retryable=True,
        )
        dumped = err.model_dump()
        assert dumped["code"] == "connection_failed"
        assert dumped["message"] == "Neo4j refused connection"
        assert dumped["details"]["host"] == "localhost"
        assert dumped["retryable"] is True

    def test_tool_error_default_retryable(self):
        from oracle.tools.schemas import ToolError, ErrorCode
        err = ToolError(code=ErrorCode.NOT_FOUND, message="Not found")
        assert err.retryable is True  # default
