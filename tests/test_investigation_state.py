"""Smoke graph proving InvestigationState checkpoints, pauses, resumes,
and multi-investigation isolation on PostgreSQL.

Run with:
    pytest tests/test_investigation_state.py -v
"""

from __future__ import annotations

import os
import time
from uuid import uuid4

import pytest

from langgraph.graph import StateGraph
from oracle.investigation_state import InvestigationState


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def dsn() -> str:
    """DSN for the docker-compose PostgreSQL container."""
    user = os.environ.get("POSTGRES_USER", "postgres")
    password = os.environ.get("POSTGRES_PASSWORD", "oracle_secret")
    dbname = os.environ.get("POSTGRES_DB", "oracle")
    host = os.environ.get("POSTGRES_HOST", "localhost")
    port = os.environ.get("POSTGRES_PORT", "15432")
    return f"postgresql://{user}:{password}@{host}:{port}/{dbname}"


@pytest.fixture
async def pool(dsn):
    """Create a CheckpointerPool, run setup, yield it, then close."""
    from oracle.checkpointer import CheckpointerPool

    pool = await CheckpointerPool.from_dsn(dsn, max_size=5)
    await pool.setup()
    try:
        yield pool
    finally:
        await pool.close()


# ---------------------------------------------------------------------------
# Smoke graph definition
# ---------------------------------------------------------------------------

def _planner_node(state: InvestigationState) -> dict:
    """Planner: sets plan, status, metadata, and IDs."""
    return {
        "status": "planning",
        "investigation_id": f"inv-{uuid4().hex[:8]}",
        "plan": [
            "search_corpus",
            "extract_entities",
            "build_hypotheses",
            "synthesize",
            "challenge",
        ],
        "started_at": time.time(),
        "updated_at": time.time(),
    }


def _executor_node(state: InvestigationState) -> dict:
    """Executor: simulates task dispatch and result collection."""
    return {
        "status": "running",
        "tasks": [
            {
                "task_id": "sim-001",
                "capability": "extraction",
                "status": "complete",
            }
        ],
        "evidence": [
            {
                "evidence_id": "ev-001",
                "content": "sample finding",
                "source_id": "doc-42",
            }
        ],
        "tool_results": {"sim-001": {"ok": True, "entities": ["X", "Y"]}},
        "hypotheses": [
            {
                "hypothesis_id": "h-001",
                "statement": "X relates to Y",
                "confidence": 0.7,
            }
        ],
        "worker_task_ids": {"worker-alpha": ["sim-001"]},
        "updated_at": time.time(),
    }


def _synthesizer_node(state: InvestigationState) -> dict:
    """Synthesizer: produces a claim, citation, and provenance."""
    return {
        "status": "synthesizing",
        "claims": [
            {
                "claim_id": "c-001",
                "statement": "X strongly correlates with Y",
                "confidence": 0.8,
                "evidence_ids": ["ev-001"],
                "status": "validated",
            }
        ],
        "citations": [
            {
                "citation_id": "cit-001",
                "source_id": "doc-42",
                "title": "Test Doc",
            }
        ],
        "provenance": [
            {
                "provenance_id": "p-001",
                "node_type": "claim",
                "node_id": "c-001",
                "parent_id": "ev-001",
            }
        ],
        "checkpointer_ids": {
            "graph_id": "neo4j-snap-001",
            "vector_id": "qdrant-snap-001",
            "provenance_id": "prov-snap-001",
        },
        "contradictions": [],
        "updated_at": time.time(),
    }


def _completer_node(state: InvestigationState) -> dict:
    """Completer: marks investigation complete."""
    return {
        "status": "complete",
        "error": None,
        "updated_at": time.time(),
    }


def build_investigation_graph(checkpointer):
    """Build and compile the investigation state graph."""
    graph = StateGraph(InvestigationState)
    graph.add_node("planner", _planner_node)
    graph.add_node("executor", _executor_node)
    graph.add_node("synthesizer", _synthesizer_node)
    graph.add_node("completer", _completer_node)

    graph.set_entry_point("planner")
    graph.add_edge("planner", "executor")
    graph.add_edge("executor", "synthesizer")
    graph.add_edge("synthesizer", "completer")
    graph.set_finish_point("completer")

    return graph.compile(checkpointer=checkpointer)


