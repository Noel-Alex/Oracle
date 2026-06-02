"""Tool registry — maps tool names to typed callables with execution handling.

The registry provides:
- ToolRegistration metadata for each tool
- run_tool()  — execute a tool by name with validated input
- get_tool()  — retrieve a single tool's registration
- all_schemas() — return all input/output schema pairs

Executors are pluggable: call registry.register_executor(name, async_fn) to
wire real backends (Neo4j, Qdrant, LiteLLM, etc.) without touching schemas.
When an executor is not wired, the tool returns a mock/demo result so
LangGraph nodes can be tested end-to-end without external services.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Coroutine, Dict, List, Optional

from pydantic import BaseModel, ValidationError

from oracle.tools.schemas import (
    ErrorCode,
    MessageRole,
    NoteType,
    ToolError,
    ToolResult,
    TOOL_INPUT_SCHEMAS,
    # Outputs (used to construct demo results)
    EntityData,
    EntityLookupOutput,
    GraphSearchOutput,
    GraphPathResult,
    ModelCallInput,
    ModelCallOutput,
    ModelChoice,
    LLMMessage,
    ModelUsage,
    NoteType,
    ProvenanceLink,
    ClaimChain,
    ClaimTraceOutput,
    ContradictionCheckOutput,
    SourceContent,
    SourceFetchOutput,
    ReportNoteInput,
    ReportNoteOutput,
    VectorHit,
    VectorSearchOutput,
    ContradictionCheckInput,
    ContradictionLevel,
    ClaimPairContradiction,
    ClaimTraceInput,
    VectorSearchInput,
    SourceFetchInput,
    GraphSearchInput,
    EntityLookupInput,
)

logger = logging.getLogger("oracle.tools.registry")


# ---------------------------------------------------------------------------
# Tool registration metadata
# ---------------------------------------------------------------------------

@dataclass
class ToolRegistration:
    """Metadata for a registered tool."""
    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    executor: Optional[Callable[..., Coroutine[Any, Any, dict]]] = None
    description: str = ""
    tags: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Default demo / mock executors
# ---------------------------------------------------------------------------

async def _demo_graph_search(inp: GraphSearchInput) -> dict:
    return GraphSearchOutput(
        paths=[],
        total_matched=0,
        query_exec_time_ms=0.0,
        cypher_query=f"// Demo: {inp.query[:80]}",
    ).model_dump()


async def _demo_vector_search(inp: VectorSearchInput) -> dict:
    return VectorSearchOutput(
        hits=[],
        query_embedding_dim=None,
        search_time_ms=0.0,
        collection_size=0,
    ).model_dump()


async def _demo_entity_lookup(inp: EntityLookupInput) -> dict:
    return EntityLookupOutput(
        entity=None,
        lookup_method="by_id" if inp.entity_id else "by_name",
        match_count=0,
        lookup_time_ms=0.0,
    ).model_dump()


async def _demo_claim_trace(inp: ClaimTraceInput) -> dict:
    return ClaimTraceOutput(
        chains=[],
        trace_time_ms=0.0,
    ).model_dump()


async def _demo_source_fetch(inp: SourceFetchInput) -> dict:
    return SourceFetchOutput(
        source=None,
        fetch_time_ms=0.0,
        retrieval_method="local_corpus",
    ).model_dump()


async def _demo_contradiction_check(inp: ContradictionCheckInput) -> dict:
    return ContradictionCheckOutput(
        contradictions=[],
        has_any_contradiction=False,
        check_time_ms=0.0,
        checked_pairs=0,
    ).model_dump()


async def _demo_model_call(inp: ModelCallInput) -> dict:
    return ModelCallOutput(
        choices=[
            ModelChoice(
                index=0,
                message=LLMMessage(
                    role=MessageRole.ASSISTANT,
                    content="[demo: model_call not wired to a real model]",
                ),
                finish_reason="stop",
            )
        ],
        usage=None,
        model_used="demo",
        fallback_chain=[],
        call_time_ms=0.0,
    ).model_dump()


async def _demo_report_note(inp: ReportNoteInput) -> dict:
    import uuid
    return ReportNoteOutput(
        note_id=uuid.uuid4().hex[:12],
        note_type=inp.note_type.value if isinstance(inp.note_type, NoteType) else str(inp.note_type),
        title=inp.title,
        stored=True,
        storage_time_ms=0.0,
    ).model_dump()


_DEMO_EXECUTORS: Dict[str, Callable[..., Coroutine[Any, Any, dict]]] = {
    "graph_search": _demo_graph_search,
    "vector_search": _demo_vector_search,
    "entity_lookup": _demo_entity_lookup,
    "claim_trace": _demo_claim_trace,
    "source_fetch": _demo_source_fetch,
    "contradiction_check": _demo_contradiction_check,
    "model_call": _demo_model_call,
    "report_note": _demo_report_note,
}


# ---------------------------------------------------------------------------
# Singleton registry
# ---------------------------------------------------------------------------

class ToolRegistry:
    """Central registry of ORACLE tools.

    Use as a singleton (the tool registry) or instantiate per-test for
    isolated executor wiring.
    """

    def __init__(self, seed_demo: bool = True):
        self._tools: Dict[str, ToolRegistration] = {}
        self._init_schemas()
        if seed_demo:
            for name, executor in _DEMO_EXECUTORS.items():
                reg = self._tools[name]
                reg.executor = executor

    def _init_schemas(self) -> None:
        out_classes: Dict[str, type[BaseModel]] = {
            "graph_search": GraphSearchOutput,
            "vector_search": VectorSearchOutput,
            "entity_lookup": EntityLookupOutput,
            "claim_trace": ClaimTraceOutput,
            "source_fetch": SourceFetchOutput,
            "contradiction_check": ContradictionCheckOutput,
            "model_call": ModelCallOutput,
            "report_note": ReportNoteOutput,
        }
        for name, inp_cls in TOOL_INPUT_SCHEMAS.items():
            self._tools[name] = ToolRegistration(
                name=name,
                input_schema=inp_cls,
                output_schema=out_classes[name],
            )

        # Also register domain-specific investigation tools from new_tools
        try:
            from oracle.tools.new_tools import (
                DOMAIN_TOOL_INPUT_SCHEMAS,
                TemporalQueryOutput,
                RelationshipPathOutput,
                PassengerListOutput,
                FinancialFlowOutput,
            )
            domain_out_classes = {
                "temporal_query": TemporalQueryOutput,
                "relationship_path": RelationshipPathOutput,
                "passenger_list": PassengerListOutput,
                "financial_flow": FinancialFlowOutput,
            }
            for name, inp_cls in DOMAIN_TOOL_INPUT_SCHEMAS.items():
                self._tools[name] = ToolRegistration(
                    name=name,
                    input_schema=inp_cls,
                    output_schema=domain_out_classes[name],
                )
        except ImportError:
            pass  # Domain tools not available — safe to skip

    # --- public API ----------------------------------------------------------

    def register_executor(
        self,
        tool_name: str,
        executor: Callable[..., Coroutine[Any, Any, dict]],
    ) -> None:
        """Wire a real async executor for a tool, replacing the demo stub."""
        reg = self._tools.get(tool_name)
        if reg is None:
            raise ValueError(f"Unknown tool: {tool_name}")
        reg.executor = executor
        logger.info("tool_registered name=%s", tool_name)

    def get_tool(self, tool_name: str) -> ToolRegistration:
        reg = self._tools.get(tool_name)
        if reg is None:
            raise ValueError(f"Unknown tool: {tool_name}")
        return reg

    def list_tools(self) -> List[ToolRegistration]:
        return list(self._tools.values())

    async def run_tool(self, tool_name: str, params: dict) -> ToolResult:
        """Execute a tool by name with raw dict params.

        Validates params against the tool's input Pydantic schema, calls the
        executor, and wraps the result in a ToolResult envelope.
        """
        reg = self.get_tool(tool_name)
        t0 = time.monotonic()

        # Validate input
        try:
            validated = reg.input_schema.model_validate(params)
        except ValidationError as exc:
            return ToolResult.fail(
                code=ErrorCode.INVALID_INPUT,
                message=f"Schema validation failed: {exc}",
                metadata={"tool": tool_name, "elapsed_ms": (time.monotonic() - t0) * 1000},
            )

        executor = reg.executor
        if executor is None:
            return ToolResult.fail(
                code=ErrorCode.SERVICE_UNAVAILABLE,
                message=f"Tool '{tool_name}' has no executor wired",
                metadata={"tool": tool_name, "elapsed_ms": (time.monotonic() - t0) * 1000},
            )

        try:
            raw = await executor(validated)
            elapsed = (time.monotonic() - t0) * 1000
            return ToolResult.ok(data=raw, tool=tool_name, elapsed_ms=elapsed)
        except Exception as exc:
            elapsed = (time.monotonic() - t0) * 1000
            logger.error("tool_failed name=%s error=%s", tool_name, exc, exc_info=True)
            return ToolResult.fail(
                code=ErrorCode.INTERNAL_ERROR,
                message=str(exc),
                details_kw={"tool": tool_name},
                metadata={"tool": tool_name, "elapsed_ms": elapsed},
            )


# ---------------------------------------------------------------------------
# Module-level convenience functions (singleton)
# ---------------------------------------------------------------------------

_registry: Optional[ToolRegistry] = None


def get_registry(seed_demo: bool = True) -> ToolRegistry:
    global _registry
    if _registry is None:
        _registry = ToolRegistry(seed_demo=seed_demo)
    return _registry


def reset_registry() -> None:
    """Clear the singleton (for test isolation)."""
    global _registry
    _registry = None


async def run_tool(tool_name: str, params: dict) -> ToolResult:
    return await get_registry().run_tool(tool_name, params)


def get_tool(tool_name: str) -> ToolRegistration:
    return get_registry().get_tool(tool_name)


def all_schemas() -> Dict[str, Dict[str, type[BaseModel]]]:
    """Return {tool_name: {"input": InputSchema, "output": OutputSchema}}."""
    reg = get_registry()
    return {
        name: {"input": t.input_schema, "output": t.output_schema}
        for name, t in reg._tools.items()
    }
