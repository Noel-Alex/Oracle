"""Persist investigation artifacts to FalkorDB/Neo4j with MERGE-based idempotency.

Writes Claims, Evidence, Hypotheses, Contradictions, and Findings into the
knowledge graph so the investigation graph can query its own state.  All
writes use MERGE — replaying the same event is safe.

Node labels
-----------
- :Investigation — top-level container for an investigation run
- :Claim — asserted fact with confidence and status
- :Evidence — supporting or contradicting evidence for claims
- :Hypothesis — generated hypothesis with supporting/contradicting evidence counts
- :Contradiction — flagged conflict between claims
- :Finding — final synthesised finding for the report

Relationships
-------------
- (:Investigation)-[:CONTAINS]->(:Claim | :Hypothesis | :Finding)
- (:Claim)-[:SUPPORTED_BY | :CONTRADICTED_BY]->(:Evidence)
- (:Hypothesis)-[:EXPLAINS]->(:Claim)
- (:Contradiction)-[:BETWEEN]->(:Claim)
- (:Finding)-[:DERIVED_FROM]->(:Claim | :Evidence)
"""

from __future__ import annotations

import hashlib
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger("oracle.knowledge_graph.investigation_writer")


@dataclass
class InvestigationWriteResult:
    """Result of persisting investigation state to the graph."""
    investigation_id: str
    claims_written: int = 0
    evidence_written: int = 0
    hypotheses_written: int = 0
    contradictions_written: int = 0
    findings_written: int = 0
    nodes_created: int = 0
    nodes_matched: int = 0
    relationships_created: int = 0
    relationships_matched: int = 0
    elapsed_ms: float = 0.0
    errors: List[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return len(self.errors) == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "investigation_id": self.investigation_id,
            "claims_written": self.claims_written,
            "evidence_written": self.evidence_written,
            "hypotheses_written": self.hypotheses_written,
            "contradictions_written": self.contradictions_written,
            "findings_written": self.findings_written,
            "nodes_created": self.nodes_created,
            "nodes_matched": self.nodes_matched,
            "relationships_created": self.relationships_created,
            "relationships_matched": self.relationships_matched,
            "elapsed_ms": self.elapsed_ms,
            "errors": self.errors,
            "success": self.success,
        }


def _inv_claim_id(investigation_id: str, claim_id: str) -> str:
    raw = f"{investigation_id}||{claim_id}"
    return "clm_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _inv_evidence_id(investigation_id: str, evidence_id: str) -> str:
    raw = f"{investigation_id}||{evidence_id}"
    return "evd_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


def _inv_hypothesis_id(investigation_id: str, hypothesis_id: str) -> str:
    raw = f"{investigation_id}||{hypothesis_id}"
    return "hyp_" + hashlib.sha256(raw.encode()).hexdigest()[:16]


async def write_investigation_graph(
    driver,
    investigation_id: str,
    question: Optional[str] = None,
    claims: Optional[List[Dict[str, Any]]] = None,
    evidence: Optional[List[Dict[str, Any]]] = None,
    hypotheses: Optional[List[Dict[str, Any]]] = None,
    contradictions: Optional[List[Dict[str, Any]]] = None,
    findings: Optional[List[Dict[str, Any]]] = None,
    status: str = "in_progress",
) -> InvestigationWriteResult:
    """Persist investigation state to the knowledge graph.

    All writes are MERGE-based and idempotent.
    """
    start = time.monotonic()
    result = InvestigationWriteResult(investigation_id=investigation_id)

    try:
        await _merge_investigation(driver, investigation_id, question, status)
        if claims:
            result.claims_written = await _merge_claims(driver, investigation_id, claims)
        if evidence:
            result.evidence_written = await _merge_evidence(driver, investigation_id, evidence)
        if hypotheses:
            result.hypotheses_written = await _merge_hypotheses(driver, investigation_id, hypotheses)
        if contradictions:
            result.contradictions_written = await _merge_contradictions(driver, investigation_id, contradictions)
        if claims and evidence:
            rel_stats = await _link_claims_evidence(driver, claims, evidence)
            result.relationships_created += rel_stats.get("created", 0)
            result.relationships_matched += rel_stats.get("matched", 0)
        if hypotheses and claims:
            rel_stats = await _link_hypotheses_claims(driver, hypotheses, claims)
            result.relationships_created += rel_stats.get("created", 0)
            result.relationships_matched += rel_stats.get("matched", 0)
        if findings:
            result.findings_written = await _merge_findings(driver, investigation_id, findings)
    except Exception as exc:
        result.errors.append(str(exc))
        logger.error("investigation_write_error inv_id=%s error=%s", investigation_id, exc)

    result.elapsed_ms = (time.monotonic() - start) * 1000
    logger.info(
        "investigation_written inv_id=%s claims=%d evidence=%d hypotheses=%d "
        "contradictions=%d findings=%d elapsed=%.1fms",
        investigation_id, result.claims_written, result.evidence_written,
        result.hypotheses_written, result.contradictions_written,
        result.findings_written, result.elapsed_ms,
    )
    return result


