"""
Tests for oracle.model_router — task classification, routing, fallback,
retry, rate-limit backoff, and metrics.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest

from oracle.llm_client import (
    ChatResponse,
    LLMClientError,
    LLMProviderError,
    LLMRateLimitError,
)

# ---------------------------------------------------------------------------
# imports under test
# ---------------------------------------------------------------------------
from oracle.model_router import (
    CallMetrics,
    ModelRouter,
    RouteEntry,
    ROUTING_TABLE,
    TaskClass,
    classify_task,
)


# ============================================================================
# Task classifier tests
# ============================================================================
class TestClassifyTask:
    """Heuristic keyword/pattern-based classification."""

    def test_complex_reasoning_high_confidence(self):
        result = classify_task(
            "Analyze the logical implications and deduce the root cause"
        )
        assert result == TaskClass.COMPLEX_REASONING

    def test_complex_reasoning_chain_of_thought(self):
        result = classify_task("Use chain-of-thought reasoning to evaluate")
        assert result == TaskClass.COMPLEX_REASONING

    def test_summarization_keywords(self):
        result = classify_task(
            "Summarize the key points of this document in a brief overview"
        )
        assert result == TaskClass.SUMMARIZATION

    def test_summarization_tl_dr(self):
        result = classify_task("Give me a tl;dr of this long report")
        assert result == TaskClass.SUMMARIZATION

    def test_source_criticism(self):
        result = classify_task(
            "Evaluate the credibility of this source and check for bias"
        )
        assert result == TaskClass.SOURCE_CRITICISM

    def test_source_criticism_fact_check(self):
        result = classify_task("Fact-check this claim and verify its reliability")
        assert result == TaskClass.SOURCE_CRITICISM

    def test_extraction_assistance(self):
        result = classify_task(
            "Extract named entities and structured data from this text"
        )
        assert result == TaskClass.EXTRACTION_ASSISTANCE

    def test_extraction_schema(self):
        result = classify_task("Identify entities and label them according to the schema")
        assert result == TaskClass.EXTRACTION_ASSISTANCE

    def test_report_writing(self):
        result = classify_task(
            "Write a formal report with findings, conclusions, and recommendations"
        )
        assert result == TaskClass.REPORT_WRITING

    def test_report_draft(self):
        result = classify_task("Draft a professional document for stakeholders")
        assert result == TaskClass.REPORT_WRITING

    def test_numerical_statistical_reasoning(self):
        result = classify_task(
            "Calculate the p-value, confidence interval, and standard deviation"
        )
        assert result == TaskClass.NUMERICAL_STATISTICAL_REASONING

    def test_numerical_regression(self):
        result = classify_task(
            "Run a regression analysis and compute the correlation coefficient"
        )
        assert result == TaskClass.NUMERICAL_STATISTICAL_REASONING

    def test_unknown_short_input(self):
        result = classify_task("hi")
        assert result == TaskClass.UNKNOWN

    def test_unknown_neutral(self):
        result = classify_task("some random text without any classifier keywords")
        assert result == TaskClass.UNKNOWN

    def test_messages_contribute_to_classification(self):
        result = classify_task(
            task_description="process this",
            messages=[
                {"role": "user", "content": "please summarize the main points for me"},
            ],
        )
        assert result == TaskClass.SUMMARIZATION

    def test_combined_signals_from_description_and_messages(self):
        result = classify_task(
            task_description="Do a statistical analysis",
            messages=[
                {"role": "user", "content": "compute the p-value and variance"},
            ],
        )
        assert result == TaskClass.NUMERICAL_STATISTICAL_REASONING


# ============================================================================
# Routing table tests
# ============================================================================
class TestRoutingTable:
    """Verify the routing table has entries for all task classes."""

    def test_all_task_classes_covered(self):
        for tc in TaskClass:
            assert tc in ROUTING_TABLE, f"Missing routing entry for {tc}"

    def test_routing_entries_have_primary(self):
        for tc, entry in ROUTING_TABLE.items():
            assert entry.primary, f"Routing entry for {tc} has no primary model"
            assert isinstance(entry.fallbacks, list)

    def test_reasoning_uses_reasoning_alias(self):
        entry = ROUTING_TABLE[TaskClass.COMPLEX_REASONING]
        assert entry.primary == "reasoning"

    def test_extraction_uses_extraction_alias(self):
        entry = ROUTING_TABLE[TaskClass.EXTRACTION_ASSISTANCE]
        assert entry.primary == "extraction"

    def test_summarization_uses_fast_alias(self):
        entry = ROUTING_TABLE[TaskClass.SUMMARIZATION]
        assert entry.primary == "fast"


# ============================================================================
# CallMetrics tests
# ============================================================================
class TestCallMetrics:
    """Verify metrics recording and aggregation."""

    def test_empty_metrics(self):
        m = CallMetrics()
        assert m.total_latency_ms == 0.0
        assert m.avg_latency_ms == 0.0
        assert m.total_tokens == 0
        assert not m.errors

    def test_record_single_attempt(self):
        m = CallMetrics()
        m.record_attempt(
            model="reasoning",
            latency_ms=150.0,
            tokens={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
            error=None,
        )
        assert m.models_tried == ["reasoning"]
        assert m.latencies_ms == [150.0]
        assert m.total_tokens == 150
        assert not m.errors

    def test_record_failed_attempt(self):
        m = CallMetrics()
        m.record_attempt(
            model="reasoning",
            latency_ms=50.0,
            tokens=None,
            error="Provider error (HTTP 500)",
        )
        assert m.models_tried == ["reasoning"]
        assert len(m.errors) == 1
        assert "Provider error" in m.errors[0]

    def test_multiple_attempts_aggregate(self):
        m = CallMetrics()
        m.record_attempt("primary", 100.0, {"total_tokens": 50}, None)
        m.record_attempt("fallback1", 200.0, {"total_tokens": 30}, "rate limited")
        m.record_attempt("fallback2", 150.0, {"total_tokens": 40}, None)

        assert m.models_tried == ["primary", "fallback1", "fallback2"]
        assert m.total_latency_ms == pytest.approx(450.0)
        assert m.avg_latency_ms == pytest.approx(150.0)
        assert m.total_tokens == 120
        assert len(m.errors) == 1


# ============================================================================
# ModelRouter tests — mocking the LLM client
# ============================================================================
@pytest.fixture
def mock_llm():
    """Return a LiteLLMClient whose .chat() method is mocked."""
    client = AsyncMock()
    return client


def make_response(content="ok", model="test-model", usage=None):
    return ChatResponse(
        content=content,
        model=model,
        usage=usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    )


class TestModelRouterRoute:
    """Test the full routing flow with mocked LLM calls."""

    @pytest.mark.asyncio
    async def test_route_to_correct_class_primary(self, mock_llm):
        """Task classified as summarization should hit fast alias."""
        mock_llm.chat = AsyncMock(return_value=make_response(model="fast"))

        router = ModelRouter(llm_client=mock_llm)
        result = await router.route(
            task_description="Summarize this document briefly",
            messages=[{"role": "user", "content": "give me the key points"}],
        )
        mock_llm.chat.assert_awaited_once()
        called_model = mock_llm.chat.call_args.kwargs.get("model") or mock_llm.chat.call_args.args[0]
        assert called_model == "fast"

    @pytest.mark.asyncio
    async def test_route_reasoning_task(self, mock_llm):
        """Complex reasoning task should route to reasoning alias."""
        mock_llm.chat = AsyncMock(return_value=make_response(model="oracle-reasoning"))

        router = ModelRouter(llm_client=mock_llm)
        await router.route(
            task_description="Use chain-of-thought to analyze and deduce",
            messages=[{"role": "user", "content": "explain the logic"}],
        )
        mock_llm.chat.assert_awaited_once()
        called_model = mock_llm.chat.call_args.kwargs.get("model") or mock_llm.chat.call_args.args[0]
        assert called_model == "reasoning"

    @pytest.mark.asyncio
    async def test_fallback_on_provider_error(self, mock_llm):
        """Primary model fails with LLMProviderError -> falls back to fallback."""
        call_count = 0

        async def fake_chat(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise LLMProviderError("Provider error (HTTP 500)")
            return make_response()

        mock_llm.chat = fake_chat
        router = ModelRouter(llm_client=mock_llm)
        result = await router.route(
            task_description="Summarize this briefly",
            messages=[{"role": "user", "content": "key points"}],
        )
        assert result.content == "ok"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_fallback_chain_exhausted_raises(self, mock_llm):
        """All models in the fallback chain fail -> LLMClientError."""
        async def fake_chat(**kwargs):
            raise LLMProviderError("All models down")

        mock_llm.chat = fake_chat
        router = ModelRouter(llm_client=mock_llm)

        with pytest.raises(LLMClientError, match="All model candidates failed"):
            await router.route(
                task_description="Analyze the logical implications deeply",
                messages=[{"role": "user", "content": "reason about this"}],
            )

    @pytest.mark.asyncio
    async def test_rate_limit_retries_then_succeeds(self, mock_llm):
        """Rate limit -> backoff -> retry -> success on second attempt."""
        call_count = 0

        async def fake_chat(**kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise LLMRateLimitError("Rate limited (HTTP 429)")
            return make_response()

        mock_llm.chat = fake_chat
        router = ModelRouter(
            llm_client=mock_llm,
            rate_limit_max_retries=3,
        )
        # Patch sleep to avoid real delays in tests.
        with patch("oracle.model_router.asyncio.sleep", new_callable=AsyncMock):
            result = await router.route(
                task_description="Summarize this document",
                messages=[{"role": "user", "content": "brief overview"}],
            )
        assert result.content == "ok"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_rate_limit_exhausted_then_fallback(self, mock_llm):
        """Rate limit exhausts retries on primary, then tries fallback model."""
        call_count = 0

        async def fake_chat(**kwargs):
            nonlocal call_count
            call_count += 1
            model = kwargs.get("model") or ""
            if model == "fast":
                # Primary (fast for summarization) always rate-limited.
                raise LLMRateLimitError("Rate limited")
            return make_response(model=model)

        mock_llm.chat = fake_chat
        router = ModelRouter(
            llm_client=mock_llm,
            rate_limit_max_retries=2,
        )
        with patch("oracle.model_router.asyncio.sleep", new_callable=AsyncMock):
            result = await router.route(
                task_description="Summarize the key points briefly",
                messages=[{"role": "user", "content": "tl;dr please"}],
            )
        assert result.content == "ok"
        # First attempt fails on fast (2 retries), then fallback to reasoning.
        assert call_count >= 2

    @pytest.mark.asyncio
    async def test_unknown_task_class_defaults_to_reasoning(self, mock_llm):
        """Unknown task should route to reasoning (the default)."""
        mock_llm.chat = AsyncMock(return_value=make_response(model="oracle-reasoning"))
        router = ModelRouter(llm_client=mock_llm)
        await router.route(
            task_description="random gibberish text nothing specific xyz",
            messages=[],
        )
        called_model = mock_llm.chat.call_args.kwargs.get("model") or mock_llm.chat.call_args.args[0]
        # UNKNOWN maps to reasoning as primary.
        assert called_model == "reasoning"

    @pytest.mark.asyncio
    async def test_metrics_recorded_on_success(self, mock_llm):
        """Successful call should record latency and tokens."""
        mock_llm.chat = AsyncMock(return_value=make_response())
        router = ModelRouter(llm_client=mock_llm)
        await router.route(
            task_description="Summarize this",
            messages=[{"role": "user", "content": "brief overview"}],
        )
        log = router.call_log
        assert len(log) == 1
        assert log[0].total_tokens == 15
        assert len(log[0].latencies_ms) == 1

    @pytest.mark.asyncio
    async def test_metrics_recorded_on_failure(self, mock_llm):
        """Failed call should record the error in metrics."""
        async def fake_chat(**kwargs):
            raise LLMProviderError("server down")

        mock_llm.chat = fake_chat
        router = ModelRouter(llm_client=mock_llm)

        with pytest.raises(LLMClientError):
            await router.route(
                task_description="Summarize this",
                messages=[{"role": "user", "content": "brief"}],
            )
        log = router.call_log
        assert len(log) == 1
        assert len(log[0].errors) > 0
        assert "server down" in log[0].errors[0]

    @pytest.mark.asyncio
    async def test_router_summary_empty(self, mock_llm):
        """Summary on zero calls should return total_calls=0."""
        router = ModelRouter(llm_client=mock_llm)
        summary = router.summary()
        assert summary["total_calls"] == 0

    @pytest.mark.asyncio
    async def test_router_summary_after_calls(self, mock_llm):
        """Summary should aggregate correctly after multiple calls."""
        mock_llm.chat = AsyncMock(return_value=make_response())
        router = ModelRouter(llm_client=mock_llm)

        await router.route(
            task_description="Summarize this",
            messages=[{"role": "user", "content": "brief"}],
        )
        await router.route(
            task_description="Analyze and deduce logically",
            messages=[{"role": "user", "content": "reason"}],
        )

        summary = router.summary()
        assert summary["total_calls"] == 2
        assert summary["successful"] == 2
        assert summary["failed"] == 0
        assert summary["success_rate"] == 1.0
        assert TaskClass.SUMMARIZATION.value in summary["by_task_class"]
        assert TaskClass.COMPLEX_REASONING.value in summary["by_task_class"]

    @pytest.mark.asyncio
    async def test_custom_classifier(self, mock_llm):
        """Router should accept a custom classifier function."""
        def always_extraction(description, messages=None):
            return TaskClass.EXTRACTION_ASSISTANCE

        mock_llm.chat = AsyncMock(return_value=make_response(model="oracle-extraction"))
        router = ModelRouter(
            llm_client=mock_llm,
            classifier=always_extraction,
        )
        await router.route(
            task_description="doesnt matter",
            messages=[{"role": "user", "content": "anything"}],
        )
        called_model = mock_llm.chat.call_args.kwargs.get("model") or mock_llm.chat.call_args.args[0]
        assert called_model == "extraction"

    @pytest.mark.asyncio
    async def test_extraction_task_routes_to_extraction(self, mock_llm):
        """Extraction task should route to extraction alias."""
        mock_llm.chat = AsyncMock(return_value=make_response(model="oracle-extraction"))
        router = ModelRouter(llm_client=mock_llm)
        await router.route(
            task_description="Extract named entities from the text",
            messages=[{"role": "user", "content": "identify all entities"}],
        )
        called_model = mock_llm.chat.call_args.kwargs.get("model") or mock_llm.chat.call_args.args[0]
        assert called_model == "extraction"

    def test_route_entry_dataclass(self):
        entry = RouteEntry(primary="reasoning", fallbacks=["fast"])
        assert entry.primary == "reasoning"
        assert entry.fallbacks == ["fast"]

    def test_routing_table_descriptions(self):
        for tc, entry in ROUTING_TABLE.items():
            assert entry.description, f"Missing description for {tc}"
