"""LangGraph investigation graph for the ORACLE distributed swarm.

Dynamic investigation loop::

    planner
        |
    tool_dispatcher  <-------------------------+
        |                                       |
    evidence_collector                          |
        |                                       |
    hypothesis_generator                        |
        |                                       |
    orchestrator  (decision node)               |
       /    |     \\                             |
  [contra] [low]  [low coverage]  [else]        |
     |      |          |             |          |
  challenger |    tool_dispatcher  reporter     |
     |_______|___________________|              |
               |                              completer

The orchestrator is a conditional router.  challenger and tool_dispatcher
may loop back through to refine evidence and resolve contradictions.
"""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from typing import Any, Dict, List, Optional

import structlog
from langgraph.graph import END, StateGraph

from oracle.investigation_state import (
    InvestigationState,
    InvestigationStatus,
    TaskStatus,
    EvidenceRecord,
    Hypothesis,
    Claim,
    Citation,
    ProvenanceRef,
    ContradictionRecord,
)

logger = structlog.get_logger(__name__)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get(state: Any, key: str, default: Any = None) -> Any:
    """Get key from state whether it is a dict or a dataclass/object."""
    if isinstance(state, dict):
        return state.get(key, default)
    val = getattr(state, key, default)
    return default if val is None else val


def _asdict(obj: Any) -> dict:
    """Convert a dataclass instance to a dict, retaining the object if already a dict."""
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "__dataclass_fields__"):
        from dataclasses import asdict as dc_asdict
        return dc_asdict(obj)
    return obj


# ---------------------------------------------------------------------------
# Node functions
# ---------------------------------------------------------------------------


def planner_node(state: Any) -> dict:
    """Parse the user question and create a structured investigation plan.

    Extracts key entities, determines needed evidence types, and builds
    plan steps with tool names, parameters, and descriptions.
    """
    question = _get(state, "question", "")
    existing_plan = _get(state, "plan_steps", None)

    # On resume, preserve existing plan_steps
    if existing_plan:
        logger.info("planner_resume", existing_steps=len(existing_plan))
        return {"status": InvestigationStatus.PLANNING.value}

    # Entity extraction via simple heuristics
    entities = _extract_entities(question)
    logger.info("planner_entities", question=question[:80], entities=entities)

    # Determine needed evidence types based on question patterns
    evidence_types = _determine_evidence_types(question)
    logger.info("planner_evidence_types", types=evidence_types)

    # Build structured plan steps
    plan_steps: List[Dict[str, Any]] = []
    max_iterations = _get(state, "max_iterations", 3)

    if "semantic" in evidence_types:
        plan_steps.append({
            "step_id": f"step-{uuid.uuid4().hex[:8]}",
            "tool_name": "vector_search",
            "params": {"query": question, "limit": 10, "score_threshold": 0.5},
            "description": "Semantic search for relevant documents",
            "phase": "gathering",
        })

    if "graph" in evidence_types:
        plan_steps.append({
            "step_id": f"step-{uuid.uuid4().hex[:8]}",
            "tool_name": "graph_search",
            "params": {
                "query": question,
                "max_depth": 3,
                "max_results": 20,
                "entity_types": entities.get("entity_types", None),
            },
            "description": "Graph traversal for entity relationships",
            "phase": "gathering",
        })

    if "entity" in evidence_types:
        for name in entities.get("names", [])[:3]:
            plan_steps.append({
                "step_id": f"step-{uuid.uuid4().hex[:8]}",
                "tool_name": "entity_lookup",
                "params": {"entity_name": name, "include_relationships": True},
                "description": f"Look up entity: {name}",
                "phase": "gathering",
            })

    if "source" in evidence_types:
        plan_steps.append({
            "step_id": f"step-{uuid.uuid4().hex[:8]}",
            "tool_name": "source_fetch",
            "params": {"source_id": question[:80], "retrieval_type": "corpus"},
            "description": "Retrieve source documents from corpus",
            "phase": "gathering",
        })

    # Always add a model_call step for synthesis if evidence types exist
    if plan_steps:
        plan_steps.append({
            "step_id": f"step-{uuid.uuid4().hex[:8]}",
            "tool_name": "model_call",
            "params": {
                "messages": [
                    {"role": "system", "content": "You are a research analyst. Synthesize findings."},
                    {"role": "user", "content": f"Question: {question}\nEntities: {entities}"},
                ],
                "task_class": "reasoning",
                "temperature": 0.0,
            },
            "description": "LLM synthesis of investigation findings",
            "phase": "synthesis",
        })

    logger.info("planner_plan_created", steps=len(plan_steps))
    return {
        "plan_steps": plan_steps,
        "status": InvestigationStatus.PLANNING.value,
        "iteration_count": 0,
        "max_iterations": max_iterations,
    }


