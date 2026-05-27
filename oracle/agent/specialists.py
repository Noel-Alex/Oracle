"""Base class and implementations for ORACLE specialist investigation agents.

Each specialist has:
- A clear role prompt defining its perspective and analytical approach
- Defined tool permissions indicating which tools it can call
- Structured output via Pydantic models from oracle/agent/specialist_schemas.py
- Evidence/provenance reference support in all outputs

Specialists are designed to be called by the investigation orchestrator
and integrate with the model router for LLM-powered analysis.
"""

from __future__ import annotations

import abc
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from .specialist_schemas import (
    DevilsAdvocateOutput,
    Finding,
    HistorianOutput,
    PatternDetectorOutput,
    ProvenanceRef,
    ReportWriterOutput,
    SourceCredibilityAssessment,
    SourceCriticOutput,
    SourceReliability,
    SpecialistOutput,
    StatisticianOutput,
)

logger = logging.getLogger("oracle.agent.specialists")


# ---------------------------------------------------------------------------
# Tool permission definitions
# ---------------------------------------------------------------------------

class ToolPermission:
    """Defines which tools a specialist is allowed to call."""
    # Core analysis tools
    GRAPH_SEARCH = "graph_search"
    VECTOR_SEARCH = "vector_search"
    ENTITY_LOOKUP = "entity_lookup"
    CLAIM_TRACE = "claim_trace"
    SOURCE_FETCH = "source_fetch"
    CONTRADICTION_CHECK = "contradiction_check"
    MODEL_CALL = "model_call"
    REPORT_NOTE = "report_note"

    @classmethod
    def all_tools(cls) -> List[str]:
        return [
            cls.GRAPH_SEARCH,
            cls.VECTOR_SEARCH,
            cls.ENTITY_LOOKUP,
            cls.CLAIM_TRACE,
            cls.SOURCE_FETCH,
            cls.CONTRADICTION_CHECK,
            cls.MODEL_CALL,
            cls.REPORT_NOTE,
        ]


# ---------------------------------------------------------------------------
# Permission presets per specialist
# ---------------------------------------------------------------------------

SPECIALIST_PERMISSIONS: Dict[str, List[str]] = {
    "SourceCritic": [
        ToolPermission.SOURCE_FETCH,
        ToolPermission.ENTITY_LOOKUP,
        ToolPermission.CLAIM_TRACE,
        ToolPermission.CONTRADICTION_CHECK,
        ToolPermission.MODEL_CALL,
    ],
    "Historian": [
        ToolPermission.GRAPH_SEARCH,
        ToolPermission.VECTOR_SEARCH,
        ToolPermission.ENTITY_LOOKUP,
        ToolPermission.SOURCE_FETCH,
        ToolPermission.MODEL_CALL,
    ],
    "Statistician": [
        ToolPermission.GRAPH_SEARCH,
        ToolPermission.VECTOR_SEARCH,
        ToolPermission.ENTITY_LOOKUP,
        ToolPermission.MODEL_CALL,
    ],
    "DevilsAdvocate": [
        ToolPermission.GRAPH_SEARCH,
        ToolPermission.VECTOR_SEARCH,
        ToolPermission.CLAIM_TRACE,
        ToolPermission.CONTRADICTION_CHECK,
        ToolPermission.MODEL_CALL,
    ],
    "PatternDetector": [
        ToolPermission.GRAPH_SEARCH,
        ToolPermission.VECTOR_SEARCH,
        ToolPermission.CLAIM_TRACE,
        ToolPermission.MODEL_CALL,
    ],
    "ReportWriter": [
        ToolPermission.GRAPH_SEARCH,
        ToolPermission.VECTOR_SEARCH,
        ToolPermission.ENTITY_LOOKUP,
        ToolPermission.CLAIM_TRACE,
        ToolPermission.SOURCE_FETCH,
        ToolPermission.MODEL_CALL,
        ToolPermission.REPORT_NOTE,
    ],
}


# ---------------------------------------------------------------------------
# Base class
# ---------------------------------------------------------------------------

