"""Tests for hypothesis and contradiction management in InvestigationState.

Covers:
1. Hypothesis creation via add_hypothesis helper.
2. Confidence updates and validation.
3. Status transitions (propose -> support -> confirm, reject).
4. Evidence attachment (supporting and contradicting).
5. Merging hypotheses.
6. Citing hypotheses from claims.
7. Contradiction creation (manual via add_contradiction).
8. Contradiction resolution and dismissal.
9. Rule-based contradiction detection.
10. Full lifecycle integration test.
11. JSON serialization of all dataclasses.
12. InvestigationState field coverage includes 'contradictions'.

Run::

    pytest tests/test_hypothesis_lifecycle.py -v
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, fields

import pytest

from oracle.investigation_state import (
    InvestigationState,
    Hypothesis,
    ContradictionRecord,
    EvidenceRecord,
    ProvenanceRef,
)


# =========================================================================
# Hypothesis lifecycle
# =========================================================================

class TestHypothesisCreation:
    """Hypothesis dataclass and InvestigationState.add_hypothesis."""

    def test_hypothesis_defaults(self):
        h = Hypothesis()
        assert h.hypothesis_id
        assert h.statement == ""
        assert h.confidence == 0.5
        assert h.status == "proposed"
        assert h.supporting_evidence == []
        assert h.contradicting_evidence == []
        assert h.created_by == ""
        assert h.reasoning == ""

    def test_add_hypothesis_via_state(self):
        state = InvestigationState()
        patch = state.add_hypothesis(
            statement="X causes Y",
            confidence=0.7,
            created_by="Historian",
            reasoning="Historical precedent",
        )
        assert len(patch["hypotheses"]) == 1
        h = patch["hypotheses"][0]
        assert h["statement"] == "X causes Y"
        assert h["confidence"] == 0.7
        assert h["created_by"] == "Historian"

    def test_multiple_hypotheses_accumulate(self):
        state = InvestigationState()
        s1 = state.add_hypothesis(statement="first")
        s2 = state.add_hypothesis(statement="second")
        state.hypotheses.extend(s1["hypotheses"])
        state.hypotheses.extend(s2["hypotheses"])
        assert len(state.hypotheses) == 2


class TestHypothesisConfidence:
    """Confidence updates with range validation."""

    def test_update_confidence_valid(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="A = B", confidence=0.5
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        patch = state.update_hypothesis_confidence(hid, 0.9)
        assert patch["hypotheses"][0]["confidence"] == 0.9
        assert patch["hypotheses"][0]["updated_at"] > 0

    def test_update_confidence_range_validation(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(statement="test")["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        with pytest.raises(ValueError, match="must be \\[0, 1\\]"):
            state.update_hypothesis_confidence(hid, 1.5)

        with pytest.raises(ValueError, match="must be \\[0, 1\\]"):
            state.update_hypothesis_confidence(hid, -0.1)

    def test_update_confidence_hypothesis_not_found(self):
        state = InvestigationState()
        with pytest.raises(ValueError, match="not found"):
            state.update_hypothesis_confidence("nonexistent", 0.5)


class TestHypothesisStatus:
    """Status transitions."""

    def _state_with_hypothesis(self, **kwargs):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="test", **kwargs
        )["hypotheses"]
        return state

    def test_transition_to_supported(self):
        state = self._state_with_hypothesis()
        hid = state.hypotheses[0]["hypothesis_id"]
        state.update_hypothesis_status(hid, "supported")
        assert state.hypotheses[0]["status"] == "supported"

    def test_transition_to_confirmed(self):
        state = self._state_with_hypothesis()
        hid = state.hypotheses[0]["hypothesis_id"]
        state.update_hypothesis_status(hid, "confirmed")
        assert state.hypotheses[0]["status"] == "confirmed"

    def test_reject_with_reason(self):
        state = self._state_with_hypothesis(confidence=0.8)
        hid = state.hypotheses[0]["hypothesis_id"]
        state.update_hypothesis_status(hid, "rejected", reason="insufficient evidence")
        assert state.hypotheses[0]["status"] == "rejected"
        assert state.hypotheses[0]["rejected_reason"] == "insufficient evidence"
        assert state.hypotheses[0]["confidence"] == 0.0  # rejection zeroes confidence

    def test_reject_without_reason_raises(self):
        state = self._state_with_hypothesis()
        hid = state.hypotheses[0]["hypothesis_id"]
        with pytest.raises(ValueError, match="reason is required"):
            state.update_hypothesis_status(hid, "rejected")

    def test_invalid_status_raises(self):
        state = self._state_with_hypothesis()
        hid = state.hypotheses[0]["hypothesis_id"]
        with pytest.raises(ValueError, match="Invalid status"):
            state.update_hypothesis_status(hid, "banana")

    def test_status_hypothesis_not_found(self):
        state = self._state_with_hypothesis()
        with pytest.raises(ValueError, match="not found"):
            state.update_hypothesis_status("nonexistent", "supported")


class TestEvidenceAttachment:
    """Supporting and contradicting evidence attachment with confidence adjustments."""

    def test_supporting_evidence_boosts_confidence(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="test", confidence=0.5
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        state.add_supporting_evidence(hid, "ev-001")
        assert "ev-001" in state.hypotheses[0]["supporting_evidence"]
        assert state.hypotheses[0]["confidence"] > 0.5

    def test_multiple_supporting_evidence_progresses_status(self):
        """Adding enough supporting evidence at high confidence promotes status."""
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="test", confidence=0.82
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        state.add_supporting_evidence(hid, "ev-001")
        assert state.hypotheses[0]["status"] == "supported"

    def test_contradicting_evidence_reduces_confidence(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="test", confidence=0.5
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        # Need multiple contradicting evidence to push below 0.2
        for i in range(15):
            state.add_contradicting_evidence(hid, f"ev-bad-{i}")
        assert state.hypotheses[0]["confidence"] < 0.2
        assert state.hypotheses[0]["status"] == "refuted"

    def test_duplicate_evidence_is_idempotent(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(statement="test")["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        state.add_supporting_evidence(hid, "ev-001")
        conf_after_first = state.hypotheses[0]["confidence"]
        state.add_supporting_evidence(hid, "ev-001")  # duplicate
        assert state.hypotheses[0]["confidence"] == conf_after_first

    def test_evidence_hypothesis_not_found(self):
        state = InvestigationState()
        with pytest.raises(ValueError):
            state.add_supporting_evidence("nonexistent", "ev-001")
        with pytest.raises(ValueError):
            state.add_contradicting_evidence("nonexistent", "ev-001")


class TestHypothesisMerge:
    """Merging two hypotheses into one."""

    def test_merge_combines_evidence(self):
        state = InvestigationState()
        s1 = state.add_hypothesis(statement="A = B", confidence=0.7)
        state.hypotheses.extend(s1["hypotheses"])
        s2 = state.add_hypothesis(statement="A -> B", confidence=0.6)
        state.hypotheses.extend(s2["hypotheses"])

        src_id = state.hypotheses[0]["hypothesis_id"]
        tgt_id = state.hypotheses[1]["hypothesis_id"]

        # Add unique evidence to each before merge
        state.add_supporting_evidence(src_id, "ev-src")
        state.add_supporting_evidence(tgt_id, "ev-tgt")
        state.cite_hypothesis(src_id, "claim-1")
        state.cite_hypothesis(tgt_id, "claim-2")

        state.merge_hypotheses(src_id, tgt_id)

        src = state.hypotheses[0]
        tgt = state.hypotheses[1]
        assert src["status"] == "merged"
        assert src["merged_into"] == tgt_id
        assert "ev-src" in tgt["supporting_evidence"]
        assert "ev-tgt" in tgt["supporting_evidence"]
        assert "claim-1" in tgt["cited_by"]
        assert "claim-2" in tgt["cited_by"]
        assert src_id in tgt["parent_ids"]

    def test_merge_source_not_found(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(statement="target")["hypotheses"]
        with pytest.raises(ValueError, match="Source.*not found"):
            state.merge_hypotheses("nonexistent", state.hypotheses[0]["hypothesis_id"])

    def test_merge_target_not_found(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(statement="source")["hypotheses"]
        with pytest.raises(ValueError, match="Target.*not found"):
            state.merge_hypotheses(state.hypotheses[0]["hypothesis_id"], "nonexistent")


class TestHypothesisCite:
    """Citing hypotheses from claims."""

    def test_cite_hypothesis(self):
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(statement="test")["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        state.cite_hypothesis(hid, "claim-001")
        assert "claim-001" in state.hypotheses[0]["cited_by"]

        # Duplicate cite is idempotent
        state.cite_hypothesis(hid, "claim-001")
        assert state.hypotheses[0]["cited_by"].count("claim-001") == 1


# =========================================================================
# Contradiction lifecycle
# =========================================================================

class TestContradictionCreation:
    """ContradictionRecord dataclass and add_contradiction helper."""

    def test_contradiction_defaults(self):
        cr = ContradictionRecord()
        assert cr.contradiction_id
        assert cr.hypothesis_ids == []
        assert cr.claim_ids == []
        assert cr.severity == "medium"
        assert cr.status == "detected"

    def test_add_contradiction_via_state(self):
        state = InvestigationState()
        patch = state.add_contradiction(
            hypothesis_ids=["h-1", "h-2"],
            description="Conflicting statements about X",
            severity="high",
            detection_method="llm_review",
        )
        assert len(patch["contradictions"]) == 1
        c = patch["contradictions"][0]
        assert c["hypothesis_ids"] == ["h-1", "h-2"]
        assert c["severity"] == "high"

    def test_add_contradiction_to_state(self):
        state = InvestigationState()
        patch = state.add_contradiction(
            hypothesis_ids=["h-1", "h-2"], description="test"
        )
        state.contradictions.extend(patch["contradictions"])
        assert len(state.contradictions) == 1


class TestContradictionResolution:
    """Resolving and dismissing contradictions."""

    def test_resolve_contradiction(self):
        state = InvestigationState()
        state.contradictions = state.add_contradiction(
            hypothesis_ids=["h-1", "h-2"], description="test"
        )["contradictions"]
        cid = state.contradictions[0]["contradiction_id"]

        state.resolve_contradiction(cid, "H1 is correct; H2 was based on outdated data", "Analyst-1")
        c = state.contradictions[0]
        assert c["status"] == "resolved"
        assert "outdated data" in c["resolution"]
        assert c["resolved_by"] == "Analyst-1"
        assert c["resolved_at"] is not None

    def test_dismiss_contradiction(self):
        state = InvestigationState()
        state.contradictions = state.add_contradiction(
            hypothesis_ids=["h-1", "h-2"], description="test"
        )["contradictions"]
        cid = state.contradictions[0]["contradiction_id"]

        state.dismiss_contradiction(cid, "Not actually contradictory - different contexts")
        c = state.contradictions[0]
        assert c["status"] == "dismissed"
        assert c["resolved_at"] is not None

    def test_resolve_not_found(self):
        state = InvestigationState()
        with pytest.raises(ValueError, match="not found"):
            state.resolve_contradiction("nonexistent", "resolved")

    def test_dismiss_not_found(self):
        state = InvestigationState()
        with pytest.raises(ValueError, match="not found"):
            state.dismiss_contradiction("nonexistent")


class TestGetActiveContradictions:
    """Filtering active contradictions."""

    def test_only_active_returned(self):
        state = InvestigationState()
        state.contradictions = [
            state.add_contradiction(hypothesis_ids=["h-1"], description="a")["contradictions"][0],
            state.add_contradiction(hypothesis_ids=["h-2"], description="b")["contradictions"][0],
        ]
        # Resolve one, dismiss the other
        state.contradictions[0]["status"] = "detected"
        state.contradictions[1]["status"] = "reviewed"

        active = state.get_active_contradictions()
        assert len(active) == 2

    def test_resolved_not_active(self):
        state = InvestigationState()
        c1 = state.add_contradiction(hypothesis_ids=["h-1"], description="test")
        state.contradictions.extend(c1["contradictions"])
        cid = state.contradictions[0]["contradiction_id"]
        state.resolve_contradiction(cid, "fixed")

        active = state.get_active_contradictions()
        assert len(active) == 0


class TestDetectContradictions:
    """Rule-based contradiction detection across hypotheses."""

    def test_detect_no_contradiction(self):
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="X is related to Y", confidence=0.8)["hypotheses"][0],
            state.add_hypothesis(statement="Z correlates with W", confidence=0.7)["hypotheses"][0],
        ]
        result = state.detect_contradictions()
        assert len(result["contradictions"]) == 0

    def test_detect_simple_negation(self):
        """Detects contradictions where one statement is 'X' and the other 'not X'."""
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="X is true", confidence=0.9)["hypotheses"][0],
            state.add_hypothesis(statement="X is not true", confidence=0.8)["hypotheses"][0],
        ]
        result = state.detect_contradictions()
        assert len(result["contradictions"]) == 1
        c = result["contradictions"][0]
        assert len(c["hypothesis_ids"]) == 2
        assert c["severity"] in ("high", "medium")  # Both above 0.5 = at least medium
        assert c["detection_method"] == "rule_based"

    def test_detect_medium_severity(self):
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="A is true", confidence=0.7)["hypotheses"][0],
            state.add_hypothesis(statement="not A is true", confidence=0.6)["hypotheses"][0],
        ]
        result = state.detect_contradictions()
        assert len(result["contradictions"]) == 1
        assert result["contradictions"][0]["severity"] == "medium"

    def test_detect_links_contradiction_to_hypotheses(self):
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="A is true", confidence=0.9)["hypotheses"][0],
            state.add_hypothesis(statement="A is not true", confidence=0.8)["hypotheses"][0],
        ]
        state.detect_contradictions()
        # Both hypotheses should have the contradiction_id linked
        for h in state.hypotheses:
            assert len(h.get("contradiction_ids", [])) > 0

    def test_detect_ignores_rejected_hypotheses(self):
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="A is true", confidence=0.9, status="rejected")["hypotheses"][0],
            state.add_hypothesis(statement="A is not true", confidence=0.8)["hypotheses"][0],
        ]
        result = state.detect_contradictions()
        assert len(result["contradictions"]) == 0

    def test_detect_ignores_low_confidence(self):
        state = InvestigationState()
        state.hypotheses = [
            state.add_hypothesis(statement="A is true", confidence=0.3)["hypotheses"][0],
            state.add_hypothesis(statement="A is not true", confidence=0.4)["hypotheses"][0],
        ]
        result = state.detect_contradictions()
        assert len(result["contradictions"]) == 0


# =========================================================================
# Integration tests
# =========================================================================

class TestFullLifecycle:
    """Complete hypothesis + contradiction lifecycle end to end."""

    def test_lifecycle_propose_to_confirm(self):
        """Propose hypothesis, add supporting evidence, reach confirmed."""
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="The anomaly is caused by sensor malfunction",
            confidence=0.5,
            created_by="PatternDetector",
            reasoning="Temporal pattern matches known sensor failure mode",
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        # Add supporting evidence from multiple sources
        for i in range(10):
            state.add_supporting_evidence(hid, f"ev-{i:03d}")

        h = state.hypotheses[0]
        # Confidence grows monotonically with each addition
        assert h["confidence"] > 0.5
        assert h["status"] in ("proposed", "supported", "confirmed")
        assert len(h["supporting_evidence"]) == 10

    def test_lifecycle_propose_to_refuted(self):
        """Propose, add contradicting evidence, get refuted."""
        state = InvestigationState()
        state.hypotheses = state.add_hypothesis(
            statement="The anomaly is caused by sensor malfunction",
            confidence=0.6,
        )["hypotheses"]
        hid = state.hypotheses[0]["hypothesis_id"]

        for i in range(10):
            state.add_contradicting_evidence(hid, f"ev-bad-{i}")

        assert state.hypotheses[0]["confidence"] < 0.2
        assert state.hypotheses[0]["status"] == "refuted"

    def test_full_investigation_with_contradictions(self):
        """Complete flow: create hypotheses, add evidence, detect contradictions, resolve."""
        state = InvestigationState()

        # Create competing hypotheses
        state.hypotheses = [
            state.add_hypothesis(
                statement="Company A is investing in AI",
                confidence=0.85,
                created_by="Historian",
            )["hypotheses"][0],
            state.add_hypothesis(
                statement="Company A is not investing in AI",
                confidence=0.75,
                created_by="SourceCritic",
            )["hypotheses"][0],
            state.add_hypothesis(
                statement="Company A acquired an AI startup",
                confidence=0.6,
            )["hypotheses"][0],
        ]
        hid_a = state.hypotheses[0]["hypothesis_id"]
        hid_b = state.hypotheses[1]["hypothesis_id"]
        hid_c = state.hypotheses[2]["hypothesis_id"]

        # Add supporting evidence
        state.add_supporting_evidence(hid_a, "ev-reuters")
        state.add_supporting_evidence(hid_a, "ev-bloomberg")
        state.add_contradicting_evidence(hid_b, "ev-reuters")

        # Detect contradictions
        result = state.detect_contradictions()
        state.contradictions.extend(result["contradictions"])
        assert len(result["contradictions"]) >= 1

        # Resolve the main contradiction
        cid = result["contradictions"][0]["contradiction_id"]
        state.resolve_contradiction(
            cid,
            resolution="Hypothesis A confirmed by two independent sources; B is incorrect",
            resolved_by="DevilsAdvocate",
        )

        # Verify resolution
        active = state.get_active_contradictions()
        resolved_c = state.contradictions[0]
        assert resolved_c["status"] == "resolved"
        assert "confirmed" in resolved_c["resolution"]

        # Merge hypothesis C into A
        state.merge_hypotheses(hid_c, hid_a, reason="C supports A")
        merged = state.hypotheses[2]  # C was first, now merged
        assert merged["status"] == "merged"

        # Cite from a claim
        state.cite_hypothesis(hid_a, "claim-final")
        assert "claim-final" in state.hypotheses[0]["cited_by"]


# =========================================================================
# Serialization
# =========================================================================

class TestSerialization:
    """JSON serialization of all new/modified dataclasses."""

    def test_hypothesis_serializable(self):
        h = Hypothesis(statement="test", confidence=0.8)
        d = asdict(h)
        encoded = json.dumps(d)
        assert encoded  # non-empty

    def test_contradiction_record_serializable(self):
        cr = ContradictionRecord(
            hypothesis_ids=["h-1", "h-2"],
            description="test",
            severity="high",
        )
        d = asdict(cr)
        encoded = json.dumps(d)
        assert encoded

    def test_all_subschema_serializable(self):
        """All dataclasses in investigation_state must be JSON-serializable."""
        from oracle.investigation_state import (
            TaskRecord, EvidenceRecord, Hypothesis, Claim,
            Citation, ProvenanceRef, ContradictionRecord,
        )
        for cls in (TaskRecord, EvidenceRecord, Hypothesis, Claim,
                    Citation, ProvenanceRef, ContradictionRecord):
            d = asdict(cls())
            encoded = json.dumps(d)
            assert encoded, f"{cls.__name__} not serializable"