async def tool_dispatcher_node(state: Any) -> dict:
    """Execute pending plan steps via ToolRegistry in parallel.

    For each plan step not yet executed, call registry.run_tool().
    Store results in tool_results and create EvidenceRecords.
    Attempts distributed NATS dispatch first, falling back to local execution.
    """
    from oracle.tools.registry import get_registry

    plan_steps = _get(state, "plan_steps", [])
    tool_results: Dict[str, Any] = dict(_get(state, "tool_results", {}))
    existing_evidence: List[Dict[str, Any]] = list(_get(state, "evidence", []))
    tasks: List[Dict[str, Any]] = list(_get(state, "tasks", []))

    # Determine which steps still need execution
    pending_steps = [s for s in plan_steps if s["step_id"] not in tool_results]

    if not pending_steps:
        logger.info("tool_dispatcher_no_pending", all_done=len(plan_steps))
        return {"status": InvestigationStatus.RUNNING.value}

    logger.info("tool_dispatcher_pending", pending=len(pending_steps), total=len(plan_steps))

    # Attempt NATS dispatch with a short timeout; fall back to local
    dispatched_via_nats = False
    try:
        nats_results = await _try_nats_dispatch(state, pending_steps)
        if nats_results is not None:
            tool_results.update(nats_results)
            dispatched_via_nats = True
            logger.info("tool_dispatcher_nats_completed", steps=len(nats_results))
    except Exception as exc:
        logger.warning("tool_dispatcher_nats_failed", error=str(exc))

    if not dispatched_via_nats:
        # Execute all pending steps in parallel via ToolRegistry
        registry = get_registry()

        async def _run_step(step: Dict[str, Any]) -> tuple:
            try:
                result = await registry.run_tool(step["tool_name"], step.get("params", {}))
                return step["step_id"], result
            except Exception as exc:
                logger.error("tool_step_failed",
                             step=step["step_id"], tool=step["tool_name"], error=str(exc))
                return step["step_id"], {"success": False, "error": str(exc)}

        coros = [_run_step(s) for s in pending_steps]
        gathered = await asyncio.gather(*coros)
        for step_id, result in gathered:
            tool_results[step_id] = result.model_dump() if hasattr(result, "model_dump") else result

        logger.info("tool_dispatcher_local_completed", steps=len(tool_results))

    # Create EvidenceRecords and task records from results
    new_evidence: List[Dict[str, Any]] = []
    new_tasks: List[Dict[str, Any]] = []

    for step in pending_steps:
        step_id = step["step_id"]
        result = tool_results.get(step_id, {})
        is_success = result.get("success", False) if isinstance(result, dict) else True

        ev = EvidenceRecord(
            evidence_id=f"ev-{step_id}",
            task_id=step_id,
            content=str(result.get("data", result))[:2000] if isinstance(result, dict) else str(result)[:2000],
            source_id=step.get("tool_name", "unknown"),
            confidence=0.7 if is_success else 0.3,
            metadata={"tool_name": step["tool_name"], "step_phase": step.get("phase", "")},
            collected_at=time.time(),
        )
        new_evidence.append(_asdict(ev))

        new_tasks.append({
            "task_id": step_id,
            "capability": step["tool_name"],
            "action": "execute",
            "status": "complete" if is_success else "failed",
            "payload": step.get("params", {}),
            "result": {"success": is_success,
                       "data": str(result)[:500] if isinstance(result, dict) else str(result)[:500]},
            "created_at": time.time(),
            "updated_at": time.time(),
        })

    return {
        "tool_results": tool_results,
        "evidence": existing_evidence + new_evidence,
        "tasks": tasks + new_tasks,
        "status": InvestigationStatus.RUNNING.value,
    }