async def _merge_investigation(driver, investigation_id: str, question: Optional[str], status: str) -> None:
    query = """
    MERGE (inv:Investigation {investigation_id: $investigation_id})
    ON CREATE SET inv.created_at = timestamp(),
                  inv.question = $question,
                  inv.status = $status
    ON MATCH SET inv.status = $status,
                 inv.question = coalesce($question, inv.question),
                 inv.updated_at = timestamp()
    """
    await driver.run_query(query, {
        "investigation_id": investigation_id,
        "question": question or "",
        "status": status,
    })


async def _merge_claims(driver, investigation_id: str, claims: List[Dict[str, Any]]) -> int:
    batch = []
    for c in claims:
        batch.append({
            "claim_id": c.get("claim_id", ""),
            "investigation_id": investigation_id,
            "statement": c.get("statement", c.get("content", "")),
            "confidence": c.get("confidence", 0.5),
            "status": c.get("status", "draft"),
            "source": c.get("source", ""),
        })
    query = """
    UNWIND $batch AS item
    MERGE (c:Claim {claim_id: item.claim_id})
    ON CREATE SET c.investigation_id = item.investigation_id,
                  c.statement = item.statement,
                  c.confidence = item.confidence,
                  c.status = item.status,
                  c.source = item.source,
                  c.created_at = timestamp()
    ON MATCH SET c.confidence = item.confidence,
                 c.status = item.status,
                 c.statement = item.statement,
                 c.updated_at = timestamp()
    WITH c, item
    MATCH (inv:Investigation {investigation_id: item.investigation_id})
    MERGE (inv)-[:CONTAINS]->(c)
    RETURN count(c) AS handled
    """
    try:
        await driver.run_batch(query, batch)
    except Exception as exc:
        logger.warning("merge_claims_error error=%s", exc)
    return len(batch)


async def _merge_evidence(driver, investigation_id: str, evidence: List[Dict[str, Any]]) -> int:
    batch = []
    for ev in evidence:
        batch.append({
            "evidence_id": ev.get("evidence_id", ""),
            "investigation_id": investigation_id,
            "content": ev.get("content", ev.get("text", "")),
            "source_id": ev.get("source_id", ev.get("document_id", "")),
            "task_id": ev.get("task_id", ""),
            "confidence": ev.get("confidence", 0.5),
        })
    query = """
    UNWIND $batch AS item
    MERGE (ev:Evidence {evidence_id: item.evidence_id})
    ON CREATE SET ev.investigation_id = item.investigation_id,
                  ev.content = item.content,
                  ev.source_id = item.source_id,
                  ev.task_id = item.task_id,
                  ev.confidence = item.confidence,
                  ev.created_at = timestamp()
    ON MATCH SET ev.content = item.content,
                 ev.confidence = item.confidence,
                 ev.updated_at = timestamp()
    WITH ev, item
    MATCH (inv:Investigation {investigation_id: item.investigation_id})
    MERGE (inv)-[:CONTAINS]->(ev)
    RETURN count(ev) AS handled
    """
    try:
        await driver.run_batch(query, batch)
    except Exception as exc:
        logger.warning("merge_evidence_error error=%s", exc)
    return len(batch)


