"""Report generation engine for ORACLE investigations.

Builds structured, cited reports from InvestigationState, linking every
claim back to evidence, citations, and provenance chains.

Architecture
------------
ReportData                — Immutable report snapshot with all sections
ReportEngine              — Builds ReportData from InvestigationState
ConfidenceCalculator       — Derives claim confidence from evidence chain
"""
from __future__ import annotations

import uuid
import time
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

from oracle.investigation_state import InvestigationState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------

class ReportSection(str, Enum):
    EXECUTIVE_SUMMARY = "executive_summary"
    METHODOLOGY = "methodology"
    CLAIMS = "claims"
    EVIDENCE = "evidence"
    CONTRADICTIONS = "contradictions"
    HYPOTHESES = "hypotheses"
    PROVENANCE = "provenance"
    APPENDIX = "appendix"


class ConfidenceLevel(str, Enum):
    VERY_LOW = "very_low"       # 0.0 - 0.2
    LOW = "low"                 # 0.2 - 0.4
    MEDIUM = "medium"           # 0.4 - 0.6
    HIGH = "high"               # 0.6 - 0.8
    VERY_HIGH = "very_high"     # 0.8 - 1.0

    @classmethod
    def from_score(cls, score: float) -> "ConfidenceLevel":
        if score < 0.2:
            return cls.VERY_LOW
        if score < 0.4:
            return cls.LOW
        if score < 0.6:
            return cls.MEDIUM
        if score < 0.8:
            return cls.HIGH
        return cls.VERY_HIGH


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------

@dataclass
class CitationRef:
    """A resolved citation with source details."""
    citation_id: str
    source_id: str
    title: str
    location: Dict[str, Any] = field(default_factory=dict)
    quote: str = ""


@dataclass
class EvidenceBlock:
    """A resolved证据 block with full context."""
    evidence_id: str
    content: str
    source_id: str
    confidence: float
    supporting: bool = True  # True if supporting the claim, False if refuting
    citations: List[CitationRef] = field(default_factory=list)


@dataclass
class ClaimData:
    """A report-ready claim with full provenance."""
    claim_id: str
    statement: str
    confidence: float
    confidence_level: str
    evidence: List[EvidenceBlock] = field(default_factory=list)
    citations: List[CitationRef] = field(default_factory=list)
    contradictions: List[Dict[str, Any]] = field(default_factory=list)
    provenance_chain: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "draft"
    hypothesis_ids: List[str] = field(default_factory=list)


@dataclass
class ContradictionData:
    """Report-ready contradiction with resolution context."""
    contradiction_id: str
    description: str
    severity: str
    status: str  # detected, reviewed, resolved, dismissed
    hypothesis_ids: List[str] = field(default_factory=list)
    claim_ids: List[str] = field(default_factory=list)
    resolution: str = ""
    detection_method: str = ""


@dataclass
class HypothesisData:
    """Report-ready hypothesis with evidence links."""
    hypothesis_id: str
    statement: str
    confidence: float
    status: str
    supporting_evidence_ids: List[str] = field(default_factory=list)
    contradicting_evidence_ids: List[str] = field(default_factory=list)
    contradiction_ids: List[str] = field(default_factory=list)
    created_by: str = ""
    reasoning: str = ""


@dataclass
class ReportMetadata:
    """Report generation metadata."""
    report_id: str = ""
    investigation_id: str = ""
    thread_id: str = ""
    generated_at: float = 0.0
    question: str = ""
    status: str = ""
    total_claims: int = 0
    total_evidence: int = 0
    total_citations: int = 0
    total_contradictions: int = 0
    active_contradictions: int = 0
    elapsed_ms: float = 0.0


@dataclass
class ReportData:
    """Complete report data structure for all exporters."""
    metadata: ReportMetadata
    summary: str = ""
    methodology: str = ""
    claims: List[ClaimData] = field(default_factory=list)
    contradictions: List[ContradictionData] = field(default_factory=list)
    hypotheses: List[HypothesisData] = field(default_factory=list)
    all_evidence: List[EvidenceBlock] = field(default_factory=list)
    all_citations: List[CitationRef] = field(default_factory=list)
    appendices: Dict[str, str] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Confidence calculation