def evidence_collector_node(state: Any) -> dict:
    """Aggregate, deduplicate, and score evidence quality.

    Merges results from tool executions, deduplicates by content signature,
    scores each piece of evidence by content depth and tool result success.
    """
    evidence: List[Dict[str, Any]] = list(_get(state, "evidence", []))
    tool_results: Dict[str, Any] = dict(_get(state, "tool_results", {}))
    plan_steps = _get(state, "plan_steps", [])

    if not evidence:
        logger.warning("evidence_collector_no_evidence")
        return {"evidence": [], "evidence_coverage": 0.0, "status": InvestigationStatus.RUNNING.value}

    # Deduplicate by content signature (first 100 chars)
    seen_signatures: set = set()
    deduplicated: List[Dict[str, Any]] = []

    for ev in evidence:
        content = ev.get("content", "")
        signature = content[:100].strip().lower() if content else str(uuid.uuid4())
        if signature in seen_signatures:
            continue
        seen_signatures.add(signature)

        # Score evidence quality
        quality = _score_evidence_quality(ev, tool_results)
        ev["confidence"] = quality
        ev["quality_score"] = quality
        ev["collected_at"] = ev.get("collected_at", time.time())
        deduplicated.append(ev)

    # Calculate evidence coverage: how many plan phases are represented
    covered_phases: set = set()
    for ev in deduplicated:
        meta = ev.get("metadata", {})
        phase = meta.get("step_phase", "")
        if phase:
            covered_phases.add(phase)
    required_phases = {s.get("phase", "") for s in plan_steps if s.get("phase")}
    coverage = len(covered_phases) / max(len(required_phases), 1) if required_phases else 1.0

    logger.info("evidence_collector_done", total=len(evidence), dedup=len(deduplicated),
                coverage=coverage, phases=sorted(covered_phases))

    return {
        "evidence": deduplicated,
        "evidence_coverage": coverage,
        "status": InvestigationStatus.RUNNING.value,
    }


def hypothesis_generator_node(state: Any) -> dict:
    """Generate tentative hypotheses from evidence patterns.

    Examines collected evidence to form claims, detect patterns,
    and create Hypothesis records with lifecycle status "proposed".
    Skips tool groups already covered by existing hypotheses to prevent
    duplication on loop iterations.
    """
    evidence: List[Dict[str, Any]] = list(_get(state, "evidence", []))
    question = _get(state, "question", "")
    existing_hypotheses: List[Dict[str, Any]] = list(_get(state, "hypotheses", []))
    existing_claims: List[Dict[str, Any]] = list(_get(state, "claims", []))

    if not evidence:
        logger.warning("hypothesis_generator_no_evidence")
        return {"hypotheses": existing_hypotheses, "claims": existing_claims,
                "status": InvestigationStatus.RUNNING.value}

    # Group evidence by tool type
    by_tool: Dict[str, List[Dict[str, Any]]] = {}
    for ev in evidence:
        tool = ev.get("metadata", {}).get("tool_name", ev.get("source_id", "unknown"))
        by_tool.setdefault(tool, []).append(ev)

    # Detect which tool groups already have hypotheses (prevents duplication on loop)
    covered_tool_names: set = set()
    for h in existing_hypotheses:
        if h.get("created_by") == "hypothesis_generator":
            reasoning = h.get("reasoning", "")
            # Reasoning format: "Derived from N evidence items via tool_name"
            match = re.search(r"via (\w+)", reasoning)
            if match:
                covered_tool_names.add(match.group(1))

    new_hypotheses: List[Dict[str, Any]] = []
    new_claims: List[Dict[str, Any]] = []
    new_citations: List[Dict[str, Any]] = []
    new_provenance: List[Dict[str, Any]] = []

    for tool_name, ev_group in by_tool.items():
        if tool_name in covered_tool_names:
            logger.debug("hypothesis_generator_skip_tool", tool=tool_name)
            continue

        evidence_ids = [e["evidence_id"] for e in ev_group if e.get("evidence_id")]
        avg_conf = sum(e.get("confidence", 0.5) for e in ev_group) / max(len(ev_group), 1)

        # Create a hypothesis for this evidence group
        hyp_id = f"hyp-{uuid.uuid4().hex[:8]}"
        statement = _generate_hypothesis_statement(tool_name, ev_group, question)
        hyp = Hypothesis(
            hypothesis_id=hyp_id,
            statement=statement,
            confidence=round(avg_conf, 4),
            supporting_evidence=evidence_ids,
            status="proposed",
            created_by="hypothesis_generator",
            reasoning=f"Derived from {len(ev_group)} evidence items via {tool_name}",
            created_at=time.time(),
            updated_at=time.time(),
        )
        new_hypotheses.append(_asdict(hyp))

        # Create a corresponding claim
        claim_id = f"claim-{uuid.uuid4().hex[:8]}"
        claim = Claim(
            claim_id=claim_id,
            statement=statement,
            confidence=round(avg_conf * 0.9, 4),
            evidence_ids=evidence_ids,
            hypothesis_ids=[hyp_id],
            provenance_chain=[],
            status="draft",
        )
        new_claims.append(_asdict(claim))

        # Create provenance links
        for eid in evidence_ids:
            prov = ProvenanceRef(
                provenance_id=f"prov-{uuid.uuid4().hex[:8]}",
                node_type="evidence",
                node_id=eid,
            )
            new_provenance.append(_asdict(prov))

        # Create citation for the evidence group
        cit = Citation(
            citation_id=f"cit-{uuid.uuid4().hex[:8]}",
            source_id=tool_name,
            title=f"{tool_name} findings for: {question[:60]}",
            retrieved_at=time.time(),
        )
        new_citations.append(_asdict(cit))

    if new_hypotheses:
        logger.info("hypothesis_generator_done", hypotheses=len(new_hypotheses),
                    claims=len(new_claims), citations=len(new_citations))
    else:
        logger.info("hypothesis_generator_no_new", existing=len(existing_hypotheses))

    return {
        "hypotheses": existing_hypotheses + new_hypotheses,
        "claims": existing_claims + new_claims,
        "citations": _get(state, "citations", []) + new_citations,
        "provenance": _get(state, "provenance", []) + new_provenance,
        "status": InvestigationStatus.RUNNING.value,
    }