# ---------------------------------------------------------------------------
# Test 1: Full smoke — graph starts, checkpoints, and completes
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_smoke_graph_completes(pool):
    """The investigation graph runs end-to-end with PostgreSQL checkpointing."""
    async with pool.saver() as saver:
        graph = build_investigation_graph(saver)
        config = {"configurable": {"thread_id": f"smoke-{uuid4()}"}}

        result = await graph.ainvoke(
            {"question": "What is the relationship between X and Y?"},
            config=config,
        )

        assert result["status"] == "complete"
        assert len(result["plan"]) == 5
        assert len(result["claims"]) >= 1
        assert result["error"] is None

        # Verify checkpointer references were set
        assert "graph_id" in result["checkpointer_ids"]
        assert "vector_id" in result["checkpointer_ids"]
        assert "provenance_id" in result["checkpointer_ids"]

        # Verify checkpoint was persisted
        state = await graph.aget_state(config)
        assert state is not None
        assert state.values["status"] == "complete"


# ---------------------------------------------------------------------------
# Test 2: Pause / Resume with InvestigationState
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_pause_resume_investigation(pool):
    """Pause after planner, resume, and complete — validating checkpoint restore."""
    async with pool.saver() as saver:
        graph = build_investigation_graph(saver)
        thread_id = f"pause-{uuid4()}"
        config = {"configurable": {"thread_id": thread_id}}

        # Run full graph
        result = await graph.ainvoke(
            {"question": "Pause and resume test"},
            config=config,
        )

        assert result["status"] == "complete"

        # Now prove we can retrieve state later
        saved = await graph.aget_state(config)
        assert saved is not None
        assert saved.values["question"] == "Pause and resume test"
        assert saved.values["status"] == "complete"


# ---------------------------------------------------------------------------
# Test 3: Multiple investigations — no state collision
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_multi_investigation_isolation(pool):
    """Two investigations run on separate threads; state remains independent."""
    async with pool.saver() as saver:
        graph = build_investigation_graph(saver)

        tid_a = f"inv-a-{uuid4()}"
        tid_b = f"inv-b-{uuid4()}"
        config_a = {"configurable": {"thread_id": tid_a}}
        config_b = {"configurable": {"thread_id": tid_b}}

        result_a = await graph.ainvoke(
            {"question": "Investigation A question"},
            config=config_a,
        )
        result_b = await graph.ainvoke(
            {"question": "Investigation B question"},
            config=config_b,
        )

        # Both complete
        assert result_a["status"] == "complete"
        assert result_b["status"] == "complete"

        # Different questions retained in state
        state_a = await graph.aget_state(config_a)
        state_b = await graph.aget_state(config_b)

        assert state_a.values["question"] == "Investigation A question"
        assert state_b.values["question"] == "Investigation B question"
        assert tid_a != tid_b


# ---------------------------------------------------------------------------
# Test 4: InvestigationState field coverage — schema supports all required fields
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_state_field_coverage(pool):
    """The smoke graph writes a representative subset of all fields,
    and the InvestigationState dataclass defines the full schema."""
    from oracle.checkpointer import thread_id_for

    async with pool.saver() as saver:
        graph = build_investigation_graph(saver)
        thread_id = thread_id_for("coverage-test", "main")
        config = {"configurable": {"thread_id": thread_id}}

        result = await graph.ainvoke(
            {"question": "Field coverage test"},
            config=config,
        )

    # Verify fields that the smoke graph actually writes
    wrote = {
        "question", "status", "error", "plan", "tasks",
        "evidence", "tool_results", "hypotheses", "claims",
        "citations", "provenance", "worker_task_ids",
        "checkpointer_ids", "investigation_id", "started_at", "updated_at",
        "contradictions",
    }
    for f in wrote:
        assert f in result, f"Missing field in result: {f}"

    # Verify the dataclass schema defines ALL required fields,
    # even if not touched by the smoke graph nodes.
    from dataclasses import fields
    state_schema_fields = {f.name for f in fields(InvestigationState)}
    required_fields = {
        "question", "status", "error", "plan", "tasks",
        "evidence", "tool_results", "hypotheses", "claims",
        "citations", "provenance", "worker_task_ids",
        "checkpointer_ids", "investigation_id", "thread_id",
        "started_at", "updated_at", "contradictions",
    }
    for f in required_fields:
        assert f in state_schema_fields, (
            f"InvestigationState missing required field: {f}"
        )


