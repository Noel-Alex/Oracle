"""Pydantic output schemas for all ORACLE specialist agents.

Each specialist produces a structured SpecialistOutput envelope containing
its analysis, evidence/provenance references, confidence scores, and any
specialist-specific payload data.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Shared types
# ---------------------------------------------------------------------------

class ProvenanceRef(BaseModel):
    """A reference to a source, claim, or tool result that supports a finding."""
    ref_id: str = Field(description="ID of the referenced artifact")
    ref_type: str = Field(description="source | claim | tool_result | corpus_file | url")
    excerpt: Optional[str] = Field(default=None, description="Quoted snippet supporting the finding")
    confidence_in_source: float = Field(ge=0.0, le=1.0, default=1.0)


class Finding(BaseModel):
    """A single analytical finding produced by any specialist."""
    finding_id: str
    statement: str = Field(description="The finding or observation")
    confidence: float = Field(ge=0.0, le=1.0, description="Confidence in this finding")
    reasoning: str = Field(description="How the specialist arrived at this finding")
    evidence: List[ProvenanceRef] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# SourceCritic schemas
# ---------------------------------------------------------------------------

class SourceReliability(str, Enum):
    HIGH = "high"
    MODERATE = "moderate"
    LOW = "low"
    VERY_LOW = "very_low"
    UNKNOWN = "unknown"


class SourceCredibilityAssessment(BaseModel):
    """Assessment of a single source's credibility."""
    source_id: str
    reliability: SourceReliability
    credibility_score: float = Field(ge=0.0, le=1.0)
    bias_indicators: List[str] = Field(default_factory=list)
    methodology_quality: Optional[str] = None
    author_credentials: Optional[str] = None
    publication_venue: Optional[str] = None
    conflict_of_interest: Optional[str] = None
    corroboration_sources: List[str] = Field(default_factory=list)
    reasoning: str = Field(description="Why this rating was assigned")


