"""Pydantic input/output schemas for all ORACLE tools.

Every tool has:
- <ToolName>Input   — validated parameters the caller must provide
- <ToolName>Output  — structured result returned to the LangGraph state

Plus shared error/result envelopes:
- ToolError   — structured failure with code, message, and optional context
- ToolResult  — union wrapper [success: T | error: ToolError]
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, Generic, List, Optional, TypeVar, Union

from pydantic import BaseModel, Field, field_serializer


# ---------------------------------------------------------------------------
# Shared error + result types
# ---------------------------------------------------------------------------

class ErrorCode(str, Enum):
    """Structured error codes for tool failures."""
    # Network / infrastructure
    CONNECTION_FAILED = "connection_failed"
    TIMEOUT = "timeout"
    SERVICE_UNAVAILABLE = "service_unavailable"
    # Data
    NOT_FOUND = "not_found"
    INVALID_INPUT = "invalid_input"
    PARSE_ERROR = "parse_error"
    # Logic
    CONTRADICTION_UNRESOLVABLE = "contradiction_unresolvable"
    PROVENANCE_BROKEN = "provenance_broken"
    # Auth / permissions
    AUTHENTICATION_FAILED = "authentication_failed"
    PERMISSION_DENIED = "permission_denied"
    # Model / LLM
    MODEL_ERROR = "model_error"
    RATE_LIMITED = "rate_limited"
    # Generic
    INTERNAL_ERROR = "internal_error"


class ToolError(BaseModel):
    """Structured error returned when a tool fails."""
    code: ErrorCode = Field(description="Machine-readable error code")
    message: str = Field(description="Human-readable error description")
    details: Dict[str, Any] = Field(
        default_factory=dict,
        description="Additional context (stack trace, HTTP status, etc.)",
    )
    retryable: bool = Field(
        default=True,
        description="Whether the caller should retry this operation",
    )


T = TypeVar("T")


class ToolResult(BaseModel, Generic[T]):
    """Generic result envelope — either success or structured error."""
    success: bool
    data: Optional[T] = None
    error: Optional[ToolError] = None
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Timing, provider, cache status, etc.",
    )

    @classmethod
    def ok(cls, data: T, **metadata: Any) -> "ToolResult[T]":
        return cls(success=True, data=data, metadata=metadata)

    @classmethod
    def fail(cls, code: ErrorCode, message: str, **kw: Any) -> "ToolResult[T]":
        error = ToolError(code=code, message=message, **kw.get("details_kw", {}))
        if "details_kw" in kw:
            error.details.update(kw["details_kw"])
        return cls(success=False, error=error, **{k: v for k, v in kw.items() if k != "details_kw"})

    @field_serializer("data", when_used="unless-none")
    def serialize_data(self, v: Any) -> dict | None:
        if isinstance(v, BaseModel):
            return v.model_dump()
        return v


# ---------------------------------------------------------------------------
# 1. graph_search  — Neo4j knowledge graph queries
# ---------------------------------------------------------------------------

class GraphSearchInput(BaseModel):
    query: str = Field(description="Natural-language or Cypher-query string")
    entity_types: Optional[List[str]] = Field(
        default=None,
        description="Filter by entity types (Person, Organization, Event, …)",
    )
    max_depth: int = Field(
        default=3, ge=1, le=10,
        description="Maximum relationship hop depth",
    )
    max_results: int = Field(
        default=20, ge=1, le=200,
        description="Maximum number of result paths to return",
    )
    start_node_ids: Optional[List[str]] = Field(
        default=None,
        description="Start search from specific node IDs",
    )
    relationship_types: Optional[List[str]] = Field(
        default=None,
        description="Filter by relationship types (KNOWS, FOUNDED, …)",
    )


class EntityNode(BaseModel):
    node_id: str
    labels: List[str]
    properties: Dict[str, Any]


class RelationshipEdge(BaseModel):
    edge_id: str
    type: str
    start_node: str
    end_node: str
    properties: Dict[str, Any]


class GraphPathResult(BaseModel):
    """A single path returned from a graph search."""
    nodes: List[EntityNode]
    edges: List[RelationshipEdge]
    score: float = Field(default=0.0, description="Relevance/confidence score")
    path_length: int = Field(ge=0)


class GraphSearchOutput(BaseModel):
    paths: List[GraphPathResult]
    total_matched: int = Field(description="Total candidate paths before limiting")
    query_exec_time_ms: float
    cypher_query: Optional[str] = Field(
        default=None,
        description="The generated/executed Cypher query",
    )


# ---------------------------------------------------------------------------
# 2. vector_search  — Qdrant semantic search
# ---------------------------------------------------------------------------

class VectorSearchInput(BaseModel):
    query: str = Field(description="Natural-language query to embed and search")
    collection: str = Field(
        default="oracle_embeddings",
        description="Qdrant collection name",
    )
    limit: int = Field(default=10, ge=1, le=100)
    score_threshold: float = Field(
        default=0.0,
        ge=0.0, le=1.0,
        description="Minimum cosine similarity to include",
    )
    filter_metadata: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Qdrant payload filter conditions",
    )
    embedding_model: Optional[str] = Field(
        default=None,
        description="Embedding model to use; None = default from config",
    )


class VectorHit(BaseModel):
    """A single document hit from vector search."""
    id: str
    score: float
    payload: Dict[str, Any]
    text_snippet: Optional[str] = Field(default=None)


class VectorSearchOutput(BaseModel):
    hits: List[VectorHit]
    query_embedding_dim: Optional[int] = None
    search_time_ms: float
    collection_size: int = Field(description="Total vectors in collection")


# ---------------------------------------------------------------------------
# 3. entity_lookup  — Resolve entity details from graph
# ---------------------------------------------------------------------------

class EntityLookupInput(BaseModel):
    entity_id: Optional[str] = Field(
        default=None,
        description="Explicit node ID to look up",
    )
    entity_name: Optional[str] = Field(
        default=None,
        description="Resolve by name (fuzzy match if exact not found)",
    )
    entity_type: Optional[str] = Field(
        default=None,
        description="Constrain lookup to this type",
    )
    include_relationships: bool = Field(
        default=True,
        description="Also fetch connected nodes and edge types",
    )
    include_provenance: bool = Field(
        default=True,
        description="Include source citations for entity facts",
    )


class RelatedEntity(BaseModel):
    entity_id: str
    name: str
    entity_type: str
    relationship_type: str
    direction: str = Field(description="outgoing | incoming")


class EntityData(BaseModel):
    entity_id: str
    name: str
    entity_types: List[str]
    properties: Dict[str, Any]
    aliases: List[str]
    related_entities: List[RelatedEntity]
    provenance_refs: List[str]
    confidence: float
    last_updated: Optional[str] = None


class EntityLookupOutput(BaseModel):
    entity: Optional[EntityData] = None
    lookup_method: str = Field(description="by_id | by_name | fuzzy")
    match_count: int = Field(description="Number of candidate matches found")
    lookup_time_ms: float


# ---------------------------------------------------------------------------
# 4. claim_trace  — Walk provenance chains from claim to source
# ---------------------------------------------------------------------------

class ClaimTraceInput(BaseModel):
    claim_id: str
    max_depth: int = Field(default=10, ge=1, le=50)
    include_intermediate_nodes: bool = Field(default=True)
    stop_at_source: bool = Field(
        default=True,
        description="Stop traversal when a source document is reached",
    )


class ProvenanceLink(BaseModel):
    node_type: str = Field(description="claim | evidence | tool_result | source")
    node_id: str
    node_content: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    chain_index: int = Field(description="Position in chain, 0 = claim, N = source")


class ClaimChain(BaseModel):
    claim_id: str
    chain: List[ProvenanceLink]
    chain_length: int
    is_complete: bool = Field(description="True if chain reaches a source node")
    broken_at: Optional[int] = Field(default=None, description="Index where chain breaks")


class ClaimTraceOutput(BaseModel):
    chains: List[ClaimChain]
    trace_time_ms: float


# ---------------------------------------------------------------------------
# 5. source_fetch  — Retrieve original source documents
# ---------------------------------------------------------------------------

class SourceFetchInput(BaseModel):
    source_id: str
    retrieval_type: str = Field(
        description="corpus | url | file",
    )
    offset: int = Field(default=0, ge=0)
    length: int = Field(default=4000, ge=1, le=100000)
    include_metadata: bool = Field(default=True)


class SourceContent(BaseModel):
    source_id: str
    content: str
    total_length: int
    content_type: str = Field(description="text/plain | application/pdf | …")
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SourceFetchOutput(BaseModel):
    source: Optional[SourceContent] = None
    fetch_time_ms: float
    retrieval_method: str = Field(description="local_corpus | http | filesystem")


# ---------------------------------------------------------------------------
# 6. contradiction_check  — Detect logical conflicts between claims
# ---------------------------------------------------------------------------

class ContradictionLevel(str, Enum):
    NONE = "none"
    WEAK = "weak"        # Possible conflict, needs review
    STRONG = "strong"    # Clear semantic contradiction
    DIRECT = "direct"    # Explicit logical negation


class ContradictionCheckInput(BaseModel):
    claim_ids: List[str] = Field(
        min_length=2,
        description="Claims to compare for conflicts",
    )
    check_method: str = Field(
        default="llm",
        description="llm | rule_based | both",
    )
    model_alias: Optional[str] = Field(
        default=None,
        description="Model to use for LLM-based checking",
    )
    include_explanation: bool = Field(default=True)


class ClaimPairContradiction(BaseModel):
    claim_a_id: str
    claim_b_id: str
    level: ContradictionLevel
    explanation: Optional[str] = None
    confidence: float = Field(ge=0.0, le=1.0)


class ContradictionCheckOutput(BaseModel):
    contradictions: List[ClaimPairContradiction]
    has_any_contradiction: bool
    check_time_ms: float
    checked_pairs: int


# ---------------------------------------------------------------------------
# 7. model_call  — Route LLM requests through the model router
# ---------------------------------------------------------------------------

class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class LLMMessage(BaseModel):
    role: MessageRole
    content: str


class ModelCallInput(BaseModel):
    messages: List[LLMMessage] = Field(min_length=1)
    task_class: Optional[str] = Field(
        default=None,
        description="ORACLE task class for routing (reasoning, extraction, etc.)",
    )
    model_alias: Optional[str] = Field(
        default=None,
        description="Pin to a specific model alias; None = route by task_class",
    )
    max_tokens: int = Field(default=4096, ge=1, le=128000)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    stream: bool = Field(default=False)
    timeout_seconds: float = Field(default=120.0, gt=0)
    structured_output_schema: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional JSON schema for structured output",
    )


class ModelChoice(BaseModel):
    index: int
    message: LLMMessage
    finish_reason: str
    logprobs: Optional[Dict[str, Any]] = None


class ModelUsage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class ModelCallOutput(BaseModel):
    choices: List[ModelChoice]
    usage: Optional[ModelUsage] = None
    model_used: str = Field(description="Actual model that responded")
    fallback_chain: List[str] = Field(default_factory=list)
    call_time_ms: float


# ---------------------------------------------------------------------------
# 8. report_note  — Append structured notes to investigation report
# ---------------------------------------------------------------------------

class NoteType(str, Enum):
    FINDING = "finding"
    HYPOTHESIS = "hypothesis"
    CLAIM = "claim"
    CITATION = "citation"
    METHODOLOGY = "methodology"
    UNCERTAINTY = "uncertainty"
    SUMMARY = "summary"


class ReportNoteInput(BaseModel):
    note_type: NoteType
    title: str
    content: str
    claim_ids: Optional[List[str]] = Field(default=None)
    evidence_ids: Optional[List[str]] = Field(default=None)
    source_ids: Optional[List[str]] = Field(default=None)
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    tags: Optional[List[str]] = Field(default=None)


class ReportNoteOutput(BaseModel):
    note_id: str
    note_type: str
    title: str
    stored: bool
    storage_time_ms: float


# ---------------------------------------------------------------------------
# Registry metadata table
# ---------------------------------------------------------------------------

TOOL_INPUT_SCHEMAS: Dict[str, type[BaseModel]] = {
    "graph_search": GraphSearchInput,
    "vector_search": VectorSearchInput,
    "entity_lookup": EntityLookupInput,
    "claim_trace": ClaimTraceInput,
    "source_fetch": SourceFetchInput,
    "contradiction_check": ContradictionCheckInput,
    "model_call": ModelCallInput,
    "report_note": ReportNoteInput,
}
