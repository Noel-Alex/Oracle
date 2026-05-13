"""LangGraph-compatible adapter nodes for ORACLE tools.

Every tool gets an async node function that:
1. Reads from LangGraph state
2. Calls the tool via the registry
3. Writes a structured partial update back to state

Two usage patterns:

A) Pre-built node functions (easiest):

    from oracle.tools.adapters import vector_search_node

    graph.add_node("search", vector_search_node)

B) Dynamic builder (for parametrised state key mapping):

    node = build_tool_node(
        tool_name="graph_search",
        params={"query": lambda s: s.get("question", "")},
        state_update_key="evidence",
        transform_result=lambda r: [{"content": r["text"]}],
    )
    graph.add_node("graph_search", node)
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional

from oracle.tools.registry import run_tool

logger = logging.getLogger("oracle.tools.adapters")


# ---------------------------------------------------------------------------
# Generic adapter builder
# ---------------------------------------------------------------------------

def build_tool_node(
    tool_name: str,
    params: Dict[str, Any],
    state_update_key: str,
    transform_result: Optional[Callable[[dict], Any]] = None,
    error_key: str = "error",
) -> Callable:
    """Build a LangGraph node that calls a tool and writes the result to state.

    Parameters
    ----------
    tool_name :
        The tool name (e.g. "graph_search").
    params :
        Dict mapping param names to values or callables that take the full
        state dict and return the param value.
    state_update_key :
        Key under which the result will be stored in the returned state dict.
    transform_result :
        Optional function to transform the raw tool result before storing.
        If None, the raw result dict is stored as-is.
    error_key :
        Key under which to store error info on failure.

    Returns
    -------
    async_node :
        An async callable(state: dict, config: dict = None) -> dict
    """

    async def async_node(state: dict, config: Optional[dict] = None) -> dict:
        resolved: Dict[str, Any] = {}
        for k, v in params.items():
            if callable(v):
                resolved[k] = v(state)
            else:
                resolved[k] = v

        try:
            result = await run_tool(tool_name, resolved)
        except Exception as exc:
            logger.error("tool_node_failed tool=%s error=%s", tool_name, exc)
            return {error_key: f"Tool '{tool_name}' failed: {exc}"}

        if result.success:
            data = result.data if result.data is not None else {}
            if transform_result is not None:
                data = transform_result(data)
            return {state_update_key: data}
        else:
            err = result.error
            msg = f"Tool '{tool_name}' error [{err.code}]: {err.message}" if err else f"Tool '{tool_name}' failed"
            logger.warning("tool_node_error tool=%s msg=%s", tool_name, msg)
            return {error_key: msg}

    async_node.__name__ = f"{tool_name}_node"
    return async_node


# ---------------------------------------------------------------------------
# Pre-built node functions for each tool
# ---------------------------------------------------------------------------

async def graph_search_node(state: dict, config: Optional[dict] = None) -> dict:
    """Run graph_search and append results to state["evidence"]."""
    from oracle.tools.registry import get_registry

    query = state.get("question", "")
    # Allow override from state
    query = state.get("graph_query", query)
    input_params = {"query": query, "max_depth": state.get("graph_max_depth", 3), "max_results": state.get("graph_max_results", 20)}

    if state.get("entity_types"):
        input_params["entity_types"] = state["entity_types"]

    result = await run_tool("graph_search", input_params)
    if result.success:
        return {"evidence": [{"content": result.data, "source": "graph_search"}]}
    return {"error": f"graph_search failed: {result.error.message if result.error else 'unknown'}"}


async def vector_search_node(state: dict, config: Optional[dict] = None) -> dict:
    """Run vector_search and append results to state["evidence"]."""
    query = state.get("question", "")
    query = state.get("search_query", query)

    input_params = {"query": query, "limit": state.get("search_limit", 10)}
    if state.get("search_collection"):
        input_params["collection"] = state["search_collection"]

    result = await run_tool("vector_search", input_params)
    if result.success:
        return {"evidence": [{"content": result.data, "source": "vector_search"}]}
    return {"error": f"vector_search failed: {result.error.message if result.error else 'unknown'}"}


async def claim_trace_node(state: dict, config: Optional[dict] = None) -> dict:
    """Walk provenance chains for claims in state and store in state["provenance"]."""
    claims = state.get("claims", [])
    if not claims:
        return {}

    results = []
    for claim in claims:
        claim_id = claim.get("claim_id") if isinstance(claim, dict) else getattr(claim, "claim_id", None)
        if not claim_id:
            continue
        result = await run_tool("claim_trace", {"claim_id": claim_id})
        if result.success:
            results.append(result.data)

    return {"provenance": results} if results else {"error": "no claims to trace"}


async def source_fetch_node(state: dict, config: Optional[dict] = None) -> dict:
    """Fetch source documents for evidence in state and append to state["citations"]."""
    evidence = state.get("evidence", [])
    if not evidence:
        return {}

    citations = []
    for ev in evidence:
        source_id = ev.get("source_id")
        if not source_id:
            continue
        result = await run_tool("source_fetch", {
            "source_id": source_id,
            "retrieval_type": ev.get("retrieval_type", "corpus"),
        })
        if result.success and result.data and result.data.get("source"):
            citations.append(result.data)

    return {"citations": citations} if citations else {}


async def entity_lookup_node(state: dict, config: Optional[dict] = None) -> dict:
    """Look up entities by name/id from the investigation question and store details."""
    # Extract candidate entity names from state
    names = state.get("entity_names", [])
    results = []
    for name in names:
        result = await run_tool("entity_lookup", {
            "entity_name": name,
            "include_relationships": True,
            "include_provenance": True,
        })
        if result.success:
            results.append(result.data)

    if results:
        return {"evidence": [{"content": r, "source": "entity_lookup"} for r in results]}
    return {}


async def contradiction_check_node(state: dict, config: Optional[dict] = None) -> dict:
    """Check claims in state for contradictions and store conflicts."""
    claims = state.get("claims", [])
    if len(claims) < 2:
        return {}

    claim_ids = []
    for claim in claims:
        cid = claim.get("claim_id") if isinstance(claim, dict) else getattr(claim, "claim_id", None)
        if cid:
            claim_ids.append(cid)

    if len(claim_ids) < 2:
        return {}

    result = await run_tool("contradiction_check", {
        "claim_ids": claim_ids,
        "check_method": state.get("contradiction_method", "llm"),
    })

    return {
        "claims": _apply_contradiction_updates(claims, result),
    }


def _apply_contradiction_updates(claims: list, result) -> list:
    """Apply contradiction findings back to claim records."""
    if not result.success or not result.data:
        return claims

    # Mark claims involved in contradictions
    contradiction_data = result.data
    contradictions = contradiction_data.get("contradictions", []) if contradiction_data else []
    for pair in contradictions:
        for claim in claims:
            cid = claim.get("claim_id") if isinstance(claim, dict) else getattr(claim, "claim_id", None)
            if cid in (pair.get("claim_a_id"), pair.get("claim_b_id")):
                if isinstance(claim, dict):
                    claim["contradiction_flag"] = True
                    claim.setdefault("metadata", {})["contradiction_level"] = pair.get("level")
    return claims


async def model_call_node(state: dict, config: Optional[dict] = None) -> dict:
    """Call an LLM via the model router and store the output."""
    try:
        from langchain_core.messages import AIMessage
    except ImportError:
        AIMessage = None  # type: ignore

    messages = state.get("messages", [])
    # Convert message objects to dict format if needed
    formatted_messages = []
    for msg in messages:
        if hasattr(msg, "type") and hasattr(msg, "content"):
            formatted_messages.append({
                "role": msg.type if msg.type != "ai" else "assistant",
                "content": msg.content,
            })
        elif isinstance(msg, dict):
            formatted_messages.append(msg)
        else:
            formatted_messages.append({"role": "user", "content": str(msg)})

    input_params = {
        "messages": formatted_messages,
        "max_tokens": state.get("model_max_tokens", 4096),
        "temperature": state.get("model_temperature", 0.0),
    }

    if state.get("task_class"):
        input_params["task_class"] = state["task_class"]

    result = await run_tool("model_call", input_params)
    if result.success:
        choices = result.data.get("choices", []) if result.data else []
        if choices:
            reply = choices[0].get("message", {}).get("content", "") if isinstance(choices[0], dict) else ""
            if AIMessage is not None:
                return {"messages": [AIMessage(content=reply)]}
            return {"messages": [{"role": "assistant", "content": reply}]}
    return {"error": f"model_call failed: {result.error.message if result.error else 'unknown'}"}


async def report_note_node(state: dict, config: Optional[dict] = None) -> dict:
    """Append a structured note to the investigation report."""
    note_type = state.get("note_type", "finding")
    title = state.get("note_title", "")
    content = state.get("note_content", "")

    input_params = {
        "note_type": note_type,
        "title": title,
        "content": content,
    }

    result = await run_tool("report_note", input_params)
    if result.success and result.data:
        return {"citations": [{"note_id": result.data.get("note_id"), "title": title}]}
    return {"error": f"report_note failed: {result.error.message if result.error else 'unknown'}"}