def orchestrator_node(state: Any) -> dict:
    """Decision node that routes the investigation to the next phase.

    Routing logic (in priority order):
      1. Unresolved contradictions detected   -> challenger
      2. Average claim confidence < 0.7       -> challenger
      3. Evidence coverage < 0.8              -> tool_dispatcher
      4. Iterations exhausted                 -> reporter
      5. Otherwise                            -> reporter
    """
    claims: List[Dict[str, Any]] = _get(state, "claims", [])
    contradictions: List[Dict[str, Any]] = _get(state, "contradictions", [])
    evidence_coverage: float = _get(state, "evidence_coverage", 0.0)
    iteration_count: int = _get(state, "iteration_count", 0)
    max_iterations: int = _get(state, "max_iterations", 3)

    # Check for unresolved contradictions
    active_contradictions = [
        c for c in contradictions
        if c.get("status") in ("detected", "reviewed")
    ]

    # Calculate average claim confidence
    if claims:
        avg_confidence = sum(c.get("confidence", 0.5) for c in claims) / len(claims)
    else:
        avg_confidence = 0.0

    next_iteration = iteration_count + 1

    logger.info("orchestrator_eval", iteration=iteration_count, max_iter=max_iterations,
                avg_confidence=avg_confidence, coverage=evidence_coverage,
                active_contradictions=len(active_contradictions))

    # Priority 1: unresolved contradictions
    if active_contradictions and iteration_count < max_iterations:
        logger.info("orchestrator_route", route="challenger", reason="active_contradictions",
                    count=len(active_contradictions))
        return {
            "next_node": "challenger",
            "iteration_count": next_iteration,
            "status": InvestigationStatus.CHALLENGING.value,
        }

    # Priority 2: low confidence with iterations remaining
    if avg_confidence < 0.7 and iteration_count < max_iterations:
        logger.info("orchestrator_route", route="challenger", reason="low_confidence",
                    confidence=avg_confidence)
        return {
            "next_node": "challenger",
            "iteration_count": next_iteration,
            "status": InvestigationStatus.CHALLENGING.value,
        }

    # Priority 3: insufficient evidence coverage with iterations remaining
    if evidence_coverage < 0.8 and iteration_count < max_iterations:
        logger.info("orchestrator_route", route="tool_dispatcher", reason="low_coverage",
                    coverage=evidence_coverage)
        return {
            "next_node": "tool_dispatcher",
            "iteration_count": next_iteration,
            "status": InvestigationStatus.RUNNING.value,
        }

    # Priority 4: proceed to reporting
    logger.info("orchestrator_route", route="reporter",
                reason="complete" if iteration_count >= max_iterations else "sufficient_evidence")
    return {
        "next_node": "reporter",
        "iteration_count": next_iteration,
        "status": InvestigationStatus.SYNTHESIZING.value,
    }


