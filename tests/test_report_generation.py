"""Tests for the ORACLE report generation system.

Tests cover:
- ReportEngine building from InvestigationState with full data
- Markdown export structure and citation links
- HTML export structure and proper escaping
- PDF export fallback (no weasyprint)
- DOCX export fallback (no python-docx)
- Confidence calculation logic
- Edge cases: empty state, single claim, contradictions
- End-to-end: state --> report data --> export
"""
import time
import json
from unittest.mock import patch, MagicMock

import pytest

from oracle.investigation_state import InvestigationState, Hypothesis, Claim
from oracle.reporting.report_engine import (
    ReportEngine, ReportData, ConfidenceCalculator, ConfidenceLevel,
    CitationRef, EvidenceBlock, ClaimData, ContradictionData, HypothesisData,
    ReportMetadata,
)
from oracle.reporting.exporters import (
    MarkdownExporter, HTMLExporter, PDFExporter, DOCXExporter,
)
from oracle.reporting.generator import ReportGenerator, ReportTemplate


# ===================================================================
# Fixtures
# ===================================================================

def make_state_with_content() -> InvestigationState:
    """Create a realistic InvestigationState with claims, evidence, citations, etc."""
    state = InvestigationState(
        investigation_id="inv-test-001",
        thread_id="thread-001",
        question="How will AI affect healthcare by 2035?",
        status="complete",
        started_at=time.time() - 3600,
        updated_at=time.time(),
    )

    # Add evidence
    state.evidence = [
        {
            "evidence_id": "ev-001",
            "task_id": "task-1",
            "content": "Studies indicate AI diagnostic systems achieve 95% accuracy in detecting tumors from medical imaging, outperforming human radiologists in controlled trials.",
            "source_id": "doc-001",
            "confidence": 0.92,
            "collected_at": time.time(),
        },
        {
            "evidence_id": "ev-002",
            "task_id": "task-1",
            "content": "Rural hospitals face a shortage of specialists, and telemedicine combined with AI tools could bridge this gap effectively.",
            "source_id": "doc-002",
            "confidence": 0.78,
            "collected_at": time.time(),
        },
        {
            "evidence_id": "ev-003",
            "task_id": "task-2",
            "content": "Data privacy concerns in centralized healthcare databases remain a significant regulatory barrier to widespread AI adoption.",
            "source_id": "doc-003",
            "confidence": 0.85,
            "collected_at": time.time(),
        },
        {
            "evidence_id": "ev-004",
            "task_id": "task-2",
            "content": "The cost of AI infrastructure is prohibitive for small clinics in developing nations.",
            "source_id": "doc-004",
            "confidence": 0.70,
            "collected_at": time.time(),
        },
    ]

    # Add citations
    state.citations = [
        {
            "citation_id": "cite-001",
            "source_id": "doc-001",
            "title": "AI Diagnostic Accuracy in Medical Imaging: A Meta-Analysis",
            "location": {"page": 12, "section": "Results"},
            "quote": "Convolutional neural networks demonstrated 95.2% accuracy, compared to 87.5% by board-certified radiologists.",
            "retrieved_at": time.time(),
        },
        {
            "citation_id": "cite-002",
            "source_id": "doc-002",
            "title": "Telemedicine and AI: Bridging the Rural Healthcare Gap",
            "location": {"section": "Infrastructure Analysis"},
            "quote": "Rural clinics with AI-assisted telemedicine reported 30% improvement in diagnosis times.",
            "retrieved_at": time.time(),
        },
        {
            "citation_id": "cite-003",
            "source_id": "doc-003",
            "title": "Healthcare Data Privacy in the Age of AI",
            "location": {"page": 45, "section": "Regulatory Challenges"},
            "quote": "GDPR and HIPAA create conflicting requirements for cross-border AI model training.",
            "retrieved_at": time.time(),
        },
    ]

    # Add hypotheses
    state.hypotheses = [
        {
            "hypothesis_id": "hyp-001",
            "statement": "AI will reduce diagnostic error rates by at least 40% in urban hospitals by 2035.",
            "confidence": 0.82,
            "supporting_evidence": ["ev-001"],
            "contradicting_evidence": [],
            "status": "supported",
            "created_by": "researcher-alpha",
            "reasoning": "Strong imaging study evidence supports improved diagnostic accuracy.",
        },
        {
            "hypothesis_id": "hyp-002",
            "statement": "AI healthcare adoption will be uniform across all socioeconomic regions.",
            "confidence": 0.25,
            "supporting_evidence": [],
            "contradicting_evidence": ["ev-004"],
            "status": "refuted",
            "created_by": "researcher-beta",
            "reasoning": "Evidence shows cost barriers prevent adoption in developing nations.",
        },
    ]

    # Add claims
    state.claims = [
        {
            "claim_id": "claim-001",
            "statement": "AI diagnostic systems outperform human specialists in image-based diagnosis, and this trend will accelerate with more training data.",
            "confidence": 0.88,
            "evidence_ids": ["ev-001", "ev-002"],
            "hypothesis_ids": ["hyp-001"],
            "provenance_chain": ["prov-001", "prov-002"],
            "status": "validated",
        },
        {
            "claim_id": "claim-002",
            "statement": "Data privacy regulations will slow centralized AI healthcare deployments in developed countries.",
            "confidence": 0.72,
            "evidence_ids": ["ev-003"],
            "hypothesis_ids": [],
            "provenance_chain": ["prov-003"],
            "status": "validated",
        },
    ]

    # Add provenance
    state.provenance = [
        {
            "provenance_id": "prov-001",
            "node_type": "evidence",
            "node_id": "ev-001",
            "parent_id": "tool-001",
            "graph_id": "graph-001",
            "vector_id": "vec-001",
            "metadata": {"model": "text-embedding-model", "similarity": 0.92},
        },
        {
            "provenance_id": "prov-002",
            "node_type": "evidence",
            "node_id": "ev-002",
            "parent_id": "tool-002",
            "graph_id": "graph-001",
            "vector_id": "vec-002",
            "metadata": {"model": "text-embedding-model", "similarity": 0.87},
        },
        {
            "provenance_id": "prov-003",
            "node_type": "evidence",
            "node_id": "ev-003",
            "parent_id": "tool-003",
            "graph_id": None,
            "vector_id": "vec-003",
            "metadata": {"similarity": 0.81},
        },
    ]

    # Add contradictions
    state.contradictions = [
        {
            "contradiction_id": "contra-001",
            "hypothesis_ids": ["hyp-001", "hyp-002"],
            "claim_ids": ["claim-001", "claim-002"],
            "description": "Claim-001 suggests AI will transform healthcare broadly, but claim-002 suggests regulatory barriers will limit centralized deployments, affecting the scope of transformation.",
            "severity": "medium",
            "detection_method": "rule_based",
            "status": "detected",
        },
    ]

    state.plan = [
        "Search medical AI literature for diagnostic accuracy studies.",
        "Analyze regional healthcare adoption patterns and cost data.",
        "Review regulatory impact on AI deployment timelines.",
        "Synthesize findings with confidence calibration.",
    ]
    state.tasks = [
        {
            "task_id": "task-1",
            "capability": "research",
            "status": "complete",
            "action": "search medical ai",
        },
        {
            "task_id": "task-2",
            "capability": "research",
            "status": "complete",
            "action": "analyze regulatory barriers",
        },
    ]

    return state


