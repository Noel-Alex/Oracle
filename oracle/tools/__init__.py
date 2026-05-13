"""ORACLE tool registry — typed tools callable from LangGraph nodes.

Tools
-----
graph_search       : Query the Neo4j knowledge graph for entity/relationship paths.
vector_search      : Semantic search over Qdrant embeddings.
entity_lookup      : Resolve and retrieve entity details from the graph.
claim_trace        : Walk provenance chains from claim back to source.
source_fetch       : Retrieve original source documents or corpus chunks.
contradiction_check : Compare two (or more) claims for logical conflicts.
model_call        : Route an LLM request through the model router.
report_note       : Append a structured note to the investigation report.

Usage
-----

    from oracle.tools import get_tool, run_tool, ToolRegistry, all_schemas

    registry = ToolRegistry()
    result = registry.run_tool("vector_search", {"query": "...", "limit": 5})

    # LangGraph adapter
    result = registry.run_tool_as_node("graph_search", {"query": "...", "state": state, "state_update_key": "evidence"}, current_state)
"""

from oracle.tools.schemas import (
    GraphSearchInput,
    GraphSearchOutput,
    VectorSearchInput,
    VectorSearchOutput,
    EntityLookupInput,
    EntityLookupOutput,
    ClaimTraceInput,
    ClaimTraceOutput,
    SourceFetchInput,
    SourceFetchOutput,
    ContradictionCheckInput,
    ContradictionCheckOutput,
    ModelCallInput,
    ModelCallOutput,
    ReportNoteInput,
    ReportNoteOutput,
    ToolError,
    ToolResult,
    TOOL_INPUT_SCHEMAS,
)
from oracle.tools.registry import ToolRegistry, get_tool, run_tool, all_schemas
from oracle.tools.adapters import (
    graph_search_node,
    vector_search_node,
    entity_lookup_node,
    claim_trace_node,
    source_fetch_node,
    contradiction_check_node,
    model_call_node,
    report_note_node,
    build_tool_node,
)

__all__ = [
    # schemas
    "GraphSearchInput",
    "GraphSearchOutput",
    "VectorSearchInput",
    "VectorSearchOutput",
    "EntityLookupInput",
    "EntityLookupOutput",
    "ClaimTraceInput",
    "ClaimTraceOutput",
    "SourceFetchInput",
    "SourceFetchOutput",
    "ContradictionCheckInput",
    "ContradictionCheckOutput",
    "ModelCallInput",
    "ModelCallOutput",
    "ReportNoteInput",
    "ReportNoteOutput",
    "ToolError",
    "ToolResult",
    "TOOL_INPUT_SCHEMAS",
    # registry
    "ToolRegistry",
    "get_tool",
    "run_tool",
    "all_schemas",
    # adapters
    "graph_search_node",
    "vector_search_node",
    "entity_lookup_node",
    "claim_trace_node",
    "source_fetch_node",
    "contradiction_check_node",
    "model_call_node",
    "report_note_node",
    "build_tool_node",
]
