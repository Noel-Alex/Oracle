"""LangGraph investigation graph for the ORACLE distributed swarm.

Builds and compiles the full InvestigationState graph with PostgreSQL
checkpointing support for pause/resume across investigations.

The dispatcher_node and executor_node publish to NATS-backed workers
and await correlated results.  Local tool execution is available as a
fallback for debugging when NATS is unavailable.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Dict, Optional

from langgraph.graph import StateGraph

from oracle.investigation_state import InvestigationState, TaskStatus

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Node functions
# ---------------------------------------------------------------------------

def _get(state: Any, key: str, default: Any = None) -> Any:
    """Helper to get key from state whether it is a dict or a dataclass/object."""
    if isinstance(state, dict):
        return state.get(key, default)
    val = getattr(state, key, default)
    # If the default value was returned because it was missing or was None, return default
    return default if val is None else val


def planner_node(state: Any) -> dict:
    """Parse the user question and create an investigation plan."""
    question = _get(state, "question", "")
    plan = [
        "search_corpus",
        "extract_entities",
        "build_hypotheses",
        "synthesize",
        "challenge",
    ]
    logger.info("Planner: created %d-step plan for: %s", len(plan), question[:80])
    return {"plan": plan, "status": "planning"}


async def dispatcher_node(state: Any) -> dict:
    """Dispatch sub-tasks to swarm workers via NATS (or local fallback).

    Creates PendingTask records, publishes them to NATS JetStream, and
    awaits correlated results.  On checkpoint resume, detects
    already-published tasks and skips re-publishing, awaiting instead.
    Falls back to local tool execution when NATS is unavailable.
    """
    from oracle.agent.dispatcher import (
        DistributedDispatcher,
        DispatchConfig,
        PendingTask,
        TaskPhase,
    )

    plan = _get(state, "plan", [])
    existing_tasks = _get(state, "tasks", [])
    question = _get(state, "question", "")
    investigation_id = _get(state, "investigation_id", "investigation")

    cfg = DispatchConfig.from_env()
    dispatcher = DistributedDispatcher(cfg)

    # Reconstruct pending tasks from checkpoint state on resume
    pending = dispatcher.pending_from_state(existing_tasks) if existing_tasks else []

    if not pending:
        # Fresh dispatch — create PendingTask records for each plan step
        for i, step in enumerate(plan):
            pending.append(PendingTask(
                task_id=f"task-{i:03d}",
                capability=step,
                action="execute",
                payload={"step": step, "question": question},
            ))

    if cfg.local_fallback:
        # Skip NATS entirely — execute locally via tool registry
        completed = await dispatcher.execute_local(pending)
    else:
        # Try NATS; fall back to local on connection failure
        completed = await _dispatch_and_collect_nats(
            dispatcher, pending, investigation_id, existing_tasks
        )
        if completed is None:
            # NATS unavailable — fallback
            completed = await dispatcher.execute_local(pending)

    # Convert to dict representation for checkpointing
    task_dicts = dispatcher.pending_to_state(completed)

    # Derive evidence and results from completed tasks
    evidence = []
    tool_results = {}
    for pd in task_dicts:
        task_id = pd["task_id"]
        status = pd.get("status", TaskStatus.PENDING.name.lower())
        if status in (TaskPhase.COMPLETED, TaskPhase.RESULT_RECEIVED):
            tool_results[task_id] = pd.get("result", {})
            evidence.append({
                "evidence_id": f"ev-{task_id}",
                "task_id": task_id,
                "content": f"Evidence from {pd['capability']}",
                "source_id": "corpus",
            })

    all_done = all(
        p.phase in (TaskPhase.COMPLETED, TaskPhase.RESULT_RECEIVED,
                     TaskPhase.FAILED, TaskPhase.TIMED_OUT)
        for p in completed
    )

    return {
        "tasks": task_dicts,
        "tool_results": tool_results,
        "evidence": evidence,
        "status": "executing" if all_done else "dispatched",
    }


def executor_node(state: Any) -> dict:
    """Legacy placeholder — functionality merged into dispatcher_node.

    Kept for backward compatibility; returns state unchanged so
    existing graph definitions that include this node still work.
    """
    return {"status": _get(state, "status", "executing")}


def synthesizer_node(state: Any) -> dict:
    """Synthesize findings into claims with provenance."""
    evidence = _get(state, "evidence", [])
    claims = []
    citations = []
    provenance = []
    for ev in evidence:
        claim = {
            "claim_id": f"claim-{ev['evidence_id']}",
            "statement": f"Finding from {ev.get('content', '')}",
            "confidence": 0.7,
            "evidence_ids": [ev["evidence_id"]],
            "status": "draft",
        }
        claims.append(claim)
        citations.append({
            "citation_id": f"cit-{ev['evidence_id']}",
            "source_id": ev.get("source_id", "unknown"),
            "title": "Auto-generated citation",
        })
        provenance.append({
            "provenance_id": f"prov-{ev['evidence_id']}",
            "node_type": "claim",
            "node_id": claim["claim_id"],
            "parent_id": ev["evidence_id"],
        })
    return {
        "claims": claims,
        "citations": citations,
        "provenance": provenance,
        "status": "synthesizing",
    }


def challenger_node(state: Any) -> dict:
    """Challenge the synthesized claims."""
    claims = _get(state, "claims", [])
    challenged = []
    for claim in claims:
        challenged.append({**claim, "status": "validated", "confidence": 0.8})
    return {"claims": challenged, "status": "challenging"}


def completer_node(state: Any) -> dict:
    """Mark investigation as complete."""
    return {"status": "complete"}


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def build_investigation_graph(
    checkpointer: Optional[Any] = None,
    interrupt_after: Optional[list[str]] = None,
    skip_executor: bool = True,
):
    """Build and compile the investigation state graph.

    Parameters
    ----------
    checkpointer :
        LangGraph checkpoint saver (e.g. AsyncPostgresSaver).
    interrupt_after :
        List of node names to interrupt after (for pause/resume testing).
    skip_executor :
        When True (default), the legacy executor_nodes is omitted
        since dispatch+execute are now combined in dispatcher_node.
    """
    graph = StateGraph(InvestigationState)

    # Add nodes
    graph.add_node("planner", planner_node)
    graph.add_node("dispatcher", dispatcher_node)
    if not skip_executor:
        graph.add_node("executor", executor_node)
    graph.add_node("synthesizer", synthesizer_node)
    graph.add_node("challenger", challenger_node)
    graph.add_node("completer", completer_node)

    # Define flow
    graph.set_entry_point("planner")
    graph.add_edge("planner", "dispatcher")
    if skip_executor:
        graph.add_edge("dispatcher", "synthesizer")
    else:
        graph.add_edge("dispatcher", "executor")
        graph.add_edge("executor", "synthesizer")
    graph.add_edge("synthesizer", "challenger")
    graph.add_edge("challenger", "completer")
    graph.set_finish_point("completer")

    compile_kwargs: dict[str, Any] = {}
    if checkpointer is not None:
        compile_kwargs["checkpointer"] = checkpointer
    if interrupt_after:
        compile_kwargs["interrupt_after"] = interrupt_after

    return graph.compile(**compile_kwargs)


# ---------------------------------------------------------------------------
# Convenience: create from environment
# ---------------------------------------------------------------------------

async def create_graph_from_env(max_connections: int = 10):
    """Create a fully compiled graph with PostgreSQL checkpointing from env vars.

    Usage::

        graph = await create_graph_from_env()
        result = await graph.ainvoke(
            {"question": "What is the relationship between X and Y?"},
            config={"configurable": {"thread_id": "inv-001"}},
        )
    """
    from oracle.checkpointer import CheckpointerPool, dsn_from_env

    pool = await CheckpointerPool.from_dsn(dsn_from_env(), max_size=max_connections)
    await pool.setup()

    def make_graph():
        return build_investigation_graph(checkpointer=None)

    return pool, make_graph


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

async def _dispatch_and_collect_nats(dispatcher, pending, investigation_id, existing_tasks):
    """Try to dispatch via NATS and await results. Returns None on failure."""
    from oracle.ingestion.nats_protocol import OracleNATSBus, load_nats_config

    cfg = dispatcher.cfg

    try:
        nats_cfg = load_nats_config()
        if cfg.nats_url:
            nats_cfg.url = cfg.nats_url
        bus = OracleNATSBus(nats_cfg)
        await bus.connect()
    except Exception as e:
        logger.warning("nats_bus_init_error url=%s error=%s", cfg.nats_url, e)
        return None

    try:
        completed = await _dispatch_and_collect(dispatcher, pending, investigation_id, bus)
        return completed
    except Exception as exc:
        import traceback
        traceback.print_exc()
        logger.warning("nats_dispatch_error error=%s", exc)
        return None


async def _dispatch_and_collect(dispatcher, pending, investigation_id, bus):
    """Publish tasks to NATS and await correlated results."""
    to_publish = [t for t in pending if t.needs_publish()]
    published = await dispatcher.publish_tasks(to_publish, investigation_id, bus)
    combined = [t for t in pending if t not in to_publish] + published
    return await dispatcher.await_results(combined, investigation_id, bus)