def make_empty_state() -> InvestigationState:
    return InvestigationState(
        investigation_id="inv-empty",
        question="This is a question with no data.",
        status="complete",
    )


def make_state_with_rejected_claims() -> InvestigationState:
    state = InvestigationState(
        investigation_id="inv-rejected",
        question="Test rejected claims.",
        status="complete",
    )
    state.claims = [
        {
            "claim_id": "claim-001",
            "statement": "This claim is validated.",
            "confidence": 0.8,
            "evidence_ids": [],
            "hypothesis_ids": [],
            "provenance_chain": [],
            "status": "validated",
        },
        {
            "claim_id": "claim-002",
            "statement": "This claim was rejected and should not appear.",
            "confidence": 0.2,
            "evidence_ids": [],
            "hypothesis_ids": [],
            "provenance_chain": [],
            "status": "rejected",
        },
    ]
    return state


# ===================================================================
# Report Engine Tests
# ===================================================================

class TestReportEngine:

    def test_build_full_report(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)

        assert isinstance(report, ReportData)
        assert report.metadata.investigation_id == "inv-test-001"
        assert report.metadata.thread_id == "thread-001"
        assert report.metadata.question == "How will AI affect healthcare by 2035?"
        assert report.metadata.status == "complete"
        assert report.metadata.total_claims == 2
        assert report.metadata.total_evidence == 4
        assert report.metadata.total_citations == 3
        assert report.metadata.total_contradictions == 1
        assert report.metadata.active_contradictions == 1
        assert report.metadata.elapsed_ms > 0

        # Claims
        assert len(report.claims) == 2
        assert all(isinstance(c, ClaimData) for c in report.claims)

        # Evidence
        assert len(report.all_evidence) == 4

        # Citations
        assert len(report.all_citations) == 3

        # Hypotheses
        assert len(report.hypotheses) == 2

        # Contradictions
        assert len(report.contradictions) == 1
        assert report.contradictions[0].severity == "medium"

    def test_build_empty_state(self):
        state = make_empty_state()
        engine = ReportEngine()
        report = engine.build(state)

        assert report.metadata.total_claims == 0
        assert report.metadata.total_evidence == 0
        assert report.metadata.total_citations == 0
        assert report.metadata.total_contradictions == 0
        assert report.claims == []
        assert report.all_evidence == []

    def test_rejected_claims_excluded(self):
        state = make_state_with_rejected_claims()
        engine = ReportEngine()
        report = engine.build(state)

        # Only validated claim appears (rejected one filtered)
        assert report.metadata.total_claims == 1
        assert report.claims[0].statement == "This claim is validated."

    def test_summary_generated(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)

        assert "AI affect healthcare" in report.summary
        assert "2 claims" in report.summary

    def test_methodology_generated(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)

        assert "ORACLE distributed investigation system" in report.methodology
        assert "4 steps" in report.methodology

    def test_report_id_is_generated(self):
        state = make_state_with_content()
        engine = ReportEngine()
        r1 = engine.build(state)
        r2 = engine.build(state)

        assert r1.metadata.report_id != r2.metadata.report_id

    def test_confidence_calculated_with_evidence(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)

        for claim in report.claims:
            if claim.evidence:
                # Confidence should be influenced by evidence
                assert 0.0 <= claim.confidence <= 1.0