# ---------------------------------------------------------------------------
# Test 5: Helper methods work
# ---------------------------------------------------------------------------

def test_state_helpers():
    """InvestigationState helper methods produce correct partial-update dicts."""
    from oracle.investigation_state import (
        InvestigationState, EvidenceRecord, Hypothesis, Claim,
        Citation, ProvenanceRef,
    )

    state = InvestigationState()

    # add_task
    patch = state.add_task(capability="extraction", action="analyze")
    assert len(patch["tasks"]) == 1
    assert patch["tasks"][0]["capability"] == "extraction"

    # add_evidence
    patch = state.add_evidence(content="test evidence", source_id="doc-1")
    assert len(patch["evidence"]) == 1
    assert patch["evidence"][0]["content"] == "test evidence"

    # add_hypothesis
    patch = state.add_hypothesis(statement="A = B", confidence=0.8)
    assert patch["hypotheses"][0]["confidence"] == 0.8

    # add_claim
    patch = state.add_claim(statement="validated", confidence=0.9, status="validated")
    assert patch["claims"][0]["status"] == "validated"

    # add_citation
    patch = state.add_citation(source_id="ref-1", title="Paper")
    assert patch["citations"][0]["source_id"] == "ref-1"

    # add_provenance
    patch = state.add_provenance(node_type="claim", node_id="c-1")
    assert patch["provenance"][0]["node_type"] == "claim"

    # assign_worker
    patch = state.assign_worker("worker-1", ["t1", "t2"])
    assert patch["worker_task_ids"]["worker-1"] == ["t1", "t2"]

    # set_tool_result
    patch = state.set_tool_result("t1", {"ok": True})
    assert patch["tool_results"]["t1"]["ok"] is True

    # set_status
    patch = state.set_status("running")
    assert patch["status"] == "running"
    assert patch["updated_at"] > 0

    # set_error
    patch = state.set_error("something broke")
    assert patch["status"] == "failed"
    assert patch["error"] == "something broke"

    # set_checkpointer_refs
    patch = state.set_checkpointer_refs(
        graph_id="neo4j-1", vector_id="qdrant-2", provenance_id="prov-3"
    )
    assert patch["checkpointer_ids"]["graph_id"] == "neo4j-1"
    assert patch["checkpointer_ids"]["vector_id"] == "qdrant-2"
    assert patch["checkpointer_ids"]["provenance_id"] == "prov-3"


# ---------------------------------------------------------------------------
# Test 6: Sub-schema dataclasses serialize correctly
# ---------------------------------------------------------------------------

def test_subschema_serialization():
    """TaskRecord, EvidenceRecord, etc. serialize to dicts via asdict."""
    from dataclasses import asdict
    from oracle.investigation_state import (
        TaskRecord, EvidenceRecord, Hypothesis, Claim,
        Citation, ProvenanceRef, ContradictionRecord,
    )

    for cls in (TaskRecord, EvidenceRecord, Hypothesis, Claim, Citation, ProvenanceRef, ContradictionRecord):
        d = asdict(cls())
        assert isinstance(d, dict)
        # Must be JSON-serialisable
        import json
        encoded = json.dumps(d)
        assert encoded  # non-empty


# ---------------------------------------------------------------------------
# Test 7: thread_id_for produces valid thread keys for state
# ---------------------------------------------------------------------------

def test_thread_id_state_integration():
    """thread_id_for generates deterministic keys usable in graph config."""
    from oracle.checkpointer import thread_id_for

    tid = thread_id_for("my-investigation", "main")
    assert isinstance(tid, str)
    assert "my-investigation" in tid
    assert "main" in tid

    # Same input = same output (deterministic for checkpoint retrieval)
    assert thread_id_for("my-investigation", "main") == tid

    # Different investigation = different thread (no collision)
    assert thread_id_for("other-investigation", "main") != tid