@dataclass
class SpecialistResult:
    """Result of running any specialist agent."""
    specialist_name: str
    success: bool
    output: Any  # Specialist-specific Pydantic model
    findings: List[Finding] = field(default_factory=list)
    provenance: List[ProvenanceRef] = field(default_factory=list)
    error: Optional[str] = None
    run_metadata: Dict[str, Any] = field(default_factory=dict)


class BaseSpecialist(abc.ABC):
    """Abstract base for all ORACLE specialist investigation agents.

    Subclasses define:
    - ROLE_PROMPT: System prompt that shapes the specialist's analytical lens
    - specialist_type: Identifier used in output schemas
    - output_class: The Pydantic model for structured output

    Tool permissions come from SPECIALIST_PERMISSIONS above.
    """

    ROLE_PROMPT: str = ""
    specialist_type: str = ""
    output_class: type = object

    def __init__(
        self,
        model_router: Optional[Any] = None,
        tool_registry: Optional[Any] = None,
        allowed_tools: Optional[List[str]] = None,
    ):
        self._model_router = model_router
        self._tool_registry = tool_registry
        self._allowed_tools = allowed_tools or SPECIALIST_PERMISSIONS.get(
            type(self).__name__, []
        )
        logger.info(
            "%s initialized with tools=%s",
            type(self).__name__,
            self._allowed_tools,
        )

    @abc.abstractmethod
    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        """Build the full system prompt combining role + context."""
        ...

    @abc.abstractmethod
    def parse_model_response(
        self,
        response_text: str,
        context: Dict[str, Any],
    ) -> Any:
        """Parse the model's text response into the specialist's output model."""
        ...

    async def run(
        self,
        question: str,
        context: Optional[Dict[str, Any]] = None,
        evidence: Optional[List[Dict[str, Any]]] = None,
        claims: Optional[List[Dict[str, Any]]] = None,
        **kwargs: Any,
    ) -> SpecialistResult:
        """Execute the specialist's analysis workflow.

        Parameters
        ----------
        question :
            The investigation question to analyze.
        context :
            Additional context (prior findings, sources, etc.).
        evidence :
            List of evidence dicts from prior investigation steps.
        claims :
            List of claim dicts to evaluate.
        **kwargs :
            Specialist-specific parameters passed through to the
            system prompt builder and model call.
        """
        ctx = context or {}
        ctx.update({
            "question": question,
            "evidence": evidence or [],
            "claims": claims or [],
            **kwargs,
        })

        start_time = time.monotonic()
        try:
            # Build prompts
            system_prompt = self.build_system_prompt(ctx)
            user_prompt = self._build_user_prompt(ctx)

            # Call model
            response_text, model_meta = await self._call_model(
                system_prompt, user_prompt, ctx
            )

            # Parse response into structured output
            parsed = self.parse_model_response(response_text, ctx)

            # Extract findings from the parsed output
            findings = self._extract_findings(parsed, question)

            elapsed_ms = (time.monotonic() - start_time) * 1000
            run_meta = {
                "elapsed_ms": elapsed_ms,
                **model_meta,
                "allowed_tools": self._allowed_tools,
            }

            return SpecialistResult(
                specialist_name=type(self).__name__,
                success=True,
                output=parsed,
                findings=findings,
                provenance=self._extract_provenance(parsed),
                run_metadata=run_meta,
            )

        except Exception as exc:
            logger.error(
                "%s.run failed: %s", type(self).__name__, exc, exc_info=True
            )
            elapsed_ms = (time.monotonic() - start_time) * 1000
            return SpecialistResult(
                specialist_name=type(self).__name__,
                success=False,
                output=None,
                error=str(exc),
                run_metadata={"elapsed_ms": elapsed_ms},
            )

    async def _call_model(
        self,
        system_prompt: str,
        user_prompt: str,
        context: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any]]:
        """Call the model router with the given prompts.

        If no model router is configured, returns a placeholder response
        from _mock_analysis so that tests and local fallback still work.

        Returns (response_text, metadata_dict).
        """
        if self._model_router is None:
            logger.info(
                "%s: no model router; using mock analysis",
                type(self).__name__,
            )
            return await self._mock_analysis(system_prompt, user_prompt, context)

        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ]

        task_class = self._get_task_class()
        resp = await self._model_router.route(
            task_description=f"{type(self).__name__}: {context.get('question', '')}",
            messages=messages,
            task_class=task_class,
        )

        response_text = ""
        if resp.choices:
            response_text = resp.choices[0].message.content
        model_meta = {}
        if resp.model_used:
            model_meta["model_used"] = resp.model_used
        if resp.usage:
            model_meta["tokens"] = resp.usage.total_tokens

        return response_text, model_meta

    async def _mock_analysis(
        self,
        system_prompt: str,
        user_prompt: str,
        context: Dict[str, Any],
    ) -> tuple[str, Dict[str, Any]]:
        """Generate a mock analysis when no model router is available.

        Used for testing, local development, and fallback scenarios.
        Delegates to _generate_mock_output on the subclass.
        """
        output = await self._generate_mock_output(context)
        return output, {"model_used": "mock", "tokens": 0}

    @abc.abstractmethod
    async def _generate_mock_output(
        self, context: Dict[str, Any]
    ) -> str:
        """Generate mock output for testing when no LLM is available.

        Subclasses should return a text representation of what their
        parse_model_response method expects.
        """
        ...

    def _build_user_prompt(self, context: Dict[str, Any]) -> str:
        """Build the user-side prompt with investigation context."""
        parts = [
            f"Investigation Question: {context['question']}",
        ]

        if context.get("evidence"):
            parts.append("\n--- Evidence ---")
            for i, ev in enumerate(context["evidence"]):
                ev_id = ev.get("evidence_id", f"ev-{i}")
                content = ev.get("content", str(ev))
                parts.append(f"[{ev_id}] {content}")

        if context.get("claims"):
            parts.append("\n--- Claims to Evaluate ---")
            for i, cl in enumerate(context["claims"]):
                cl_id = cl.get("claim_id", f"claim-{i}")
                statement = cl.get("statement", str(cl))
                parts.append(f"[{cl_id}] {statement}")

        for key, value in context.items():
            if key not in ("question", "evidence", "claims"):
                parts.append(f"\n--- {key} ---")
                parts.append(str(value))

        parts.append("\nProvide your analysis in structured form.")
        return "\n".join(parts)

    def _get_task_class(self) -> str:
        """Map specialist to model router task class."""
        mapping = {
            "SourceCritic": "source_criticism",
            "Historian": "complex_reasoning",
            "Statistician": "numerical_statistical_reasoning",
            "DevilsAdvocate": "complex_reasoning",
            "PatternDetector": "complex_reasoning",
            "ReportWriter": "report_writing",
        }
        return mapping.get(type(self).__name__, "complex_reasoning")

    def _extract_findings(
        self, parsed: Any, question: str
    ) -> List[Finding]:
        """Extract Finding list from parsed output if available."""
        if hasattr(parsed, "findings") and parsed.findings:
            return parsed.findings
        return []

    def _extract_provenance(self, parsed: Any) -> List[ProvenanceRef]:
        """Extract provenance references from parsed output."""
        refs = []
        if hasattr(parsed, "source_assessments"):
            for sa in getattr(parsed, "source_assessments", []):
                refs.append(ProvenanceRef(
                    ref_id=sa.source_id,
                    ref_type="source",
                    confidence_in_source=sa.credibility_score,
                ))
        if hasattr(parsed, "citations"):
            for c in getattr(parsed, "citations", []):
                if isinstance(c, ProvenanceRef):
                    refs.append(c)
        return refs