def challenger_node(state: Any) -> dict:
    """Challenge hypotheses and claims for contradictions and gaps.

    Uses the contradiction_check tool when available, with a rule-based
    fallback using negation markers from investigation_state.py.
    Reduces confidence on contradicted claims and identifies evidence gaps.
    """
    claims: List[Dict[str, Any]] = list(_get(state, "claims", []))
    hypotheses: List[Dict[str, Any]] = list(_get(state, "hypotheses", []))
    plan_steps = _get(state, "plan_steps", [])
    tool_results: Dict[str, Any] = dict(_get(state, "tool_results", {}))

    # Attempt to run contradiction_check tool if claim_ids available
    claim_ids = [c.get("claim_id") for c in claims if c.get("claim_id")]
    contradiction_results: List[Dict[str, Any]] = []
    tool_contradictions: List[Dict[str, Any]] = []

    if len(claim_ids) >= 2:
        try:
            from oracle.tools.registry import get_registry
            registry = get_registry()
            # Use a fresh event loop since this sync node runs in a thread pool
            loop = asyncio.new_event_loop()
            try:
                result = loop.run_until_complete(
                    registry.run_tool("contradiction_check", {
                        "claim_ids": claim_ids,
                        "check_method": "rule_based",
                        "include_explanation": True,
                    })
                )
            finally:
                loop.close()
            if result.success and result.data:
                tool_contradictions = result.data.get("contradictions", [])
                logger.info("challenger_tool_contradictions", found=len(tool_contradictions))
        except Exception as exc:
            logger.warning("challenger_tool_failed", error=str(exc))

    # Build ContradictionRecords from tool results
    for tc in tool_contradictions:
        cr = ContradictionRecord(
            contradiction_id=f"contra-{uuid.uuid4().hex[:8]}",
            claim_ids=[tc.get("claim_a_id", ""), tc.get("claim_b_id", "")],
            hypothesis_ids=[],
            description=tc.get("explanation", f"Contradiction between claims: {tc.get('level', 'unknown')}"),
            severity=tc.get("level", "medium"),
            detection_method="contradiction_check_tool",
            status="detected",
            created_at=time.time(),
            supporting_tool_result="contradiction_check",
        )
        contradiction_results.append(_asdict(cr))

    # Rule-based fallback: detect contradictions among hypotheses
    negation_markers = [
        "not ", "is false", "does not", "never", "no ",
        "contrary", "opposite", "incorrect", "refutes",
        "debunks", "disproves", "invalidates", "impossible",
    ]

    active_hyps = [h for h in hypotheses if h.get("status", "proposed") not in ("rejected", "merged")]
    for i, hi in enumerate(active_hyps):
        for j, hj in enumerate(active_hyps):
            if i >= j:
                continue
            if hi.get("confidence", 0) < 0.5 or hj.get("confidence", 0) < 0.5:
                continue
            stmt_i = hi.get("statement", "").lower()
            stmt_j = hj.get("statement", "").lower()
            has_neg_i = any(m in stmt_i for m in negation_markers)
            has_neg_j = any(m in stmt_j for m in negation_markers)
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

            severity = "high" if hi.get("confidence", 0) > 0.8 and hj.get("confidence", 0) > 0.8 else "medium"
            cr = ContradictionRecord(
                contradiction_id=f"contra-rb-{uuid.uuid4().hex[:8]}",
                hypothesis_ids=[hi["hypothesis_id"], hj["hypothesis_id"]],
                claim_ids=[],
                description=(
                    f"Rule-based contradiction: '{hi['statement']}' "
                    f"(conf={hi.get('confidence', 0):.2f}) "
                    f"vs '{hj['statement']}' (conf={hj.get('confidence', 0):.2f})"
                ),
                severity=severity,
                detection_method="rule_based",
                status="detected",
                created_at=time.time(),
            )
            cdict = _asdict(cr)
            contradiction_results.append(cdict)
            hi.setdefault("contradiction_ids", []).append(cdict["contradiction_id"])
            hj.setdefault("contradiction_ids", []).append(cdict["contradiction_id"])

    # Reduce confidence on contradicted claims
    contradicted_claim_ids: set = set()
    for cr in contradiction_results:
        for cid in cr.get("claim_ids", []):
            contradicted_claim_ids.add(cid)
        for hid in cr.get("hypothesis_ids", []):
            for claim in claims:
                if hid in claim.get("hypothesis_ids", []):
                    contradicted_claim_ids.add(claim.get("claim_id", ""))

    updated_claims = []
    for claim in claims:
        c = dict(claim)
        if c.get("claim_id") in contradicted_claim_ids:
            c["confidence"] = max(0.0, c.get("confidence", 0.5) * 0.75)
            if c.get("confidence", 0) < 0.3:
                c["status"] = "rejected"
        updated_claims.append(c)

    # Reduce confidence on contradicted hypotheses
    contradicted_hyp_ids = {hid for cr in contradiction_results for hid in cr.get("hypothesis_ids", [])}
    updated_hypotheses = []
    for hyp in hypotheses:
        h = dict(hyp)
        if h.get("hypothesis_id") in contradicted_hyp_ids:
            h["confidence"] = max(0.0, h.get("confidence", 0.5) * 0.75)
            if h.get("confidence", 0) < 0.2:
                h["status"] = "refuted"
            h["updated_at"] = time.time()
        updated_hypotheses.append(h)

    # Identify evidence gaps: plan steps with missing or failed results
    evidence_gaps: List[str] = []
    completed_steps = {k for k, v in tool_results.items()
                       if isinstance(v, dict) and v.get("success", True)}
    for step in plan_steps:
        if step["step_id"] not in completed_steps:
            evidence_gaps.append(step.get("description", step["step_id"]))

    existing_contradictions = list(_get(state, "contradictions", []))
    all_contradictions = existing_contradictions + contradiction_results

    logger.info("challenger_done", contradictions=len(contradiction_results),
                gaps=len(evidence_gaps), confidence_reduced=len(contradicted_claim_ids))

    return {
        "claims": updated_claims,
        "hypotheses": updated_hypotheses,
        "contradictions": all_contradictions,
        "evidence_gaps": evidence_gaps,
        "status": InvestigationStatus.CHALLENGING.value,
    }


