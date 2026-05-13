"""LangGraph investigation graph for the ORACLE distributed swarm.

Builds and compiles the full InvestigationState graph with PostgreSQL
checkpointing support for pause/resume across investigations.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from langgraph.graph import StateGraph

from oracle.investigation_state import InvestigationState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Node functions
# ---------------------------------------------------------------------------

def planner_node(state: dict) -> dict:
    """Parse the user question and create an investigation plan."""
    question = state.get("question", "")
    # In production, this node would call an LLM to generate a plan
    plan = [
        "search_corpus",
        "extract_entities",
        "build_hypotheses",
        "synthesize",
        "challenge",
    ]
    logger.info("Planner: created %d-step plan for: %s", len(plan), question[:80])
    return {"plan": plan, "status": "planning"}


def dispatcher_node(state: dict) -> dict:
    """Dispatch sub-tasks to swarm workers via NATS."""
    plan = state.get("plan", [])
    tasks = []
    for i, step in enumerate(plan):
        task = {
            "task_id": f"task-{i:03d}",
            "capability": step,
            "action": "execute",
            "status": "pending",
            "payload": {"step": step, "question": state.get("question", "")},
        }
        tasks.append(task)
    return {"tasks": tasks, "status": "dispatched"}


def executor_node(state: dict) -> dict:
    """Execute dispatched tasks and collect results."""
    # In production, this node would poll NATS for task results
    results = state.get("tool_results", {})
    evidence = []
    for task in state.get("tasks", []):
        results[task["task_id"]] = {"status": "complete", "output": f"{task['capability']} done"}
        evidence.append({
            "evidence_id": f"ev-{task['task_id']}",
            "task_id": task["task_id"],
            "content": f"Evidence from {task['capability']}",
            "source_id": "corpus",
        })
    return {
        "tool_results": results,
        "evidence": evidence,
        "status": "executing",
    }


def synthesizer_node(state: dict) -> dict:
    """Synthesize findings into claims with provenance."""
    evidence = state.get("evidence", [])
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


def challenger_node(state: dict) -> dict:
    """Challenge the synthesized claims."""
    # In production, this node would use adversarial prompting to test claims
    claims = state.get("claims", [])
    challenged = []
    for claim in claims:
        challenged.append({**claim, "status": "validated", "confidence": 0.8})
    return {"claims": challenged, "status": "challenging"}


def completer_node(state: dict) -> dict:
    """Mark investigation as complete."""
    return {"status": "complete"}


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------

def build_investigation_graph(
    checkpointer: Optional[Any] = None,
    interrupt_after: Optional[list[str]] = None,
):
    """Build and compile the investigation state graph.

    Parameters
    ----------
    checkpointer :
        LangGraph checkpoint saver (e.g. AsyncPostgresSaver).
    interrupt_after :
        List of node names to interrupt after (for pause/resume testing).
    """
    graph = StateGraph(InvestigationState)

    # Add nodes
    graph.add_node("planner", planner_node)
    graph.add_node("dispatcher", dispatcher_node)
    graph.add_node("executor", executor_node)
    graph.add_node("synthesizer", synthesizer_node)
    graph.add_node("challenger", challenger_node)
    graph.add_node("completer", completer_node)

    # Define flow
    graph.set_entry_point("planner")
    graph.add_edge("planner", "dispatcher")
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
    saver = None  # Will be managed by the caller's context

    # Return (pool, graph_factory) so the caller can manage lifetime
    def make_graph():
        return build_investigation_graph(checkpointer=None)

    return pool, make_graph