# ---------------------------------------------------------------------------
# SourceCritic specialist
# ---------------------------------------------------------------------------

class SourceCritic(BaseSpecialist):
    """Evaluates source credibility, detects bias, and assesses evidence quality.

    Tool permissions: source_fetch, entity_lookup, claim_trace,
    contradiction_check, model_call
    """

    specialist_type = "source_critic"
    output_class = SourceCriticOutput

    ROLE_PROMPT = """You are a Source Critic — an expert in evaluating the credibility, reliability, and potential bias of information sources.

Your job:
1. Assess each source's reliability using standard criteria (author credentials, publication venue, methodology, peer review, conflicts of interest).
2. Identify bias indicators, including ideological slant, selective reporting, and funding conflicts.
3. Cross-reference sources against each other to find corroboration or contradiction.
4. Rate overall evidence quality and flag weak links in the evidence chain.
5. Recommend additional sources that could strengthen or challenge the current evidence base.

Be rigorous, skeptical, and evidence-based. Flag uncertainty when it exists rather than forcing confident judgments on thin evidence."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nAnalyze the following investigation context:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> SourceCriticOutput:
        # For now, produce a minimal structured output from the text
        # In production, this would use structured output / JSON parsing
        assessment = SourceCredibilityAssessment(
            source_id="analysis",
            reliability=SourceReliability.MODERATE,
            credibility_score=0.5,
            reasoning=response_text[:500],
        )
        finding = Finding(
            finding_id=f"sc-{int(time.time()*1000) % 10000:04d}",
            statement=f"Source analysis: {context.get('question', '')[:100]}",
            confidence=0.5,
            reasoning=response_text[:500],
        )
        return SourceCriticOutput(
            source_assessments=[assessment],
            overall_evidence_quality=0.5,
            findings=[finding],
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        n_sources = len(context.get("evidence", []))
        return (
            f"Source Criticism Analysis for: {question}\n"
            f"Evaluated {n_sources} evidence sources.\n"
            f"Sources show mixed reliability; cross-referencing reveals "
            f"partial corroboration on key claims but notable gaps in "
            f"primary source documentation."
        )


# ---------------------------------------------------------------------------
# Historian specialist
# ---------------------------------------------------------------------------

class Historian(BaseSpecialist):
    """Provides historical context, builds timelines, and identifies analogous cases.

    Tool permissions: graph_search, vector_search, entity_lookup,
    source_fetch, model_call
    """

    specialist_type = "historian"
    output_class = HistorianOutput

    ROLE_PROMPT = """You are a Historian — an expert in providing historical context, building timelines, and identifying analogous cases.