def reporter_node(state: Any) -> dict:
    """Build a citied ReportData structure from the investigation state.

    Delegates to ReportEngine.build() and stores the serialized report
    in state.report_data for downstream consumers and exporters.
    """
    from oracle.reporting import ReportEngine

    question = _get(state, "question", "")
    logger.info("reporter_building", question=question[:80])

    # Build a temporary InvestigationState instance for the report engine
    report_state = InvestigationState(
        question=question,
        investigation_id=_get(state, "investigation_id", ""),
        thread_id=_get(state, "thread_id", ""),
        status=_get(state, "status", ""),
        plan=list(_get(state, "plan_steps", [])),
        tasks=list(_get(state, "tasks", [])),
        evidence=list(_get(state, "evidence", [])),
        tool_results=dict(_get(state, "tool_results", {})),
        hypotheses=list(_get(state, "hypotheses", [])),
        claims=list(_get(state, "claims", [])),
        contradictions=list(_get(state, "contradictions", [])),
        citations=list(_get(state, "citations", [])),
        provenance=list(_get(state, "provenance", [])),
    )

    engine = ReportEngine()
    report = engine.build(report_state)

    # Serialize to dict for checkpointing
    report_data = _asdict(report)
    summary = report.summary

    logger.info("reporter_done", claims=report.metadata.total_claims,
                evidence=report.metadata.total_evidence)

    return {
        "report_data": report_data,
        "report_summary": summary,
        "status": InvestigationStatus.SYNTHESIZING.value,
    }


def completer_node(state: Any) -> dict:
    """Mark the investigation as COMPLETE and optionally persist.

    Attempts to import investigation_writer and call persist_investigation.
    If unavailable, the investigation state remains in the LangGraph
    checkpoint (PostgreSQL) and can be exported directly.
    """
    investigation_id = _get(state, "investigation_id", "")
    question = _get(state, "question", "")
    report_data = _get(state, "report_data", None)

    # Attempt optional persist to investigation writer
    try:
        from oracle.investigation_writer import InvestigationWriter
        writer = InvestigationWriter()
        state_dict = _asdict(state) if hasattr(state, "__dataclass_fields__") else state
        writer.persist_investigation(
            investigation_id=investigation_id,
            state=state_dict,
        )
        logger.info("completer_persisted", investigation_id=investigation_id)
    except ImportError:
        logger.debug("completer_no_writer")
    except Exception as exc:
        logger.warning("completer_persist_failed", investigation_id=investigation_id, error=str(exc))

    logger.info("completer_done", investigation_id=investigation_id,
                question=question[:80], has_report=bool(report_data))

    return {
        "status": InvestigationStatus.COMPLETE.value,
        "completed_at": time.time(),
    }