async def _merge_hypotheses(driver, investigation_id: str, hypotheses: List[Dict[str, Any]]) -> int:
    batch = []
    for h in hypotheses:
        batch.append({
            "hypothesis_id": h.get("hypothesis_id", ""),
            "investigation_id": investigation_id,
            "statement": h.get("statement", h.get("description", "")),
            "confidence": h.get("confidence", 0.5),
            "status": h.get("status", "active"),
            "supporting_count": h.get("supporting_count", h.get("supporting_evidence_count", 0)),
            "contradicting_count": h.get("contradicting_count", h.get("contradicting_evidence_count", 0)),
        })
    query = """
    UNWIND $batch AS item
    MERGE (h:Hypothesis {hypothesis_id: item.hypothesis_id})
    ON CREATE SET h.investigation_id = item.investigation_id,
                  h.statement = item.statement,
                  h.confidence = item.confidence,
                  h.status = item.status,
                  h.supporting_count = item.supporting_count,
                  h.contradicting_count = item.contradicting_count,
                  h.created_at = timestamp()
    ON MATCH SET h.confidence = item.confidence,
                 h.status = item.status,
                 h.supporting_count = item.supporting_count,
                 h.contradicting_count = item.contradicting_count,
                 h.updated_at = timestamp()
    WITH h, item
    MATCH (inv:Investigation {investigation_id: item.investigation_id})
    MERGE (inv)-[:CONTAINS]->(h)
    RETURN count(h) AS handled
    """
    try:
        await driver.run_batch(query, batch)
    except Exception as exc:
        logger.warning("merge_hypotheses_error error=%s", exc)
    return len(batch)


async def _merge_contradictions(driver, investigation_id: str, contradictions: List[Dict[str, Any]]) -> int:
    count = 0
    for con in contradictions:
        contra_id = "contra_" + hashlib.sha256(
            f"{con.get('claim_a_id','')}||{con.get('claim_b_id','')}".encode()
        ).hexdigest()[:12]
        query = """
        MERGE (ct:Contradiction {contradiction_id: $contra_id})
        ON CREATE SET ct.claim_a_id = $claim_a_id,
                      ct.claim_b_id = $claim_b_id,
                      ct.level = $level,
                      ct.explanation = $explanation,
                      ct.status = $status,
                      ct.investigation_id = $investigation_id,
                      ct.created_at = timestamp()
        ON MATCH SET ct.level = $level,
                     ct.status = $status,
                     ct.updated_at = timestamp()
        WITH ct
        MATCH (inv:Investigation {investigation_id: $investigation_id})
        MERGE (inv)-[:CONTAINS]->(ct)
        WITH ct
        OPTIONAL MATCH (a:Claim {claim_id: $claim_a_id})
        OPTIONAL MATCH (b:Claim {claim_id: $claim_b_id})
        FOREACH (_ IN CASE WHEN a IS NOT NULL THEN [1] ELSE [] END |
            MERGE (ct)-[:BETWEEN]->(a)
        )
        FOREACH (_ IN CASE WHEN b IS NOT NULL THEN [1] ELSE [] END |
            MERGE (ct)-[:BETWEEN]->(b)
        )
        """
        try:
            await driver.run_query(query, {
                "contra_id": contra_id,
                "claim_a_id": con.get("claim_a_id", ""),
                "claim_b_id": con.get("claim_b_id", ""),
                "level": con.get("level", "weak"),
                "explanation": con.get("explanation", ""),
                "status": con.get("status", "open"),
                "investigation_id": investigation_id,
            })
            count += 1
        except Exception as exc:
            logger.warning("merge_contradiction_error error=%s", exc)
    return count


async def _merge_findings(driver, investigation_id: str, findings: List[Dict[str, Any]]) -> int:
    batch = []
    for f in findings:
        batch.append({
            "finding_id": f.get("finding_id", "find_" + uuid.uuid4().hex[:12]),
            "investigation_id": investigation_id,
            "title": f.get("title", ""),
            "content": f.get("content", f.get("statement", "")),
            "confidence": f.get("confidence", 0.5),
            "claim_ids": f.get("claim_ids", []),
            "evidence_ids": f.get("evidence_ids", []),
            "tags": f.get("tags", []),
        })
    query = """
    UNWIND $batch AS item
    MERGE (f:Finding {finding_id: item.finding_id})
    ON CREATE SET f.investigation_id = item.investigation_id,
                  f.title = item.title,
                  f.content = item.content,
                  f.confidence = item.confidence,
                  f.claim_ids = item.claim_ids,
                  f.evidence_ids = item.evidence_ids,
                  f.tags = item.tags,
                  f.created_at = timestamp()
    ON MATCH SET f.confidence = item.confidence,
                 f.content = item.content,
                 f.updated_at = timestamp()
    WITH f, item
    MATCH (inv:Investigation {investigation_id: item.investigation_id})
    MERGE (inv)-[:CONTAINS]->(f)
    RETURN count(f) AS handled
    """
    try:
        await driver.run_batch(query, batch)
    except Exception as exc:
        logger.warning("merge_findings_error error=%s", exc)
    return len(batch)