# ---------------------------------------------------------------------------

class ConfidenceCalculator:
    """Derives claim confidence from evidence chains.

    Uses multiplicative combination of:
    - Base claim confidence
    - Evidence confidence (averaged)
    - Contradiction penalty (severity-based decay)
    - Provenance depth bonus
    """

    @staticmethod
    def calculate(
        base_confidence: float,
        evidence_confidences: List[float],
        contradiction_severities: List[str],
        provenance_depth: int,
    ) -> float:
        if not evidence_confidences and base_confidence > 0:
            return base_confidence
        if not evidence_confidences:
            return 0.0

        # Average evidence confidence, weighted by count
        avg_evidence = sum(evidence_confidences) / len(evidence_confidences)
        # Blend: 40% base, 60% evidence
        blended = 0.4 * base_confidence + 0.6 * avg_evidence

        # Contradiction penalty (multiplicative decay)
        severity_penalties = {"low": 0.9, "medium": 0.75, "high": 0.5, "critical": 0.25}
        for sev in contradiction_severities:
            blended *= severity_penalties.get(sev, 0.9)

        # Provenance depth bonus (caps at +10%)
        depth_bonus = min(0.1, provenance_depth * 0.02)
        blended = min(1.0, blended + depth_bonus)

        return round(max(0.0, blended), 4)


# ---------------------------------------------------------------------------
# Report engine
# ---------------------------------------------------------------------------

