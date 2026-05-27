"""Tests for ORACLE specialist investigation agents.

Covers:
- Base class behavior (mock mode, error handling, prompt building)
- Each specialist: successful run, structured output, provenance
- Registry functions (get_specialist, list_specialists)
- Schema validation for all output types
"""

from __future__ import annotations

import pytest
import asyncio

from oracle.agent.specialists import (
    BaseSpecialist,
    SourceCritic,
    Historian,
    Statistician,
    DevilsAdvocate,
    PatternDetector,
    ReportWriter,
    get_specialist,
    list_specialists,
    SPECIALIST_REGISTRY,
    SPECIALIST_PERMISSIONS,
    ToolPermission,
    SpecialistResult,
)
from oracle.agent.specialist_schemas import (
    Finding,
    ProvenanceRef,
    SourceCriticOutput,
    SourceReliability,
    SourceCredibilityAssessment,
    HistorianOutput,
    StatisticianOutput,
    DevilsAdvocateOutput,
    PatternDetectorOutput,
    ReportWriterOutput,
    SpecialistOutput,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

SAMPLE_CONTEXT = {
    "question": "What is the relationship between Company X and the regulatory investigation?",
    "evidence": [
        {"evidence_id": "ev-001", "content": "Company X received a subpoena in March 2025."},
        {"evidence_id": "ev-002", "content": "CEO of Company X denied any wrongdoing."},
        {"evidence_id": "ev-003", "content": "Whistleblower documents filed with SEC."},
    ],
    "claims": [
        {"claim_id": "cl-001", "statement": "Company X violated securities regulations."},
        {"claim_id": "cl-002", "statement": "The investigation is politically motivated."},
    ],
}


# ---------------------------------------------------------------------------
# Schema validation tests
# ---------------------------------------------------------------------------

class TestFindingSchema:
    def test_create_finding(self):
        f = Finding(
            finding_id="test-001",
            statement="Test finding",
            confidence=0.8,
            reasoning="Based on evidence analysis",
        )
        assert f.confidence == 0.8
        assert f.evidence == []
        assert f.tags == []

    def test_finding_with_evidence(self):
        ref = ProvenanceRef(
            ref_id="src-001",
            ref_type="source",
            excerpt="Quoted passage",
            confidence_in_source=0.9,
        )
        f = Finding(
            finding_id="test-002",
            statement="Finding with evidence",
            confidence=0.7,
            reasoning="Reasoning",
            evidence=[ref],
            tags=["bias", "verification"],
        )
        assert len(f.evidence) == 1
        assert f.evidence[0].ref_id == "src-001"
        assert len(f.tags) == 2


class TestSourceCriticOutputSchema:
    def test_minimal(self):
        out = SourceCriticOutput(
            source_assessments=[],
            overall_evidence_quality=0.5,
        )
        assert out.overall_evidence_quality == 0.5
        assert out.findings == []

    def test_full(self):
        assessment = SourceCredibilityAssessment(
            source_id="src-001",
            reliability=SourceReliability.MODERATE,
            credibility_score=0.65,
            bias_indicators=["selective reporting"],
            reasoning="Mixed signals",
        )
        out = SourceCriticOutput(
            source_assessments=[assessment],
            overall_evidence_quality=0.6,
            weak_links=["src-003"],
            recommendations=["Check independent sources"],
            findings=[],
        )
        assert len(out.source_assessments) == 1
        assert out.source_assessments[0].reliability == SourceReliability.MODERATE


class TestHistorianOutputSchema:
    def test_minimal(self):
        out = HistorianOutput(context_summary="Summary")
        assert out.timeline == []
        assert out.historical_patterns == []


class TestStatisticianOutputSchema:
    def test_minimal(self):
        out = StatisticianOutput(data_quality_assessment="Adequate data")
        assert out.statistical_tests == []
        assert out.numerical_insights == []


class TestDevilsAdvocateOutputSchema:
    def test_minimal(self):
        out = DevilsAdvocateOutput()
        assert out.alternative_hypotheses == []
        assert out.logical_fallacies == []
        assert out.findings == []


class TestPatternDetectorOutputSchema:
    def test_minimal(self):
        out = PatternDetectorOutput()
        assert out.detected_patterns == []
        assert out.anomalies == []


class TestReportWriterOutputSchema:
    def test_minimal(self):
        out = ReportWriterOutput(
            title="Test Report",
            executive_summary="Summary",
            sections=[],
            overall_confidence=0.5,
        )
        assert out.overall_confidence == 0.5
        assert out.citations == []


# ---------------------------------------------------------------------------
# Registry tests
# ---------------------------------------------------------------------------

class TestRegistry:
    def test_list_specialists(self):
        names = list_specialists()
        assert set(names) == {
            "SourceCritic", "Historian", "Statistician",
            "DevilsAdvocate", "PatternDetector", "ReportWriter",
        }

    def test_get_specialist_by_name(self):
        for name in SPECIALIST_REGISTRY:
            specialist = get_specialist(name)
            assert isinstance(specialist, BaseSpecialist)
            assert type(specialist).__name__ == name

    def test_get_specialist_invalid_raises(self):
        with pytest.raises(ValueError, match="Unknown specialist"):
            get_specialist("NonExistentSpecialist")

    def test_permissions_registered_for_all(self):
        for name in SPECIALIST_REGISTRY:
            assert name in SPECIALIST_PERMISSIONS, f"{name} missing permissions"
            perms = SPECIALIST_PERMISSIONS[name]
            assert len(perms) > 0, f"{name} has empty permissions"
            # All permissions should be valid tool names
            valid_tools = ToolPermission.all_tools()
            for p in perms:
                assert p in valid_tools, f"{name} has invalid permission: {p}"

    def test_tool_permission_enum(self):
        all_tools = ToolPermission.all_tools()
        assert len(all_tools) == 8
        assert "model_call" in all_tools


# ---------------------------------------------------------------------------
# Base class behavior tests
# ---------------------------------------------------------------------------

class TestBaseSpecialistBehavior:
    def test_role_prompt_is_set(self):
        for specialist_cls in SPECIALIST_REGISTRY.values():
            assert specialist_cls.ROLE_PROMPT, f"{specialist_cls.__name__} has empty ROLE_PROMPT"

    def test_specialist_type_is_set(self):
        for specialist_cls in SPECIALIST_REGISTRY.values():
            assert specialist_cls.specialist_type, f"{specialist_cls.__name__} has empty specialist_type"

    def test_allowed_tools_set_on_init(self):
        for name, cls in SPECIALIST_REGISTRY.items():
            s = cls()
            assert s._allowed_tools == SPECIALIST_PERMISSIONS[name]

    def test_custom_allowed_tools(self):
        sc = SourceCritic(allowed_tools=["model_call"])
        assert sc._allowed_tools == ["model_call"]

    def test_build_user_prompt_includes_question(self):
        sc = SourceCritic()
        prompt = sc._build_user_prompt({"question": "Test question"})
        assert "Test question" in prompt

    def test_build_user_prompt_includes_evidence(self):
        sc = SourceCritic()
        ctx = {
            "question": "Q",
            "evidence": [{"evidence_id": "ev-1", "content": "Evidence text"}],
        }
        prompt = sc._build_user_prompt(ctx)
        assert "Evidence text" in prompt
        assert "ev-1" in prompt

    def test_build_user_prompt_includes_claims(self):
        sc = SourceCritic()
        ctx = {
            "question": "Q",
            "claims": [{"claim_id": "cl-1", "statement": "Claim text"}],
        }
        prompt = sc._build_user_prompt(ctx)
        assert "Claim text" in prompt
        assert "cl-1" in prompt

    def test_task_class_mapping(self):
        sc = SourceCritic()
        assert sc._get_task_class() == "source_criticism"

        st = Statistician()
        assert st._get_task_class() == "numerical_statistical_reasoning"

        rw = ReportWriter()
        assert rw._get_task_class() == "report_writing"


# ---------------------------------------------------------------------------
# Async specialist run tests -- at least one successful run per specialist
# ---------------------------------------------------------------------------

class TestSourceCriticRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        sc = SourceCritic()
        result = await sc.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "SourceCritic"
        assert isinstance(result.output, SourceCriticOutput)
        assert result.error is None
        assert "elapsed_ms" in result.run_metadata
        assert result.run_metadata["model_used"] == "mock"

    @pytest.mark.asyncio
    async def test_run_empty_context(self):
        sc = SourceCritic()
        result = await sc.run(question="")
        assert result.success is True
        assert isinstance(result.output, SourceCriticOutput)


class TestHistorianRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        h = Historian()
        result = await h.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "Historian"
        assert isinstance(result.output, HistorianOutput)
        assert result.error is None


class TestStatisticianRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        st = Statistician()
        result = await st.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "Statistician"
        assert isinstance(result.output, StatisticianOutput)
        assert result.error is None


class TestDevilsAdvocateRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        da = DevilsAdvocate()
        result = await da.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "DevilsAdvocate"
        assert isinstance(result.output, DevilsAdvocateOutput)
        assert result.error is None


class TestPatternDetectorRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        pd = PatternDetector()
        result = await pd.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "PatternDetector"
        assert isinstance(result.output, PatternDetectorOutput)
        assert result.error is None


class TestReportWriterRun:
    @pytest.mark.asyncio
    async def test_successful_run(self):
        rw = ReportWriter()
        result = await rw.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.specialist_name == "ReportWriter"
        assert isinstance(result.output, ReportWriterOutput)
        assert result.error is None

    @pytest.mark.asyncio
    async def test_run_with_claims(self):
        rw = ReportWriter()
        result = await rw.run(**SAMPLE_CONTEXT)
        assert result.success is True
        assert result.output.title != ""
        assert result.output.executive_summary != ""


# ---------------------------------------------------------------------------
# SpecialistOutput envelope test
# ---------------------------------------------------------------------------

class TestSpecialistOutputEnvelope:
    def test_envelope_creation(self):
        envelope = SpecialistOutput(
            specialist_type="source_critic",
            output={"score": 0.8},
            findings=[Finding(
                finding_id="f1",
                statement="Test",
                confidence=0.9,
                reasoning="Because",
            )],
        )
        assert envelope.specialist_type == "source_critic"
        assert len(envelope.findings) == 1
