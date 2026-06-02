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
hypotheses      : Working hypotheses with confidence, lifecycle, and provenance.
contradictions  : Detected logical conflicts between hypotheses/claims.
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
import json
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
    """A working hypothesis the investigation is testing.

    Lifecycle: proposed → supported → confirmed
               proposed → contradicted → rejected
    Confidence is updated as evidence is attached.
    """
    hypothesis_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    statement: str = ""                  # natural-language hypothesis
    confidence: float = 0.5              # current belief [0, 1]
    supporting_evidence: List[str] = field(default_factory=list)   # evidence_ids
    contradicting_evidence: List[str] = field(default_factory=list)
    status: str = "proposed"             # proposed | supported | refuted | confirmed | merged | rejected

    # --- Lifecycle tracking ---
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    rejected_reason: str = ""            # why it was rejected (if applicable)
    merged_into: str = ""                # hypothesis_id this was merged into (if applicable)
    parent_ids: List[str] = field(default_factory=list)  # hypotheses this derives from
    cited_by: List[str] = field(default_factory=list)    # claim_ids that cite this hypothesis
    contradiction_ids: List[str] = field(default_factory=list)  # contradiction_ids involving this hypothesis

    # --- Provenance ---
    created_by: str = ""                 # worker_id or agent name that proposed this
    reasoning: str = ""                  # justification for proposing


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
# Contradiction management
# ---------------------------------------------------------------------------

