"""
ORACLE Task-Aware Model Router

Built on top of the LiteLLM client (llm_client.py), this module provides:

1. Task classification -- keyword/pattern-based classification into:
   - complex_reasoning
   - summarization
   - source_criticism
   - extraction_assistance
   - report_writing
   - numerical_statistical_reasoning

2. Routing table -- maps each task class to a LiteLLM model alias with
   fallback chains.

3. Fallback and retry -- provider failures fall back down the chain;
   rate-limit errors trigger exponential backoff before retrying.

4. Metrics tracking -- latency, failure counts, token usage per call.

Usage:
    from oracle.model_router import ModelRouter

    router = ModelRouter()
    result = await router.route(
        task_description="Analyze the statistical significance of these results...",
        messages=[{"role": "user", "content": "What is the p-value?"}],
    )
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .llm_client import (
    ChatResponse,
    LiteLLMClient,
    LLMClientError,
    LLMProviderError,
    LLMRateLimitError,
    _backoff_delay,
    MODEL_ALIASES,
)

logger = logging.getLogger("oracle.model_router")


# ============================================================================
# Task classes
# ============================================================================
class TaskClass(Enum):
    COMPLEX_REASONING = "complex_reasoning"
    SUMMARIZATION = "summarization"
    SOURCE_CRITICISM = "source_criticism"
    EXTRACTION_ASSISTANCE = "extraction_assistance"
    REPORT_WRITING = "report_writing"
    NUMERICAL_STATISTICAL_REASONING = "numerical_statistical_reasoning"
    UNKNOWN = "unknown"


# ============================================================================
# Routing table
# ============================================================================
@dataclass
class RouteEntry:
    primary: str
    fallbacks: List[str] = field(default_factory=list)
    description: str = ""


ROUTING_TABLE: Dict[TaskClass, RouteEntry] = {
    TaskClass.COMPLEX_REASONING: RouteEntry(
        primary="reasoning",
        fallbacks=["fast"],
        description="Deep multi-step reasoning, chain-of-thought analysis",
    ),
    TaskClass.SUMMARIZATION: RouteEntry(
        primary="fast",
        fallbacks=["reasoning"],
        description="Condensing long documents, abstractive summaries",
    ),
    TaskClass.SOURCE_CRITICISM: RouteEntry(
        primary="reasoning",
        fallbacks=["extraction"],
        description="Evaluating source credibility, bias detection, fact-checking",
    ),
    TaskClass.EXTRACTION_ASSISTANCE: RouteEntry(
        primary="extraction",
        fallbacks=["fast"],
        description="Structured data extraction, entity recognition support",
    ),
    TaskClass.REPORT_WRITING: RouteEntry(
        primary="reasoning",
        fallbacks=["fast"],
        description="Drafting reports, synthesizing findings, formal prose",
    ),
    TaskClass.NUMERICAL_STATISTICAL_REASONING: RouteEntry(
        primary="reasoning",
        fallbacks=["fast"],
        description="Math, statistics, quantitative analysis, calculations",
    ),
    TaskClass.UNKNOWN: RouteEntry(
        primary="reasoning",
        fallbacks=["fast", "extraction"],
        description="Unclassified task -- default to reasoning with broad fallback",
    ),
}


# ============================================================================
# Task classifier
# ============================================================================
# Heuristic keyword + pattern-based classification.  Lightweight and
# deterministic -- no LLM call required.

# Use \W+ to match non-word boundaries instead of \b to avoid encoding issues.
_CLASSIFIER_PATTERNS: List[Tuple[re.Pattern, TaskClass, float]] = [
    # Complex reasoning (strong signals)
    (re.compile(
        r"(think through|multi.step|chain.of.thought|"
        r"deduc|infer|why does|explain why)", re.I
    ),
     TaskClass.COMPLEX_REASONING, 1.0),
    (re.compile(
        r"(implicat|causation|paradox|contradict|hypothes|premise)", re.I
    ),
     TaskClass.COMPLEX_REASONING, 0.8),
    # Complex reasoning (moderate signals -- broader words that may overlap)
    (re.compile(
        r"(analyz|reason|logic|evaluate|correlate)", re.I
    ),
     TaskClass.COMPLEX_REASONING, 0.5),

    # Summarization
    (re.compile(
        r"(summar|tl;dr|tldr|condense|brief|overview|gist|executive summary|recap)", re.I
    ),
     TaskClass.SUMMARIZATION, 1.0),
    (re.compile(
        r"(in short|to summarize|main idea|main points|high.level|key points)", re.I
    ),
     TaskClass.SUMMARIZATION, 0.6),

    # Source criticism
    (re.compile(
        r"(source criticism|source.criticism|credib|(?:check for |evaluate )?bias|"
        r"fact.check|misinform|disinform|reliab|trustworth|"
        r"propaganda|citation|peer.reviewed)", re.I
    ),
     TaskClass.SOURCE_CRITICISM, 1.5),
    (re.compile(
        r"(skeptic|verify|authentic|forge|manipulat|conflict of interest|funding bias)", re.I
    ),
     TaskClass.SOURCE_CRITICISM, 0.7),

    # Extraction assistance
    (re.compile(
        r"(extract|entity|named entity|ner|tag|label|field|schema|parse|"
        r" structur|json|key.value|attribute)", re.I
    ),
     TaskClass.EXTRACTION_ASSISTANCE, 1.0),
    (re.compile(
        r"(table|spreadsheet|extract.*from|pull.*out|identify.*entities)", re.I
    ),
     TaskClass.EXTRACTION_ASSISTANCE, 0.7),

    # Report writing
    (re.compile(
        r"(report|write.*up|draft|compose|documen|findings section|conclusion|"
        r"recommend|executive)", re.I
    ),
     TaskClass.REPORT_WRITING, 1.0),
    (re.compile(
        r"(format.*as|structure.*as|formal|professional|stakeholder)", re.I
    ),
     TaskClass.REPORT_WRITING, 0.5),

    # Numerical/statistical reasoning
    (re.compile(
        r"(statistic|p.value|p-value|confidence interval|regress|signific|"
        r"standard deviation|variance|correlation coefficient|t.test|anova|chi.square)", re.I
    ),
     TaskClass.NUMERICAL_STATISTICAL_REASONING, 1.0),
    (re.compile(
        r"(calc|compute|mathematical|equation|formula|probability|distribution|"
        r"mean|median|mode|average|count|sum|percentage|ratio)", re.I
    ),
     TaskClass.NUMERICAL_STATISTICAL_REASONING, 0.8),
]

_CLASSIFIER_MIN_LENGTH = 10


def classify_task(
    task_description: str,
    messages: Optional[Sequence[Dict[str, str]]] = None,
) -> TaskClass:
    """Classify a task into a TaskClass based on keyword/pattern heuristics."""
    combined = task_description.strip()
    if messages:
        msg_parts = []
        for m in messages:
            content = m.get("content", "")
            if content:
                msg_parts.append(content)
        combined = combined + " " + " ".join(msg_parts)

    combined = combined.strip()
    if len(combined) < _CLASSIFIER_MIN_LENGTH:
        return TaskClass.UNKNOWN

    scores: Dict[TaskClass, float] = {tc: 0.0 for tc in TaskClass}

    for pattern, task_cls, weight in _CLASSIFIER_PATTERNS:
        matches = pattern.findall(combined)
        if matches:
            scores[task_cls] += weight * min(len(matches), 3)

    best = max(scores, key=lambda k: scores[k])
    if scores[best] < 0.5:
        return TaskClass.UNKNOWN
    return best


# ============================================================================
# Metrics
# ============================================================================
@dataclass
class CallMetrics:
    """Per-call metrics recorded during routing."""
    task_class: Optional[TaskClass] = None
    models_tried: List[str] = field(default_factory=list)
    latencies_ms: List[float] = field(default_factory=list)
    tokens_used: Dict[str, int] = field(default_factory=dict)
    errors: List[str] = field(default_factory=list)
    started_at: float = 0.0
    completed_at: float = 0.0

    @property
    def total_latency_ms(self) -> float:
        return sum(self.latencies_ms)

    @property
    def avg_latency_ms(self) -> float:
        return sum(self.latencies_ms) / len(self.latencies_ms) if self.latencies_ms else 0.0

    @property
    def total_tokens(self) -> int:
        return self.tokens_used.get("total_tokens", 0)

    def record_attempt(
        self,
        model: str,
        latency_ms: float,
        tokens: dict | None,
        error: str | None,
    ) -> None:
        self.models_tried.append(model)
        self.latencies_ms.append(latency_ms)
        if tokens:
            for k, v in tokens.items():
                self.tokens_used[k] = self.tokens_used.get(k, 0) + v
        if error:
            self.errors.append(error)


# ============================================================================
# ModelRouter
# ============================================================================
class ModelRouter:
    """Task-aware router that selects a model based on task classification,
    applies fallback chains on provider failure, and tracks per-call metrics."""

    def __init__(
        self,
        llm_client: Optional[LiteLLMClient] = None,
        routing_table: Optional[Dict[TaskClass, RouteEntry]] = None,
        max_fallback_attempts: int = 3,
        rate_limit_max_retries: int = 3,
        classifier: Optional[Callable[..., TaskClass]] = None,
    ):
        self.llm_client = llm_client or LiteLLMClient()
        self.routing_table = routing_table or ROUTING_TABLE
        self.max_fallback_attempts = max_fallback_attempts
        self.rate_limit_max_retries = rate_limit_max_retries
        self.classifier = classifier or classify_task

        self._call_log: List[CallMetrics] = []

    async def route(
        self,
        task_description: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **extra: Any,
    ) -> ChatResponse:
        """Classify the task, select a model, and execute with fallback."""
        task_class = self.classifier(task_description, messages)
        route = self.routing_table.get(task_class, ROUTING_TABLE[TaskClass.UNKNOWN])

        logger.info(
            "route: class=%s primary=%s fallbacks=%s",
            task_class.value, route.primary, route.fallbacks,
        )

        metrics = CallMetrics(task_class=task_class)
        metrics.started_at = time.monotonic()

        candidates = [route.primary] + route.fallbacks[: self.max_fallback_attempts]

        last_error: Optional[str] = None

        for candidate in candidates:
            result, error = await self._try_model(
                model_alias=candidate,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                extra=extra,
                metrics=metrics,
            )
            if result is not None:
                metrics.completed_at = time.monotonic()
                self._call_log.append(metrics)
                return result
            last_error = error

        metrics.completed_at = time.monotonic()
        self._call_log.append(metrics)
        raise LLMClientError(
            f"All model candidates failed for task_class={task_class.value}. "
            f"Last error: {last_error}"
        )

    async def _try_model(
        self,
        model_alias: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int],
        extra: Dict[str, Any],
        metrics: CallMetrics,
    ) -> Tuple[Optional[ChatResponse], Optional[str]]:
        """Try a single model alias. Returns (response, None) on success or
        (None, error_string) on failure.

        On rate-limit errors (429), retries with exponential backoff up to
        self.rate_limit_max_retries times before giving up on this model."""

        max_rl_retries = self.rate_limit_max_retries

        for attempt in range(max_rl_retries):
            t0 = time.monotonic()
            try:
                resp = await self.llm_client.chat(
                    model=model_alias,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **extra,
                )
                latency_ms = (time.monotonic() - t0) * 1000
                metrics.record_attempt(
                    model=model_alias,
                    latency_ms=latency_ms,
                    tokens=resp.usage,
                    error=None,
                )
                return resp, None

            except LLMRateLimitError as exc:
                latency_ms = (time.monotonic() - t0) * 1000
                error_str = str(exc)
                logger.warning(
                    "rate_limit: model=%s attempt=%d/%d: %s",
                    model_alias, attempt + 1, max_rl_retries, error_str,
                )
                metrics.record_attempt(
                    model=model_alias,
                    latency_ms=latency_ms,
                    tokens=None,
                    error=error_str,
                )
                if attempt < max_rl_retries - 1:
                    delay = _backoff_delay(attempt)
                    logger.info("backoff %.1fs before retry", delay)
                    await asyncio.sleep(delay)
                else:
                    return None, error_str

            except LLMProviderError as exc:
                latency_ms = (time.monotonic() - t0) * 1000
                error_str = str(exc)
                logger.warning(
                    "provider_error: model=%s: %s", model_alias, error_str,
                )
                metrics.record_attempt(
                    model=model_alias,
                    latency_ms=latency_ms,
                    tokens=None,
                    error=error_str,
                )
                return None, error_str

            except LLMClientError as exc:
                latency_ms = (time.monotonic() - t0) * 1000
                error_str = str(exc)
                logger.warning("client_error: model=%s: %s", model_alias, error_str)
                metrics.record_attempt(
                    model=model_alias,
                    latency_ms=latency_ms,
                    tokens=None,
                    error=error_str,
                )
                return None, error_str

        return None, metrics.errors[-1] if metrics.errors else "unknown"

    @property
    def call_log(self) -> List[CallMetrics]:
        """Return a copy of the call history."""
        return list(self._call_log)

    def summary(self) -> Dict[str, Any]:
        """Aggregate summary of all routed calls."""
        if not self._call_log:
            return {"total_calls": 0}

        total = len(self._call_log)
        successful = sum(1 for c in self._call_log if not c.errors)
        failed = total - successful
        classes_hit: Dict[str, int] = {}
        for c in self._call_log:
            if c.task_class:
                classes_hit[c.task_class.value] = classes_hit.get(c.task_class.value, 0) + 1

        return {
            "total_calls": total,
            "successful": successful,
            "failed": failed,
            "success_rate": successful / total if total else 0.0,
            "avg_latency_ms": sum(c.avg_latency_ms for c in self._call_log) / total,
            "total_tokens": sum(c.total_tokens for c in self._call_log),
            "by_task_class": classes_hit,
        }


# ============================================================================
# Module-level singleton
# ============================================================================
router = ModelRouter()