class SourceCriticOutput(BaseModel):
    """Complete output from the SourceCritic specialist."""
    source_assessments: List[SourceCredibilityAssessment]
    overall_evidence_quality: float = Field(ge=0.0, le=1.0)
    weak_links: List[str] = Field(
        default_factory=list,
        description="Source IDs that are unreliable or questionable",
    )
    recommendations: List[str] = Field(
        default_factory=list,
        description="Suggested additional sources to consult",
    )
    findings: List[Finding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Historian schemas
# ---------------------------------------------------------------------------

class TimelineEvent(BaseModel):
    """A single event placed on a historical timeline."""
    event_id: str
    date: Optional[str] = Field(description="ISO date or descriptive date string")
    description: str
    actors: List[str] = Field(default_factory=list)
    significance: str = Field(description="Why this event matters to the investigation")
    sources: List[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)


class HistoricalPattern(BaseModel):
    """A recurring historical pattern identified by the Historian."""
    pattern_id: str
    name: str
    description: str
    historical_examples: List[str] = Field(default_factory=list)
    relevance_to_current: str = Field(description="How this pattern applies to the current investigation")
    confidence: float = Field(ge=0.0, le=1.0)


class HistorianOutput(BaseModel):
    """Complete output from the Historian specialist."""
    timeline: List[TimelineEvent] = Field(default_factory=list)
    historical_patterns: List[HistoricalPattern] = Field(default_factory=list)
    context_summary: str = Field(description="Historical context relevant to the investigation")
    analogous_cases: List[Dict[str, Any]] = Field(default_factory=list)
    gaps_in_record: List[str] = Field(
        default_factory=list,
        description="Periods or aspects with insufficient historical data",
    )
    findings: List[Finding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Statistician schemas
# ---------------------------------------------------------------------------

class StatisticalTest(BaseModel):
    """A statistical test performed by the Statistician."""
    test_id: str
    test_type: str = Field(description="chi_squared, t_test, regression, bayesian, etc.")
    null_hypothesis: str
    result: str = Field(description="Statistical result (p-value, effect size, etc.)")
    significant: bool
    interpretation: str
    assumptions_checked: List[str] = Field(default_factory=list)
    assumptions_violated: List[str] = Field(default_factory=list)
    data_sources: List[str] = Field(default_factory=list)


class NumericalInsight(BaseModel):
    """A numerical or statistical insight."""
    insight_id: str
    statement: str
    supporting_data: Dict[str, Any] = Field(default_factory=dict)
    method: str = Field(description="How this insight was derived")
    confidence: float = Field(ge=0.0, le=1.0)


class StatisticianOutput(BaseModel):
    """Complete output from the Statistician specialist."""
    statistical_tests: List[StatisticalTest] = Field(default_factory=list)
    numerical_insights: List[NumericalInsight] = Field(default_factory=list)
    data_quality_assessment: str = Field(
        description="Assessment of data reliability for statistical analysis"
    )
    limitations: List[str] = Field(default_factory=list)
    findings: List[Finding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# DevilsAdvocate schemas
# ---------------------------------------------------------------------------

class AlternativeHypothesis(BaseModel):
    """An alternative explanation proposed by the DevilsAdvocate."""
    hypothesis_id: str
    statement: str
    plausibility: float = Field(ge=0.0, le=1.0, description="How plausible this alternative is")
    supporting_evidence: List[str] = Field(default_factory=list)
    contradicting_evidence: List[str] = Field(default_factory=list)
    what_would_confirm: str = Field(description="What evidence would strengthen this hypothesis")
    what_would_refute: str = Field(description="What evidence would falsify this hypothesis")


class LogicalFallacy(BaseModel):
    """A logical fallacy or cognitive bias identified in the investigation."""
    fallacy_id: str
    fallacy_type: str = Field(description="e.g. confirmation_bias, correlation_causation, selection_bias")
    location: str = Field(description="Where in the investigation this occurs")
    description: str
    severity: str = Field(description="low | medium | high | critical")
    impact_on_conclusion: str


class DevilsAdvocateOutput(BaseModel):
    """Complete output from the DevilsAdvocate specialist."""
    alternative_hypotheses: List[AlternativeHypothesis] = Field(default_factory=list)
    logical_fallacies: List[LogicalFallacy] = Field(default_factory=list)
    blind_spots: List[str] = Field(
        default_factory=list,
        description="Aspects the investigation has not adequately considered",
    )
    strongest_counterargument: Optional[str] = Field(
        default=None,
        description="The single strongest argument against the main conclusion",
    )
    findings: List[Finding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# PatternDetector schemas
# ---------------------------------------------------------------------------

class DetectedPattern(BaseModel):
    """A pattern detected across evidence or claims."""
    pattern_id: str
    pattern_type: str = Field(description="temporal, spatial, behavioral, linguistic, network, etc.")
    name: str
    description: str
    instances: List[str] = Field(
        default_factory=list,
        description="Evidence or claim IDs that exhibit this pattern",
    )
    strength: float = Field(ge=0.0, le=1.0, description="Pattern strength/confidence")
    significance: str = Field(description="Why this pattern matters to the investigation")
    possible_causes: List[str] = Field(default_factory=list)


class Anomaly(BaseModel):
    """An anomaly or outlier detected in the data."""
    anomaly_id: str
    description: str
    expected: str
    observed: str
    significance: str = Field(description="Why this anomaly is noteworthy")
    related_evidence: List[str] = Field(default_factory=list)


class PatternDetectorOutput(BaseModel):
    """Complete output from the PatternDetector specialist."""
    detected_patterns: List[DetectedPattern] = Field(default_factory=list)
    anomalies: List[Anomaly] = Field(default_factory=list)
    clusters: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Groups of related evidence/claims",
    )
    correlations: List[str] = Field(default_factory=list)
    findings: List[Finding] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# ReportWriter schemas
# ---------------------------------------------------------------------------

class ReportSection(BaseModel):
    """A section of the investigation report."""
    section_id: str
    title: str
    content: str
    sources: List[str] = Field(default_factory=list)
    confidence: float = Field(ge=0.0, le=1.0)
    section_type: str = Field(description="introduction | findings | analysis | conclusion | appendices")


class ReportWriterOutput(BaseModel):
    """Complete output from the ReportWriter specialist."""
    title: str
    executive_summary: str
    sections: List[ReportSection]
    key_findings: List[str] = Field(default_factory=list)
    uncertainties: List[str] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    citations: List[ProvenanceRef] = Field(default_factory=list)
    overall_confidence: float = Field(ge=0.0, le=1.0)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# Generic specialist envelope (returned by run() on any specialist)
# ---------------------------------------------------------------------------

class SpecialistOutput(BaseModel):
    """Generic envelope containing any specialist's structured output."""
    specialist_type: str = Field(description="source_critic | historian | statistician | devils_advocate | pattern_detector | report_writer")
    output: Dict[str, Any] = Field(description="The specialist-specific output model dump")
    findings: List[Finding] = Field(default_factory=list)
    run_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Runtime info: timestamps, model_used, tokens, etc.",
    )