# ---------------------------------------------------------------------------
# Routing helper
# ---------------------------------------------------------------------------


def _orchestrator_route(state: Any) -> str:
    """Conditional edge from orchestrator to the next node."""
    return _get(state, "next_node", "reporter")


# ---------------------------------------------------------------------------
# Graph builder
# ---------------------------------------------------------------------------


def build_investigation_graph(
    checkpointer: Optional[Any] = None,
    interrupt_after: Optional[list[str]] = None,
    max_iterations: int = 3,
):
    """Build and compile the dynamic investigation state graph.

    Parameters
    ----------
    checkpointer :
        LangGraph checkpoint saver (e.g. AsyncPostgresSaver).
    interrupt_after :
        List of node names to interrupt after (for pause/resume testing).
    max_iterations :
        Maximum number of loop iterations through the orchestrator
        before the investigation is forced to report.
    """
    graph = StateGraph(InvestigationState)

    # --- Add nodes ---
    graph.add_node("planner", planner_node)
    graph.add_node("tool_dispatcher", tool_dispatcher_node)
    graph.add_node("evidence_collector", evidence_collector_node)
    graph.add_node("hypothesis_generator", hypothesis_generator_node)
    graph.add_node("orchestrator", orchestrator_node)
    graph.add_node("challenger", challenger_node)
    graph.add_node("reporter", reporter_node)
    graph.add_node("completer", completer_node)

    # --- Define flow ---
    graph.set_entry_point("planner")

    # Linear chain: planner -> tool_dispatcher -> evidence_collector -> hypothesis_generator
    graph.add_edge("planner", "tool_dispatcher")
    graph.add_edge("tool_dispatcher", "evidence_collector")
    graph.add_edge("evidence_collector", "hypothesis_generator")

    # Hypothesis generator feeds into orchestrator (decision point)
    graph.add_edge("hypothesis_generator", "orchestrator")

    # Orchestrator conditional branching
    graph.add_conditional_edges(
        "orchestrator",
        _orchestrator_route,
        {
            "challenger": "challenger",
            "tool_dispatcher": "tool_dispatcher",
            "reporter": "reporter",
        },
    )

    # Challenger loops back to tool_dispatcher for more evidence
    graph.add_edge("challenger", "tool_dispatcher")

    # Reporter chains to completer
    graph.add_edge("reporter", "completer")

    # Completer is the finish point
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


# Entity extraction patterns
_ENTITY_PATTERNS = [
    (re.compile(r"\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)+)\b"), "organization"),
    (re.compile(r"\b([A-Z][a-z]+)\b"), "person"),
]

_EVIDENCE_TYPE_KEYWORDS = {
    "semantic": ["meaning", "context", "definition", "what is", "explain", "describe", "similar"],
    "graph": ["relationship", "related", "connected", "between", "link", "associated", "network"],
    "entity": ["who", "person", "organization", "company", "entity", "founder", "ceo"],
    "contradiction": ["contradict", "conflict", "versus", "vs", "disagree", "dispute", "contrary"],
    "source": ["cite", "source", "reference", "document", "according to", "evidence", "prove"],
}

_STOP_WORDS = {"the", "what", "who", "when", "where", "why", "how", "is", "are",
               "does", "do", "has", "have", "can", "will", "would", "should"}


def _extract_entities(question: str) -> Dict[str, Any]:
    """Extract key entities from the question using heuristic patterns."""
    names: List[str] = []
    entity_types: List[str] = []

    for pattern, default_type in _ENTITY_PATTERNS:
        for match in pattern.finditer(question):
            name = match.group(1).strip()
            if name.lower() not in _STOP_WORDS:
                names.append(name)
                entity_types.append(default_type)

    # Deduplicate while preserving order
    seen = set()
    unique_names = []
    for n in names:
        if n.lower() not in seen:
            seen.add(n.lower())
            unique_names.append(n)

    return {
        "names": unique_names,
        "entity_types": list(set(entity_types)),
        "count": len(unique_names),
    }


