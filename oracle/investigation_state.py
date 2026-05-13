"""LangGraph InvestigationState for the ORACLE distributed swarm.

This module defines the core state schema that all swarm nodes
(planner, agent, synthesizer, challenger) read from and write to
during a multi-step investigation. The state is checkpointed per
investigation thread by the PostgreSQL saver from ``oracle.checkpointer``.

Fields
------
plan            : High-level investigation plan (list of step descriptions).
tasks           : Dispatched task records with status and worker assignment.
evidence        : Raw findings/evidence collected from tool executions.
tool_results    : Individual tool call outputs keyed by task_id.
hypotheses      : Working hypotheses with confidence scores.
claims          : Validated claims derived from evidence.
citations       : Source references (corpus IDs, offsets, URLs).
provenance      : Provenance chain linking claims back to evidence to sources.
worker_task_ids : Mapping of worker IDs to their assigned task IDs.
question        : The original user query that triggered the investigation.
status          : Overall investigation lifecycle state.
error           : If the investigation failed, the error description.
checkpointer_ids: IDs referencing graph/vector/provenance checkpoints.

Usage
-----

    from oracle.investigation_state import InvestigationState

    graph = StateGraph(InvestigationState)
    # ... add nodes, edges, compile with PostgreSQL checkpointer ...
"""

from __future__ import annotations

import uuid
import time
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class InvestigationStatus(str, Enum):
    """High-level lifecycle of an investigation."""
    PENDING = "pending"
    PLANNING = "planning"
    RUNNING = "running"
    PAUSED = "paused"
    SYNTHESIZING = "synthesizing"
    CHALLENGING = "challenging"
    COMPLETE = "complete"
    FAILED = "failed"


class TaskStatus(str, Enum):
    """Status of a single dispatched task within an investigation."""
    PENDING = "pending"
    ASSIGNED = "assigned"
    RUNNING = "running"
    COMPLETE = "complete"
    FAILED = "failed"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"


# ---------------------------------------------------------------------------
# Sub-schemas
# ---------------------------------------------------------------------------

@dataclass
class TaskRecord:
    """A single task dispatched to a swarm worker.

    Mirrors the NATS TaskCommandMessage but lives inside the LangGraph
    state so the planner/synthesizer can inspect task progress without
    needing to query the NATS stream.
    """
    task_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    capability: str = ""                 # "extraction", "embedding", …
    action: str = ""                     # what to do
    status: str = TaskStatus.PENDING
    worker_id: Optional[str] = None
    payload: Dict[str, Any] = field(default_factory=dict)
    result: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None
    priority: int = 5                    # 0 lowest, 10 highest
    created_at: float = field(default_factory=time.time)
    updated_at: Optional[float] = None
    timeout_seconds: int = 3600
    correlation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])


@dataclass
class EvidenceRecord:
    """A single piece of evidence collected during investigation."""
    evidence_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    task_id: str = ""                    # which task produced this
    content: str = ""                    # the raw or summarized evidence
    source_id: str = ""                  # corpus doc ID, URL, etc.
    confidence: float = 0.5              # initial confidence [0, 1]
    metadata: Dict[str, Any] = field(default_factory=dict)
    collected_at: float = field(default_factory=time.time)


@dataclass
class Hypothesis:
    """A working hypothesis the investigation is testing."""
    hypothesis_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    statement: str = ""                  # natural-language hypothesis
    confidence: float = 0.5              # current belief [0, 1]
    supporting_evidence: List[str] = field(default_factory=list)   # evidence_ids
    contradicting_evidence: List[str] = field(default_factory=list)
    status: str = "proposed"             # proposed | supported | refuted | confirmed


@dataclass
class Claim:
    """A validated claim derived from evidence and hypotheses."""
    claim_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    statement: str = ""
    confidence: float = 0.0
    evidence_ids: List[str] = field(default_factory=list)
    hypothesis_ids: List[str] = field(default_factory=list)
    provenance_chain: List[str] = field(default_factory=list)    # IDs tracing back to source
    status: str = "draft"                # draft | validated | rejected


@dataclass
class Citation:
    """A reference to a source in the corpus."""
    citation_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    source_id: str = ""                  # corpus document or URL
    title: str = ""
    location: Dict[str, Any] = field(default_factory=dict)  # {page, section, offset, …}
    quote: str = ""
    retrieved_at: float = field(default_factory=time.time)