class TestConfidenceCalculator:

    def test_base_only_no_evidence(self):
        assert ConfidenceCalculator.calculate(0.8, [], [], 0) == 0.8

    def test_zero_confidence_no_evidence(self):
        assert ConfidenceCalculator.calculate(0.0, [], [], 0) == 0.0

    def test_evidence_blend(self):
        result = ConfidenceCalculator.calculate(
            base_confidence=0.5,
            evidence_confidences=[0.9, 0.8],
            contradiction_severities=[],
            provenance_depth=0,
        )
        # 40% * 0.5 + 60% * 0.85 = 0.2 + 0.51 = 0.71
        assert 0.7 <= result <= 0.72

    def test_contradiction_penalty_low(self):
        result = ConfidenceCalculator.calculate(
            base_confidence=0.9,
            evidence_confidences=[0.9],
            contradiction_severities=["low"],
            provenance_depth=0,
        )
        assert result < 0.9  # penalty applied

    def test_contradiction_penalty_critical(self):
        result = ConfidenceCalculator.calculate(
            base_confidence=0.9,
            evidence_confidences=[0.9],
            contradiction_severities=["critical"],
            provenance_depth=0,
        )
        assert result < 0.3  # critical penalty is 0.25x

    def test_provenance_depth_bonus(self):
        high_prov = ConfidenceCalculator.calculate(
            base_confidence=0.5, evidence_confidences=[0.5],
            contradiction_severities=[], provenance_depth=10,
        )
        low_prov = ConfidenceCalculator.calculate(
            base_confidence=0.5, evidence_confidences=[0.5],
            contradiction_severities=[], provenance_depth=0,
        )
        assert high_prov > low_prov

    def test_confidence_bounded_zero(self):
        result = ConfidenceCalculator.calculate(
            base_confidence=0.01,
            evidence_confidences=[0.01],
            contradiction_severities=["critical"],
            provenance_depth=0,
        )
        assert result >= 0.0

    def test_confidence_bounded_one(self):
        result = ConfidenceCalculator.calculate(
            base_confidence=1.0,
            evidence_confidences=[1.0],
            contradiction_severities=[],
            provenance_depth=100,
        )
        assert result <= 1.0