class ReportEngine:
    """Builds ReportData from InvestigationState.

    Resolves all ID references into full objects, calculates
    confidence scores, and links contradictions to claims.
    """

    def __init__(self, engine=None):
        self._confidence_calc = ConfidenceCalculator()

    def build(self, state: InvestigationState) -> ReportData:
        """Build a complete ReportData from InvestigationState."""
        start = time.monotonic()

        # Build lookup indices (skip entries with missing IDs)
        evidence_by_id: Dict[str, Dict] = {
            e["evidence_id"]: e for e in state.evidence if e.get("evidence_id")
        }
        citation_by_id: Dict[str, Dict] = {
            c["citation_id"]: c for c in state.citations if c.get("citation_id")
        }
        hypothesis_by_id: Dict[str, Dict] = {
            h["hypothesis_id"]: h for h in state.hypotheses if h.get("hypothesis_id")
        }
        provenance_by_id: Dict[str, Dict] = {
            p["provenance_id"]: p for p in state.provenance if p.get("provenance_id")
        }
        contradiction_by_id: Dict[str, Dict] = {
            c["contradiction_id"]: c for c in state.contradictions if c.get("contradiction_id")
        }

        # Resolve claims
        resolved_claims = []
        for claim in state.claims:
            if claim.get("status") == "rejected":
                continue
            resolved = self._resolve_claim(claim, evidence_by_id, citation_by_id,
                                         contradiction_by_id, hypothesis_by_id,
                                         provenance_by_id)
            resolved_claims.append(resolved)

        # Resolve contradictions
        resolved_contradictions = []
        for c in state.contradictions:
            resolved_contradictions.append(self._resolve_contradiction(c))

        # Resolve hypotheses (only non-merged)
        resolved_hypotheses = []
        for h in state.hypotheses:
            if h.get("status") == "merged":
                continue
            resolved_hypotheses.append(self._resolve_hypothesis(h))

        # Build citation and evidence indices for appendix
        all_citations: List[CitationRef] = []
        for cid, cdata in citation_by_id.items():
            all_citations.append(CitationRef(
                citation_id=cid,
                source_id=str(cdata.get("source_id", "")),
                title=str(cdata.get("title", "")),
                location=cdata.get("location", {}),
                quote=str(cdata.get("quote", "")),
            ))

        all_evidence: List[EvidenceBlock] = []
        for eid, edata in evidence_by_id.items():
            source_id_val = edata.get("source_id", "")
            citing = citation_by_id.get(source_id_val, {})
            all_evidence.append(EvidenceBlock(
                evidence_id=eid,
                content=str(edata.get("content", "")),
                source_id=str(source_id_val),
                confidence=float(edata.get("confidence", 0.5)),
                supporting=True,
                citations=[CitationRef(
                    citation_id=str(citing.get("citation_id", f"[{source_id_val}]")),
                    source_id=str(source_id_val),
                    title=str(citing.get("title", source_id_val)),
                    location=citing.get("location", {}),
                )] if citing else [],
            ))

        # Generate executive summary
        summary = self._executive_summary(state, resolved_claims, resolved_contradictions)
        methodology = self._methodology(state)

        elapsed = (time.monotonic() - start) * 1000
        active_contradictions = sum(1 for c in resolved_contradictions if c.status in ("detected", "reviewed"))

        metadata = ReportMetadata(
            report_id=uuid.uuid4().hex[:16],
            investigation_id=getattr(state, "investigation_id", ""),
            thread_id=getattr(state, "thread_id", ""),
            generated_at=time.time(),
            question=getattr(state, "question", ""),
            status=getattr(state, "status", "unknown"),
            total_claims=len(resolved_claims),
            total_evidence=len(all_evidence),
            total_citations=len(all_citations),
            total_contradictions=len(resolved_contradictions),
            active_contradictions=active_contradictions,
            elapsed_ms=elapsed,
        )

        logger.info(
            "report_built claims=%d evidence=%d contradictions=%d elapsed=%.0fms",
            metadata.total_claims, metadata.total_evidence,
            metadata.total_contradictions, elapsed,
        )

        return ReportData(
            metadata=metadata,
            summary=summary,
            methodology=methodology,
            claims=resolved_claims,
            contradictions=resolved_contradictions,
            hypotheses=resolved_hypotheses,
            all_evidence=all_evidence,
            all_citations=all_citations,
        )

    def _resolve_claim(
        self,
        claim: Dict[str, Any],
        evidence_by_id: Dict[str, Dict],
        citation_by_id: Dict[str, Dict],
        contradiction_by_id: Dict[str, Dict],
        hypothesis_by_id: Dict[str, Dict],
        provenance_by_id: Dict[str, Dict],
    ) -> ClaimData:
        """Resolve a claim dict into full ClaimData with linked objects."""
        claim_id = claim.get("claim_id", "")
        evidence_ids = claim.get("evidence_ids", [])
        prov_chain_ids = claim.get("provenance_chain", [])
        hypothesis_ids = claim.get("hypothesis_ids", [])

        # Resolve evidence
        resolved_evidence = []
        for eid in evidence_ids:
            edata = evidence_by_id.get(eid)
            if not edata:
                continue
            citing = citation_by_id.get(edata.get("source_id", ""), {})
            resolved_evidence.append(EvidenceBlock(
                evidence_id=eid,
                content=edata.get("content", ""),
                source_id=edata.get("source_id", ""),
                confidence=edata.get("confidence", 0.5),
                supporting=True,
                citations=[CitationRef(
                    citation_id=citing.get("citation_id", f"[{edata.get('source_id', '')}]"),
                    source_id=edata.get("source_id", ""),
                    title=citing.get("title", edata.get("source_id", "")),
                    location=citing.get("location", {}),
                )] if citing else [],
            ))

        # Resolve citations directly on claim
        resolved_citations = []
        for pid in prov_chain_ids:
            pdata = provenance_by_id.get(pid)
            if not pdata:
                continue
            # Citations come from the evidence source_ids
            source_id = pdata.get("node_id", "")
            citing = citation_by_id.get(source_id, {})
            if citing:
                resolved_citations.append(CitationRef(
                    citation_id=citing.get("citation_id", source_id),
                    source_id=source_id,
                    title=citing.get("title", source_id),
                    location=citing.get("location", {}),
                    quote=citing.get("quote", ""),
                ))

        # Find related contradictions
        related_contradictions = []
        for cid, cdata in contradiction_by_id.items():
            if claim_id in cdata.get("claim_ids", []):
                for hid in cdata.get("hypothesis_ids", []):
                    if hid in hypothesis_ids:
                        related_contradictions.append({
                            "contradiction_id": cid,
                            "description": cdata.get("description", ""),
                            "severity": cdata.get("severity", "medium"),
                        })
                        break

        # Build provenance chain
        prov_chain = []
        for pid in prov_chain_ids:
            pdata = provenance_by_id.get(pid)
            if pdata:
                prov_chain.append({
                    "provenance_id": pid,
                    "node_type": pdata.get("node_type", ""),
                    "node_id": pdata.get("node_id", ""),
                    "parent_id": pdata.get("parent_id", ""),
                    "graph_id": pdata.get("graph_id", ""),
                    "vector_id": pdata.get("vector_id", ""),
                })

        # Calculate confidence
        ev_confs = [e.confidence for e in resolved_evidence]
        contra_sevs = [c["severity"] for c in related_contradictions]
        final_confidence = self._confidence_calc.calculate(
            base_confidence=claim.get("confidence", 0.5),
            evidence_confidences=ev_confs,
            contradiction_severities=contra_sevs,
            provenance_depth=len(prov_chain),
        )

        return ClaimData(
            claim_id=claim_id,
            statement=claim.get("statement", ""),
            confidence=final_confidence,
            confidence_level=ConfidenceLevel.from_score(final_confidence).value,
            evidence=resolved_evidence,
            citations=resolved_citations,
            contradictions=related_contradictions,
            provenance_chain=prov_chain,
            status=claim.get("status", "draft"),
            hypothesis_ids=hypothesis_ids,
        )

    def _resolve_contradiction(self, c: Dict[str, Any]) -> ContradictionData:
        return ContradictionData(
            contradiction_id=c.get("contradiction_id", ""),
            description=c.get("description", ""),
            severity=c.get("severity", "medium"),
            status=c.get("status", "detected"),
            hypothesis_ids=c.get("hypothesis_ids", []),
            claim_ids=c.get("claim_ids", []),
            resolution=c.get("resolution", ""),
            detection_method=c.get("detection_method", ""),
        )

    def _resolve_hypothesis(self, h: Dict[str, Any]) -> HypothesisData:
        return HypothesisData(
            hypothesis_id=h.get("hypothesis_id", ""),
            statement=h.get("statement", ""),
            confidence=h.get("confidence", 0.5),
            status=h.get("status", "proposed"),
            supporting_evidence_ids=h.get("supporting_evidence", []),
            contradicting_evidence_ids=h.get("contradicting_evidence", []),
            contradiction_ids=h.get("contradiction_ids", []),
            created_by=h.get("created_by", ""),
            reasoning=h.get("reasoning", ""),
        )

    @staticmethod
    def _executive_summary(
        state: InvestigationState,
        claims: List[ClaimData],
        contradictions: List[ContradictionData],
    ) -> str:
        """Generate an executive summary from the investigation state."""
        lines = []
        question = getattr(state, "question", "")
        status = getattr(state, "status", "unknown")

        if question:
            lines.append(f"This report addresses the following question: \"{question}\"")
        lines.append(f"Investigation status: {status}.")

        num_claims = len(claims)
        high_conf_claims = sum(1 for c in claims if c.confidence >= 0.7)
        active_contras = sum(1 for c in contradictions if c.status in ("detected", "reviewed"))

        lines.append(f"{num_claims} claims derived from investigation, {high_conf_claims} with high confidence (>= 0.70).")
        if active_contras > 0:
            lines.append(f"{active_contras} active contradictions remain unresolved.")
        else:
            lines.append("No active contradictions detected.")

        return " ".join(lines)

    @staticmethod
    def _methodology(state: InvestigationState) -> str:
        """Describe the methodology section."""
        lines = [
            "This report was generated by the ORACLE distributed investigation system.",
            "Claims are derived from evidence collected by swarm agents during investigation.",
            "Each major claim links back to source chunks through provenance chains.",
            "Confidence scores are calculated using evidence weighting and contradiction penalties.",
        ]

        plan = getattr(state, "plan", [])
        if plan:
            lines.append(f"Investigation plan consisted of {len(plan)} steps.")

        tasks = getattr(state, "tasks", [])
        if tasks:
            completed = sum(1 for t in tasks if t.get("status") == "complete")
            lines.append(f"{completed}/{len(tasks)} investigation tasks completed.")

        return " ".join(lines)