@dataclass
class ContradictionRecord:
    """A detected contradiction between two or more hypotheses/claims.

    Each contradiction links at least two statements that are logically
    incompatible, with severity, detection method, and resolution tracking.
    Represented in state AND written to the Neo4j graph for provenance.
    """
    contradiction_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    hypothesis_ids: List[str] = field(default_factory=list)   # involved hypothesis_ids
    claim_ids: List[str] = field(default_factory=list)        # involved claim_ids
    description: str = ""                 # why these are contradictory
    severity: str = "medium"              # low | medium | high | critical
    detection_method: str = ""            # "rule_based", "llm_review", "statistical", "manual"
    status: str = "detected"              # detected | reviewed | resolved | dismissed
    resolution: str = ""                  # how it was resolved (if applicable)
    resolved_by: str = ""                 # worker_id or agent that resolved it
    created_at: float = field(default_factory=time.time)
    resolved_at: Optional[float] = None
    graph_node_id: Optional[str] = None   # Neo4j node ID for graph provenance
    supporting_tool_result: Optional[str] = None  # tool result ID that triggered this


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
    plan_steps: List[Dict[str, Any]] = field(default_factory=list)  # Structured plan with tool specs

    # --- Task dispatch ---
    tasks: List[Dict[str, Any]] = field(default_factory=list)

    # --- Evidence & results ---
    evidence: List[Dict[str, Any]] = field(default_factory=list)
    tool_results: Dict[str, Any] = field(default_factory=dict)      # task_id → result

    # --- Reasoning ---
    hypotheses: List[Dict[str, Any]] = field(default_factory=list)
    claims: List[Dict[str, Any]] = field(default_factory=list)
    contradictions: List[Dict[str, Any]] = field(default_factory=list)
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

    # --- Dynamic investigation loop control ---
    iteration_count: int = 0
    max_iterations: int = 3
    evidence_coverage: float = 0.0
    evidence_gaps: List[str] = field(default_factory=list)
    next_node: str = ""

    # --- Report output ---
    report_data: Optional[Dict[str, Any]] = None
    report_summary: str = ""
    completed_at: Optional[float] = None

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

    def add_contradiction(self, **kwargs) -> Dict[str, Any]:
        """Create a ContradictionRecord and return partial-update dict."""
        cr = ContradictionRecord(**kwargs)
        return {"contradictions": [asdict(cr)]}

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

    # ------------------------------------------------------------------
    # Hypothesis lifecycle helpers
    # ------------------------------------------------------------------

    def _find_hypothesis(self, hypothesis_id: str) -> Optional[Dict[str, Any]]:
        """Locate a hypothesis by ID in the state list."""
        for h in self.hypotheses:
            if h.get("hypothesis_id") == hypothesis_id:
                return h
        return None

    def update_hypothesis_confidence(self, hypothesis_id: str, confidence: float) -> Dict[str, Any]:
        """Update the confidence of a hypothesis and its timestamp.

        Returns a partial-update dict. Confidence must be [0, 1].
        Raises ValueError if hypothesis not found or confidence out of range.
        """
        if not 0.0 <= confidence <= 1.0:
            raise ValueError(f"confidence must be [0, 1], got {confidence}")
        h = self._find_hypothesis(hypothesis_id)
        if h is None:
            raise ValueError(f"Hypothesis {hypothesis_id} not found")
        h["confidence"] = confidence
        h["updated_at"] = time.time()
        return {"hypotheses": self.hypotheses}

    def update_hypothesis_status(self, hypothesis_id: str, status: str, reason: str = "") -> Dict[str, Any]:
        """Transition a hypothesis to a new status.

        Valid statuses: proposed, supported, refuted, confirmed, merged, rejected.
        For 'rejected' status, a reason is required.
        For 'merged' status, set merged_into separately via merge_hypothesis.
        """
        valid = {"proposed", "supported", "refuted", "confirmed", "merged", "rejected"}
        if status not in valid:
            raise ValueError(f"Invalid status '{status}'. Must be one of {valid}")
        h = self._find_hypothesis(hypothesis_id)
        if h is None:
            raise ValueError(f"Hypothesis {hypothesis_id} not found")
        if status == "rejected" and not reason:
            raise ValueError("A reason is required to reject a hypothesis")
        h["status"] = status
        h["updated_at"] = time.time()
        if status == "rejected":
            h["rejected_reason"] = reason
            h["confidence"] = 0.0
        return {"hypotheses": self.hypotheses}

    def add_supporting_evidence(self, hypothesis_id: str, evidence_id: str) -> Dict[str, Any]:
        """Attach an evidence ID as supporting a hypothesis.

        Increases confidence slightly for each supporting piece.
        """
        h = self._find_hypothesis(hypothesis_id)
        if h is None:
            raise ValueError(f"Hypothesis {hypothesis_id} not found")
        if evidence_id not in h.get("supporting_evidence", []):
            h.setdefault("supporting_evidence", []).append(evidence_id)
            # Confidence boost proportional to new evidence
            current = h.get("confidence", 0.5)
            h["confidence"] = min(1.0, current + (1.0 - current) * 0.1)
            if current >= 0.8 and h.get("status") == "proposed":
                h["status"] = "supported"
            elif current >= 0.95 and h.get("status") == "supported":
                h["status"] = "confirmed"
            h["updated_at"] = time.time()
        return {"hypotheses": self.hypotheses}

    def add_contradicting_evidence(self, hypothesis_id: str, evidence_id: str) -> Dict[str, Any]:
        """Attach an evidence ID as contradicting a hypothesis.

        Decreases confidence for each contradicting piece.
        """
        h = self._find_hypothesis(hypothesis_id)
        if h is None:
            raise ValueError(f"Hypothesis {hypothesis_id} not found")
        if evidence_id not in h.get("contradicting_evidence", []):
            h.setdefault("contradicting_evidence", []).append(evidence_id)
            current = h.get("confidence", 0.5)
            h["confidence"] = max(0.0, current - current * 0.15)
            if h.get("confidence", 1.0) < 0.2 and h.get("status") != "rejected":
                h["status"] = "refuted"
            h["updated_at"] = time.time()
        return {"hypotheses": self.hypotheses}

    def cite_hypothesis(self, hypothesis_id: str, claim_id: str) -> Dict[str, Any]:
        """Record that a claim cites a hypothesis."""
        h = self._find_hypothesis(hypothesis_id)
        if h is None:
            raise ValueError(f"Hypothesis {hypothesis_id} not found")
        if claim_id not in h.get("cited_by", []):
            h.setdefault("cited_by", []).append(claim_id)
            h["updated_at"] = time.time()
        return {"hypotheses": self.hypotheses}

    def merge_hypotheses(self, source_id: str, target_id: str, reason: str = "") -> Dict[str, Any]:
        """Merge source hypothesis into target.

        The source is marked as 'merged', its evidence lists are combined
        into the target, and its confidence is zeroed. The target's
        confidence is averaged with the source's prior confidence weighted
        by evidence count.
        """
        src = self._find_hypothesis(source_id)
        tgt = self._find_hypothesis(target_id)
        if src is None:
            raise ValueError(f"Source hypothesis {source_id} not found")
        if tgt is None:
            raise ValueError(f"Target hypothesis {target_id} not found")

        # Mark source as merged
        src["status"] = "merged"
        src["merged_into"] = target_id
        src["updated_at"] = time.time()

        # Combine evidence into target
        for eid in src.get("supporting_evidence", []):
            if eid not in tgt.get("supporting_evidence", []):
                tgt.setdefault("supporting_evidence", []).append(eid)
        for eid in src.get("contradicting_evidence", []):
            if eid not in tgt.get("contradicting_evidence", []):
                tgt.setdefault("contradicting_evidence", []).append(eid)
        for cid in src.get("cited_by", []):
            if cid not in tgt.get("cited_by", []):
                tgt.setdefault("cited_by", []).append(cid)
        for cid in src.get("contradiction_ids", []):
            if cid not in tgt.get("contradiction_ids", []):
                tgt.setdefault("contradiction_ids", []).append(cid)

        # Weighted confidence average
        n_src = len(src.get("supporting_evidence", []))
        n_tgt = len(tgt.get("supporting_evidence", []))
        total = n_src + n_tgt
        if total > 0:
            w_src = n_src / total if n_src > 0 else 0.01
            w_tgt = n_tgt / total if n_tgt > 0 else 0.01
            new_conf = (w_src * src.get("confidence", 0.5) + w_tgt * tgt.get("confidence", 0.5))
            tgt["confidence"] = min(1.0, new_conf)

        tgt["updated_at"] = time.time()
        tgt.setdefault("parent_ids", []).append(source_id)
        return {"hypotheses": self.hypotheses}

    # ------------------------------------------------------------------
    # Contradiction lifecycle helpers
    # ------------------------------------------------------------------

    def _find_contradiction(self, contradiction_id: str) -> Optional[Dict[str, Any]]:
        """Locate a contradiction by ID."""
        for c in self.contradictions:
            if c.get("contradiction_id") == contradiction_id:
                return c
        return None

    def resolve_contradiction(
        self,
        contradiction_id: str,
        resolution: str,
        resolved_by: str = "",
    ) -> Dict[str, Any]:
        """Mark a contradiction as resolved with a description."""
        c = self._find_contradiction(contradiction_id)
        if c is None:
            raise ValueError(f"Contradiction {contradiction_id} not found")
        c["status"] = "resolved"
        c["resolution"] = resolution
        c["resolved_by"] = resolved_by
        c["resolved_at"] = time.time()
        return {"contradictions": self.contradictions}

    def dismiss_contradiction(self, contradiction_id: str, reason: str = "") -> Dict[str, Any]:
        """Dismiss a contradiction as not actually contradictory."""
        c = self._find_contradiction(contradiction_id)
        if c is None:
            raise ValueError(f"Contradiction {contradiction_id} not found")
        c["status"] = "dismissed"
        c["resolution"] = reason
        c["resolved_at"] = time.time()
        return {"contradictions": self.contradictions}

    def get_active_contradictions(self) -> List[Dict[str, Any]]:
        """Return contradictions that are still detected or under review."""
        return [
            c for c in self.contradictions
            if c.get("status") in ("detected", "reviewed")
        ]

    def detect_contradictions(self) -> Dict[str, List[Dict[str, Any]]]:
        """Scan hypotheses for mutually contradictory confidence patterns.

        Creates ContradictionRecord entries for any pair of hypotheses
        where both have confidence above 0.5 and one is a semantic
        negation of the other (detected via keyword patterns in the statement).
        This is a simple rule-based heuristic;
        production would use LLM-based comparison.
        """
        new: List[Dict[str, Any]] = []
        hyps = [h for h in self.hypotheses if h.get("status", "proposed") not in ("rejected", "merged")]

        negation_markers = [
            "not ", "is false", "does not", "never", "no ",
            "contrary", "opposite", "incorrect", "refutes",
            "debunks", "disproves", "invalidates", "impossible",
        ]

        for i, hi in enumerate(hyps):
            for j, hj in enumerate(hyps):
                if i >= j:
                    continue
                if hi["confidence"] < 0.5 or hj["confidence"] < 0.5:
                    continue
                # Check if one statement negates the other
                stmt_i = hi.get("statement", "").lower()
                stmt_j = hj.get("statement", "").lower()
                # Direct keyword negations
                has_neg_i = any(m in stmt_i for m in negation_markers)
                has_neg_j = any(m in stmt_j for m in negation_markers)
                # Substring overlap: one is the other with "not " removed
                i_stripped = stmt_i.replace("not ", "")
                j_stripped = stmt_j.replace("not ", "")
                is_negation = (
                    (has_neg_i and has_neg_j and i_stripped == j_stripped) or
                    (has_neg_i and not has_neg_j and i_stripped == stmt_j) or
                    (has_neg_i and not has_neg_j and stmt_i == j_stripped) or
                    (not has_neg_i and has_neg_j and stmt_i == j_stripped) or
                    (not has_neg_i and has_neg_j and i_stripped == stmt_j)
                )
                if not is_negation:
                    continue

                severity = "high" if hi["confidence"] > 0.8 and hj["confidence"] > 0.8 else "medium"
                cr = ContradictionRecord(
                    hypothesis_ids=[hi["hypothesis_id"], hj["hypothesis_id"]],
                    description=f"Contradiction: '{hi['statement']}' (conf={hi['confidence']:.2f}) "
                                f"vs '{hj['statement']}' (conf={hj['confidence']:.2f})",
                    severity=severity,
                    detection_method="rule_based",
                )
                record = asdict(cr)
                new.append(record)

                # Link contradiction to hypotheses
                cid = record["contradiction_id"]
                hi.setdefault("contradiction_ids", []).append(cid)
                hj.setdefault("contradiction_ids", []).append(cid)

        return {"contradictions": new}