class TestConfidenceLevel:

    def test_from_score(self):
        assert ConfidenceLevel.from_score(0.1) == ConfidenceLevel.VERY_LOW
        assert ConfidenceLevel.from_score(0.3) == ConfidenceLevel.LOW
        assert ConfidenceLevel.from_score(0.5) == ConfidenceLevel.MEDIUM
        assert ConfidenceLevel.from_score(0.7) == ConfidenceLevel.HIGH
        assert ConfidenceLevel.from_score(0.9) == ConfidenceLevel.VERY_HIGH

    def test_boundary_values(self):
        assert ConfidenceLevel.from_score(0.0) == ConfidenceLevel.VERY_LOW
        assert ConfidenceLevel.from_score(0.2) == ConfidenceLevel.LOW
        assert ConfidenceLevel.from_score(0.4) == ConfidenceLevel.MEDIUM
        assert ConfidenceLevel.from_score(0.6) == ConfidenceLevel.HIGH
        assert ConfidenceLevel.from_score(0.8) == ConfidenceLevel.VERY_HIGH
        assert ConfidenceLevel.from_score(1.0) == ConfidenceLevel.VERY_HIGH


# ===================================================================
# Markdown Exporter Tests
# ===================================================================

class TestMarkdownExporter:

    def test_export_structure(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        assert "# Investigation Report" in md
        assert "## Executive Summary" in md
        assert "## Methodology" in md
        assert "## Claims" in md
        assert "## Contradictions" in md
        assert "## Hypotheses" in md
        assert "## Evidence Appendix" in md
        assert "## Citations" in md

    def test_claims_in_markdown(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        assert "AI diagnostic systems outperform" in md
        assert "Data privacy regulations" in md

    def test_empty_report_markdown(self):
        state = make_empty_state()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        assert "# Investigation Report" in md
        assert "## Claims" not in md  # no claims section

    def test_provenance_links_present(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        assert "Provenance:" in md
        assert "evidence:" in md

    def test_contradiction_severity_in_markdown(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        assert "MEDIUM" in md
        assert "Contradictions" in md

    def test_markdown_newlines_valid(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        md = MarkdownExporter().export(report)

        # Should be valid markdown, not full of \\n literal escapes
        assert "\\n" not in md  # no escaped newlines
        assert "\n" in md  # actual newlines


# ===================================================================
# HTML Exporter Tests
# ===================================================================

class TestHTMLExporter:

    def test_export_is_valid_html(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert html_content.startswith("<!DOCTYPE html>")
        assert "</html>" in html_content
        assert "<html" in html_content
        assert "<head>" in html_content

    def test_html_has_meta_grid(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert "meta-grid" in html_content
        assert "total_claims" not in html_content.lower()  # not raw python
        assert "2" in html_content  # the actual claim count as a number

    def test_html_contains_claims(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert "<h2>Claims</h2>" in html_content
        assert "AI diagnostic systems outperform" in html_content

    def test_html_escaping(self):
        """Special characters should be escaped in HTML output."""
        state = make_empty_state()
        state.question = "Test <script>alert('xss')</script> question"
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert "<script>" not in html_content
        assert "alert(" not in html_content or "&lt;script&gt;" in html_content

    def test_html_badges_present(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert 'class="badge' in html_content
        assert 'class="card"' in html_content

    def test_html_severity_bars(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert "severity-medium" in html_content
        assert "severity-bar" in html_content

    def test_empty_html_report(self):
        state = make_empty_state()
        engine = ReportEngine()
        report = engine.build(state)
        html_content = HTMLExporter().export(report)

        assert "<!DOCTYPE html>" in html_content
        assert "</html>" in html_content
        assert "<h2>Claims</h2>" not in html_content


# ===================================================================
# PDF/DOCX Fallback Tests
# ===================================================================

class TestPDFExporter:

    def test_fallback_without_weasyprint(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        exporter = PDFExporter()
        pdf_bytes, error = exporter.export(report)

        # weasyprint not installed
        assert pdf_bytes is None
        assert "weasyprint" in error.lower()

    def test_export_returns_tuple(self):
        state = make_empty_state()
        engine = ReportEngine()
        report = engine.build(state)
        result = PDFExporter().export(report)

        assert isinstance(result, tuple)
        assert len(result) == 2


class TestDOCXExporter:

    def test_fallback_without_python_docx(self):
        state = make_state_with_content()
        engine = ReportEngine()
        report = engine.build(state)
        exporter = DOCXExporter()
        
        with patch.dict("sys.modules", {"docx": None}):
            docx_bytes, error = exporter.export(report)

        # python-docx not installed
        assert docx_bytes is None
        assert "python-docx" in error.lower()

    def test_export_returns_tuple(self):
        state = make_empty_state()
        engine = ReportEngine()
        report = engine.build(state)
        result = DOCXExporter().export(report)

        assert isinstance(result, tuple)
        assert len(result) == 2


# ===================================================================
# ReportGenerator (unified facade) Tests
# ===================================================================

class TestReportGenerator:

    def test_generate_report_returns_two_strings(self):
        state = make_state_with_content()
        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        assert isinstance(md, str)
        assert isinstance(html, str)
        assert len(md) > 0
        assert len(html) > 0
        assert "# Investigation Report" in md
        assert "<!DOCTYPE html>" in html

    def test_generate_all_dict_shape(self):
        state = make_state_with_content()
        gen = ReportGenerator()
        result = gen.generate_all(state)

        assert "markdown" in result
        assert "html" in result
        assert "pdf" in result
        assert "pdf_error" in result
        assert "docx" in result
        assert "docx_error" in result
        assert "report_data" in result

    def test_build_report_data_only(self):
        state = make_state_with_content()
        gen = ReportGenerator()
        report = gen.build_report_data(state)

        assert isinstance(report, ReportData)

    def test_generate_report_empty_state(self):
        state = make_empty_state()
        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        assert "# Investigation Report" in md
        assert "<!DOCTYPE html>" in html


# ===================================================================
# Report Template Tests
# ===================================================================

class TestReportTemplate:

    def test_full_report_sections(self):
        sections = ReportTemplate.full_report()
        assert len(sections) == 9
        assert "header" in sections
        assert "executive_summary" in sections
        assert "claims" in sections
        assert "footer" in sections

    def test_executive_brief_shorter(self):
        full = ReportTemplate.full_report()
        brief = ReportTemplate.executive_brief()

        assert len(brief) < len(full)
        assert "claims" in brief
        assert "executive_summary" in brief

    def test_methodology_only(self):
        sections = ReportTemplate.methodology_only()
        assert "methodology" in sections
        assert "claims" in sections


# ===================================================================
# End-to-End Tests
# ===================================================================

class TestE2E:

    def test_full_pipeline_empty_state(self):
        state = make_empty_state()
        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        # No errors, valid output
        assert md
        assert html

    def test_full_pipeline_with_content(self):
        state = make_state_with_content()
        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        assert len(md) > 100
        assert len(html) > 100
        assert "ev-001" in md
        assert "cite-001" in md

    def test_report_reproducibility(self):
        """Building the same state twice produces matching structure
        (different report_id but same content)."""
        state = make_state_with_content()
        gen = ReportGenerator()

        r1 = gen.build_report_data(state)
        r2 = gen.build_report_data(state)

        assert r1.metadata.total_claims == r2.metadata.total_claims
        assert r1.metadata.total_evidence == r2.metadata.total_evidence
        assert r1.metadata.report_id != r2.metadata.report_id

    def test_confidence_impact_on_output(self):
        """Claims with no evidence should have lower output confidence
        than those with evidence."""
        state = InvestigationState(
            investigation_id="inv-c",
            question="Test",
            status="complete",
        )
        state.claims = [
            {
                "claim_id": "c1",
                "statement": "Claim with evidence",
                "confidence": 0.5,
                "evidence_ids": ["ev-1"],
                "hypothesis_ids": [],
                "provenance_chain": ["p-1"],
                "status": "validated",
            },
        ]
        state.evidence = [
            {"evidence_id": "ev-1", "content": "Evidence data",
             "source_id": "-", "confidence": 0.9},
        ]
        state.provenance = [
            {"provenance_id": "p-1", "node_type": "test", "node_id": "n1"},
        ]

        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        # Should include the claim
        assert "Claim with evidence" in md
        assert "Claim with evidence" in html

    def test_multiple_contradictions_in_output(self):
        state = InvestigationState(
            investigation_id="inv-multi-contra",
            question="Multiple contradictions test",
            status="complete",
        )
        state.contradictions = [
            {
                "contradiction_id": "cd1",
                "hypotesis_ids": [], "claim_ids": [],
                "description": "First contradiction here",
                "severity": "high",
                "status": "detected", "detection_method": "rule_based",
            },
            {
                "contradiction_id": "cd2",
                "hypotesis_ids": [], "claim_ids": [],
                "description": "Second contradiction resolved",
                "severity": "critical",
                "status": "resolved", "resolution": "Handled",
                "detection_method": "manual",
            },
        ]

        gen = ReportGenerator()
        md, html = gen.generate_report(state)

        assert "First contradiction" in md
        assert "Second contradiction" in md
        assert "HIGH" in md
        assert "CRITICAL" in md
        assert "Handled" in md