@dataclass
class ProvenanceRef:
    """A single link in the provenance chain.

    Connects a claim to the evidence, which connects to a tool result,
    which connects to a source document — full auditability.
    """
    provenance_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    node_type: str = ""                  # "claim", "evidence", "tool_result", "source"
    node_id: str = ""
    parent_id: Optional[str] = None       # upstream provenance node
    graph_id: Optional[str] = None        # Neo4j graph entity/edge ID
    vector_id: Optional[str] = None       # Qdrant vector point ID
    metadata: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Top-level InvestigationState (TypedDict-style dataclass for LangGraph)
# ---------------------------------------------------------------------------

@dataclass
class InvestigationState:
    """Typed state for the ORACLE investigation LangGraph.

    Every node in the graph reads from and writes to an instance of this
    state. The PostgreSQL checkpointer serialises the dict representation
    for durable pause/resume across investigations.
    """

    # --- Input / control ---
    question: str = ""
    status: str = InvestigationStatus.PENDING
    error: Optional[str] = None

    # --- Planning ---
    plan: List[str] = field(default_factory=list)

    # --- Task dispatch ---
    tasks: List[Dict[str, Any]] = field(default_factory=list)

    # --- Evidence & results ---
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    tool_results: Dict[str, Any] = field(default_factory=dict)      # task_id → result

    # --- Reasoning ---
    hypotheses: List[Dict[str, Any]] = field(default_factory=list)
    claims: List[Dict[str, Any]] = field(default_factory=list)
    citations: List[Dict[str, Any]] = field(default_factory=list)

    # --- Provenance ---
    provenance: List[Dict[str, Any]] = field(default_factory=list)

    # --- Worker tracking ---
    worker_task_ids: Dict[str, List[str]] = field(default_factory=dict)  # worker_id → [task_id, …]

    # --- Infrastructure references ---
    checkpointer_ids: Dict[str, Optional[str]] = field(default_factory=lambda: {
        "graph_id": None,       # Neo4j graph snapshot ID
        "vector_id": None,      # Qdrant collection/point reference
        "provenance_id": None,  # provenance chain snapshot
    })

    # --- Investigation metadata ---
    investigation_id: str = ""
    thread_id: str = ""         # LangGraph thread_id (deterministic via thread_id_for)
    started_at: float = 0.0
    updated_at: float = 0.0

    # ------------------------------------------------------------------
    # Helpers (operate on the dataclass, return new dicts for LangGraph
    # partial-update semantics).
    # ------------------------------------------------------------------

    def add_task(self, **kwargs) -> Dict[str, Any]:
        """Create a TaskRecord, append it, return a partial-update dict."""
        rec = TaskRecord(**kwargs)
        return {"tasks": [asdict(rec)]}

    def add_evidence(self, **kwargs) -> Dict[str, Any]:
        rec = EvidenceRecord(**kwargs)
        return {"evidence": [asdict(rec)]}

    def add_hypothesis(self, **kwargs) -> Dict[str, Any]:
        h = Hypothesis(**kwargs)
        return {"hypotheses": [asdict(h)]}

    def add_claim(self, **kwargs) -> Dict[str, Any]:
        c = Claim(**kwargs)
        return {"claims": [asdict(c)]}

    def add_citation(self, **kwargs) -> Dict[str, Any]:
        ct = Citation(**kwargs)
        return {"citations": [asdict(ct)]}

    def add_provenance(self, **kwargs) -> Dict[str, Any]:
        p = ProvenanceRef(**kwargs)
        return {"provenance": [asdict(p)]}

    def assign_worker(self, worker_id: str, task_ids: List[str]) -> Dict[str, Any]:
        return {"worker_task_ids": {worker_id: task_ids}}

    def set_tool_result(self, task_id: str, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"tool_results": {task_id: result}}

    def set_status(self, status: str, **extra) -> Dict[str, Any]:
        update: Dict[str, Any] = {"status": status, "updated_at": time.time()}
        update.update(extra)
        return update

    def set_error(self, error: str) -> Dict[str, Any]:
        return self.set_status(InvestigationStatus.FAILED, error=error)

    def set_checkpointer_refs(
        self,
        graph_id: Optional[str] = None,
        vector_id: Optional[str] = None,
        provenance_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        refs = dict(self.checkpointer_ids)
        if graph_id is not None:
            refs["graph_id"] = graph_id
        if vector_id is not None:
            refs["vector_id"] = vector_id
        if provenance_id is not None:
            refs["provenance_id"] = provenance_id
        return {"checkpointer_ids": refs}