async def _link_claims_evidence(driver, claims: List[Dict[str, Any]], evidence: List[Dict[str, Any]]) -> Dict[str, int]:
    evidence_index = {ev.get("evidence_id", ""): ev for ev in evidence}
    pairs = []
    for claim in claims:
        claim_id = claim.get("claim_id", "")
        for ev_id in claim.get("evidence_ids", claim.get("supporting_evidence_ids", [])):
            if ev_id in evidence_index:
                pairs.append({"claim_id": claim_id, "evidence_id": ev_id, "rel_type": "SUPPORTED_BY"})
        for ev_id in claim.get("contradicting_evidence_ids", []):
            if ev_id in evidence_index:
                pairs.append({"claim_id": claim_id, "evidence_id": ev_id, "rel_type": "CONTRADICTED_BY"})
    if not pairs:
        return {"created": 0, "matched": 0}
    query = """
    UNWIND $batch AS item
    MATCH (c:Claim {claim_id: item.claim_id})
    MATCH (ev:Evidence {evidence_id: item.evidence_id})
    FOREACH (_ IN CASE WHEN item.rel_type = 'SUPPORTED_BY' THEN [1] ELSE [] END |
        MERGE (c)-[:SUPPORTED_BY]->(ev)
    )
    FOREACH (_ IN CASE WHEN item.rel_type = 'CONTRADICTED_BY' THEN [1] ELSE [] END |
        MERGE (c)-[:CONTRADICTED_BY]->(ev)
    )
    RETURN count(*) AS linked
    """
    try:
        await driver.run_batch(query, pairs)
    except Exception as exc:
        logger.warning("link_claims_evidence_error error=%s", exc)
    return {"created": len(pairs), "matched": len(pairs)}


async def _link_hypotheses_claims(driver, hypotheses: List[Dict[str, Any]], claims: List[Dict[str, Any]]) -> Dict[str, int]:
    claim_ids = {c.get("claim_id", "") for c in claims}
    pairs = []
    for hyp in hypotheses:
        hyp_id = hyp.get("hypothesis_id", "")
        for cid in hyp.get("claim_ids", hyp.get("explains_claim_ids", [])):
            if cid in claim_ids:
                pairs.append({"hypothesis_id": hyp_id, "claim_id": cid})
    if not pairs:
        return {"created": 0, "matched": 0}
    query = """
    UNWIND $batch AS item
    MATCH (h:Hypothesis {hypothesis_id: item.hypothesis_id})
    MATCH (c:Claim {claim_id: item.claim_id})
    MERGE (h)-[:EXPLAINS]->(c)
    RETURN count(*) AS linked
    """
    try:
        await driver.run_batch(query, pairs)
    except Exception as exc:
        logger.warning("link_hypotheses_claims_error error=%s", exc)
    return {"created": len(pairs), "matched": len(pairs)}


async def read_investigation_state(driver, investigation_id: str) -> Dict[str, Any]:
    """Read back the full investigation state from the graph."""
    result: Dict[str, Any] = {"investigation_id": investigation_id, "claims": [],
        "evidence": [], "hypotheses": [], "contradictions": [], "findings": []}
    for label, key in [("Claim", "claims"), ("Evidence", "evidence"),
                        ("Hypothesis", "hypotheses"), ("Contradiction", "contradictions"),
                        ("Finding", "findings")]:
        try:
            records = await driver.run_query(
                f"MATCH (n:{label} {{investigation_id: $inv_id}}) RETURN n",
                {"inv_id": investigation_id},
            )
            result[key] = [r.get("n", r) for r in records if isinstance(r.get("n", r), dict)]
        except Exception as exc:
            logger.warning("read_%s_error error=%s", key, exc)
    return result