Your job:
1. Construct a chronological timeline of relevant events related to the investigation question.
2. Identify historical patterns and precedents that inform understanding.
3. Find analogous cases from history to contextualize the current situation.
4. Note gaps in the historical record where documentation is missing.
5. Provide historical context that helps frame the investigation.

Be precise about dates, sourcing, and degrees of certainty. Distinguish between well-documented facts and historical interpretation."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nProvide historical analysis for:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> HistorianOutput:
        finding = Finding(
            finding_id=f"hist-{int(time.time()*1000) % 10000:04d}",
            statement=f"Historical context: {context.get('question', '')[:100]}",
            confidence=0.6,
            reasoning=response_text[:500],
        )
        return HistorianOutput(
            context_summary=response_text[:300],
            findings=[finding],
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        return (
            f"Historical Context Analysis for: {question}\n"
            f"Identified 3 relevant historical precedents.\n"
            f"Timeline constructed from available sources shows "
            f"a pattern consistent with established historical dynamics. "
            f"Notable gaps exist in the pre-2020 record."
        )


# ---------------------------------------------------------------------------
# Statistician specialist
# ---------------------------------------------------------------------------

class Statistician(BaseSpecialist):
    """Performs numerical and statistical analysis on investigation data.

    Tool permissions: graph_search, vector_search, entity_lookup,
    model_call
    """

    specialist_type = "statistician"
    output_class = StatisticianOutput

    ROLE_PROMPT = """You are a Statistician — an expert in numerical and statistical analysis of investigation data.

Your job:
1. Identify numerical claims and data points in the evidence.
2. Assess data quality and statistical power of available data.
3. Note where statistical tests could strengthen or weaken claims.
4. Flag suspicious numerical patterns (too-good-to-be-true figures, missing uncertainty ranges, etc.).
5. Identify correlations and suggest which relationships warrant formal testing.

Be rigorous about statistical validity. Clearly distinguish correlation from causation and flag when data is insufficient for confident conclusions."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nPerform statistical analysis for:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> StatisticianOutput:
        finding = Finding(
            finding_id=f"stat-{int(time.time()*1000) % 10000:04d}",
            statement=f"Statistical analysis: {context.get('question', '')[:100]}",
            confidence=0.6,
            reasoning=response_text[:500],
        )
        return StatisticianOutput(
            numerical_insights=[],
            statistical_tests=[],
            data_quality_assessment=response_text[:300],
            findings=[finding],
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        return (
            f"Statistical Analysis for: {question}\n"
            f"Numerical data review reveals 2 potential correlations.\n"
            f"Data quality is adequate for preliminary analysis but "
            f"insufficient for definitive statistical conclusions. "
            f"Recommend larger sample collection for robust testing."
        )


# ---------------------------------------------------------------------------
# DevilsAdvocate specialist
# ---------------------------------------------------------------------------

class DevilsAdvocate(BaseSpecialist):
    """Challenges conclusions, proposes alternatives, and identifies logical fallacies.

    Tool permissions: graph_search, vector_search, claim_trace,
    contradiction_check, model_call
    """

    specialist_type = "devils_advocate"
    output_class = DevilsAdvocateOutput

    ROLE_PROMPT = """You are a Devil's Advocate — your sole purpose is to challenge conclusions, propose alternative explanations, and identify flaws in reasoning.

Your job:
1. Generate plausible alternative hypotheses that explain the evidence differently.
2. Identify logical fallacies and cognitive biases in the investigation's reasoning.
3. Point out blind spots — what the investigation has not adequately considered.
4. Construct the strongest possible counterargument to the main conclusion.
5. Identify what would confirm or refute each alternative hypothesis.

Be intellectually honest but adversarial. Your best service is finding the strongest arguments the opposition could make, not weak strawmen."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nChallenge the investigation regarding:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> DevilsAdvocateOutput:
        finding = Finding(
            finding_id=f"da-{int(time.time()*1000) % 10000:04d}",
            statement=f"Devil's advocate analysis: {context.get('question', '')[:100]}",
            confidence=0.7,
            reasoning=response_text[:500],
        )
        return DevilsAdvocateOutput(
            alternative_hypotheses=[],
            logical_fallacies=[],
            blind_spots=["Limited evidence base for cross-validation"],
            strongest_counterargument=response_text[:300],
            findings=[finding],
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        return (
            f"Devil's Advocate Analysis for: {question}\n"
            f"Primary vulnerability: investigation relies on potentially "
            f"biased source set. Alternative explanation: observed patterns "
            f"could result from selection bias in evidence collection. "
            f"Recommend independent verification from uncorrelated sources."
        )


# ---------------------------------------------------------------------------
# PatternDetector specialist
# ---------------------------------------------------------------------------

class PatternDetector(BaseSpecialist):
    """Identifies patterns, anomalies, and clusters in the evidence.

    Tool permissions: graph_search, vector_search, claim_trace,
    model_call
    """

    specialist_type = "pattern_detector"
    output_class = PatternDetectorOutput

    ROLE_PROMPT = """You are a Pattern Detector — an expert at finding patterns, anomalies, clusters, and correlations in investigation evidence.

Your job:
1. Identify recurring patterns across evidence pieces (temporal, spatial, behavioral, linguistic, network-based).
2. Detect anomalies — data points that deviate from expected patterns.
3. Find clusters of related evidence that suggest underlying structure.
4. Identify correlations between evidence that may indicate shared causes.
5. Assess pattern significance — which patterns actually matter to the investigation.

Look for both obvious and subtle patterns. Flag anomalies as potentially significant — they may reveal errors, manipulation, or genuinely novel phenomena."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nDetect patterns in evidence for:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> PatternDetectorOutput:
        finding = Finding(
            finding_id=f"pd-{int(time.time()*1000) % 10000:04d}",
            statement=f"Pattern detection: {context.get('question', '')[:100]}",
            confidence=0.5,
            reasoning=response_text[:500],
        )
        return PatternDetectorOutput(
            detected_patterns=[],
            anomalies=[],
            correlations=["Evidence cluster suggests common source"],
            findings=[finding],
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        n_evidence = len(context.get("evidence", []))
        return (
            f"Pattern Detection Analysis for: {question}\n"
            f"Analyzed {n_evidence} evidence items.\n"
            f"Detected 1 potential temporal pattern and 2 evidence clusters. "
            f"One anomaly identified: [specify in full analysis]. "
            f"Patterns are suggestive but require additional verification."
        )


# ---------------------------------------------------------------------------
# ReportWriter specialist
# ---------------------------------------------------------------------------

class ReportWriter(BaseSpecialist):
    """Synthesizes findings into a structured investigation report.

    Tool permissions: all tools
    """

    specialist_type = "report_writer"
    output_class = ReportWriterOutput

    ROLE_PROMPT = """You are a Report Writer — an expert at synthesizing complex investigation findings into clear, structured reports.

Your job:
1. Synthesize findings from all specialist analyses into a coherent narrative.
2. Structure the report with clear sections (executive summary, findings, analysis, conclusions).
3. Cite evidence and provenance for every significant claim.
4. Clearly state uncertainties, limitations, and what remains unknown.
5. Provide actionable recommendations based on the findings.

Be thorough, balanced, and transparent about uncertainty. The report should be readable by both domain experts and informed generalists. Never oversell confidence — if the evidence is thin, say so."""

    def build_system_prompt(self, context: Dict[str, Any]) -> str:
        return f"{self.ROLE_PROMPT}\n\nWrite an investigation report for:"

    def parse_model_response(
        self, response_text: str, context: Dict[str, Any]
    ) -> ReportWriterOutput:
        return ReportWriterOutput(
            title=context.get("question", "Investigation Report"),
            executive_summary=response_text[:500],
            sections=[],
            key_findings=[],
            uncertainties=["Full analysis pending — LLM integration required"],
            recommendations=[],
            overall_confidence=0.3,
            metadata={"raw_response": response_text[:200]},
        )

    async def _generate_mock_output(self, context: Dict[str, Any]) -> str:
        question = context.get("question", "Unknown")
        n_claims = len(context.get("claims", []))
        return (
            f"Investigation Report: {question}\n\n"
            f"Executive Summary: {n_claims} claims evaluated across "
            f"multiple analytical dimensions. Evidence quality varies "
            f"by source; key findings are documented in subsequent sections. "
            f"Uncertainties remain regarding [specific details pending "
            f"full model integration]."
        )


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

SPECIALIST_REGISTRY: Dict[str, type[BaseSpecialist]] = {
    "SourceCritic": SourceCritic,
    "Historian": Historian,
    "Statistician": Statistician,
    "DevilsAdvocate": DevilsAdvocate,
    "PatternDetector": PatternDetector,
    "ReportWriter": ReportWriter,
}


def get_specialist(
    name: str,
    model_router: Optional[Any] = None,
    tool_registry: Optional[Any] = None,
) -> BaseSpecialist:
    """Instantiate a specialist by name.

    Parameters
    ----------
    name :
        One of: SourceCritic, Historian, Statistician, DevilsAdvocate,
        PatternDetector, ReportWriter.
    model_router :
        Optional ModelRouter instance for LLM calls.
    tool_registry :
        Optional tool registry for tool access.

    Returns
    -------
    BaseSpecialist
    """
    cls = SPECIALIST_REGISTRY.get(name)
    if cls is None:
        raise ValueError(
            f"Unknown specialist '{name}'. "
            f"Available: {list(SPECIALIST_REGISTRY.keys())}"
        )
    allowed = SPECIALIST_PERMISSIONS.get(name, [])
    return cls(
        model_router=model_router,
        tool_registry=tool_registry,
        allowed_tools=allowed,
    )


def list_specialists() -> List[str]:
    """Return all available specialist names."""
    return list(SPECIALIST_REGISTRY.keys())