def _determine_evidence_types(question: str) -> List[str]:
    """Determine which evidence types are needed based on question keywords."""
    q_lower = question.lower()
    types: set = set()

    for evidence_type, keywords in _EVIDENCE_TYPE_KEYWORDS.items():
        if any(kw in q_lower for kw in keywords):
            types.add(evidence_type)

    # Always include at least semantic search
    if not types:
        types.add("semantic")

    # Always include entity lookup if proper nouns are detected
    entities = _extract_entities(question)
    if entities["count"] > 0:
        types.add("entity")

    return sorted(types)


def _score_evidence_quality(evidence: Dict[str, Any], tool_results: Dict[str, Any]) -> float:
    """Score evidence quality based on content depth and tool result success."""
    score = 0.5  # base

    content = evidence.get("content", "")
    if content:
        word_count = len(content.split())
        if word_count > 200:
            score += 0.2
        elif word_count > 50:
            score += 0.1

    task_id = evidence.get("task_id", "")
    if task_id in tool_results:
        result = tool_results[task_id]
        if isinstance(result, dict):
            if result.get("success", False):
                score += 0.15
            if result.get("data") is not None:
                score += 0.05

    collected_at = evidence.get("collected_at", 0)
    if collected_at > time.time() - 3600:
        score += 0.05

    return round(min(1.0, score), 4)


def _generate_hypothesis_statement(tool_name: str, evidence_group: List[Dict[str, Any]], question: str) -> str:
    """Generate a tentative hypothesis statement from an evidence group."""
    q_short = question[:100].rstrip("?").strip()

    tool_templates = {
        "vector_search": f"Semantic search results suggest relevant documents support answering: {q_short}",
        "graph_search": f"Graph traversal reveals entity relationships pertinent to: {q_short}",
        "entity_lookup": f"Entity lookup data provides context for key entities in: {q_short}",
        "contradiction_check": f"Contradiction analysis identifies conflicting claims regarding: {q_short}",
        "source_fetch": f"Source documents retrieved from corpus provide evidence for: {q_short}",
        "model_call": f"LLM synthesis produces an initial answer to: {q_short}",
    }

    return tool_templates.get(tool_name, f"Evidence from {tool_name} ({len(evidence_group)} items) informs: {q_short}")


async def _try_nats_dispatch(state: Any, pending_steps: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Attempt to dispatch plan steps via NATS. Returns None if unavailable.

    Capped at 3 seconds so local ToolRegistry fallback is fast.
    """
    try:
        from oracle.agent.dispatcher import DistributedDispatcher, DispatchConfig, PendingTask
        from oracle.ingestion.nats_protocol import OracleNATSBus, load_nats_config

        cfg = DispatchConfig.from_env()
        if cfg.local_fallback and not cfg.nats_url:
            return None

        nats_cfg = load_nats_config()
        if cfg.nats_url:
            nats_cfg.url = cfg.nats_url
        nats_cfg.connect_timeout = min(nats_cfg.connect_timeout, 2.0)

        bus = OracleNATSBus(nats_cfg)

        async def _do_nats():
            await bus.connect()
            pending = []
            for step in pending_steps:
                pending.append(PendingTask(
                    task_id=step["step_id"],
                    capability=step["tool_name"],
                    action="execute",
                    payload=step.get("params", {}),
                ))
            dispatcher = DistributedDispatcher(cfg)
            to_publish = [t for t in pending if t.needs_publish()]
            published = await dispatcher.publish_tasks(
                to_publish,
                _get(state, "investigation_id", "investigation"),
                bus,
            )
            combined = [t for t in pending if t not in to_publish] + published
            completed = await dispatcher.await_results(
                combined,
                _get(state, "investigation_id", "investigation"),
                bus,
            )
            results: Dict[str, Any] = {}
            for task in completed:
                pd = task.to_dict() if hasattr(task, "to_dict") else task
                tid = pd.get("task_id", "")
                results[tid] = pd.get("result", {})
            return results

        return await asyncio.wait_for(_do_nats(), timeout=3.0)
    except Exception:
        logger.debug("nats_dispatch_unavailable", exc_info=True)
        return None
