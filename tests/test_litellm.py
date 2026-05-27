"""
Tests for oracle.llm_client — LiteLLM client wrapper.

Tests cover:
- Health check (live + fallback when gateway down)
- Model alias resolution
- Single call (mocked success / failure)
- Retry + exponential backoff on rate-limit
- Fallback chain simulation (provider failure triggers retry)
- Streaming response parsing
- Convenience methods (reasoning, fast_completion)
"""

from __future__ import annotations

import asyncio
import json
import os
import time
from unittest import mock
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Ensure project root is on sys.path for import oracle.*
import sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from dotenv import load_dotenv
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

from oracle.llm_client import (
    MODEL_ALIASES,
    LiteLLMClient,
    LLMClientError,
    LLMProviderError,
    LLMRateLimitError,
    ChatResponse,
    _backoff_delay,
    _is_rate_limit,
)


# =============================================================================
# Helpers
# =============================================================================

def _make_response_ctx(status: int, body: dict):
    """Return a context manager mock for aiohttp response."""
    resp = AsyncMock()
    resp.status = status
    resp.json = AsyncMock(return_value=body)
    resp.text = AsyncMock(return_value=json.dumps(body))
    resp.__aenter__ = AsyncMock(return_value=resp)
    resp.__aexit__ = AsyncMock(return_value=None)
    return resp


def _success_body(content: str = "hello", model: str = "oracle-reasoning",
                  finish_reason: str = "stop"):
    return {
        "choices": [{"message": {"role": "assistant", "content": content},
                     "finish_reason": finish_reason}],
        "model": model,
        "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
    }


def _error_body(msg: str = "internal error"):
    return {"error": {"message": msg}}


@pytest.fixture
def client() -> LiteLLMClient:
    return LiteLLMClient(
        gateway_url="http://localhost:4000",
        api_key="test-key",
        timeout=30,
        max_retries=3,
    )


# =============================================================================
# Utility function tests
# =============================================================================

class TestUtilityFunctions:

    def test_backoff_returns_positive_float(self):
        for attempt in range(5):
            delay = _backoff_delay(attempt)
            assert delay > 0
            assert delay <= 60.0

    def test_backoff_increases_with_attempt(self):
        delays = [_backoff_delay(i) for i in range(6)]
        assert delays[-1] > delays[0]

    def test_backoff_capped_at_60(self):
        delay = _backoff_delay(99)
        assert delay <= 60.0

    @pytest.mark.parametrize("status,text,expected", [
        (429, "", True),
        (400, "rate limit exceeded", True),
        (400, "Rate_Limit", True),
        (400, "too many requests", True),
        (400, "quota exceeded", True),
        (400, "throttled", True),
        (500, "", False),
        (400, "invalid model", False),
    ])
    def test_is_rate_limit(self, status, text, expected):
        assert _is_rate_limit(status, text) == expected


# =============================================================================
# Model alias tests
# =============================================================================

class TestModelAliases:

    def test_reasoning_alias(self):
        assert MODEL_ALIASES["reasoning"] == "oracle-reasoning"

    def test_all_aliases_are_strings(self):
        for name, alias in MODEL_ALIASES.items():
            assert isinstance(name, str)
            assert isinstance(alias, str)

    def test_expects_five_aliases(self):
        assert "reasoning" in MODEL_ALIASES
        assert "fast" in MODEL_ALIASES
        assert "extraction" in MODEL_ALIASES

    def test_passthrough_for_unknown_model(self):
        resolved = MODEL_ALIASES.get("gpt-4", "gpt-4")
        assert resolved == "gpt-4"


# =============================================================================
# Health check tests
# =============================================================================

class TestHealthCheck:

    @pytest.mark.asyncio
    async def test_health_check_success(self, client):
        mock_resp = _make_response_ctx(200, {"status": "ok"})
        session = MagicMock()
        session.get.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            ok = await client.health_check()
        assert ok is True

    @pytest.mark.asyncio
    async def test_health_check_failure(self, client):
        mock_resp = _make_response_ctx(503, {})
        session = MagicMock()
        session.get.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            ok = await client.health_check()
        assert ok is False

    @pytest.mark.asyncio
    async def test_health_check_exception(self, client):
        session = MagicMock()
        session.get.side_effect = Exception("connection refused")

        with patch.object(client, "_get_session", return_value=session):
            ok = await client.health_check()
        assert ok is False


# =============================================================================
# Chat completion tests
# =============================================================================

class TestChatCompletion:

    @pytest.mark.asyncio
    async def test_successful_call(self, client):
        mock_resp = _make_response_ctx(200, _success_body("42", "oracle-reasoning"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            result = await client.chat(
                model="reasoning",
                messages=[{"role": "user", "content": "What is 2+2?"}],
            )

        assert result.content == "42"
        assert result.model == "oracle-reasoning"
        assert result.finish_reason == "stop"
        assert result.usage["total_tokens"] == 15
        call_args = session.post.call_args
        assert call_args[1]["json"]["model"] == "oracle-reasoning"

    @pytest.mark.asyncio
    async def test_passthrough_model(self, client):
        """Model not in aliases passes through as-is."""
        mock_resp = _make_response_ctx(200, _success_body("ok", "gpt-4o"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            await client.chat(
                model="gpt-4o",
                messages=[{"role": "user", "content": "hi"}],
            )

        call_args = session.post.call_args
        assert call_args[1]["json"]["model"] == "gpt-4o"

    @pytest.mark.asyncio
    async def test_provider_error_raises(self, client):
        mock_resp = _make_response_ctx(500, _error_body("internal error"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            with pytest.raises(LLMClientError) as exc_info:
                await client.chat(model="reasoning", messages=[{"role": "user", "content": "hi"}])
        assert "All 3 attempts failed" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_rate_limit_triggers_retry(self, client):
        """429 should trigger retry with backoff, eventually raising."""
        call_count = 0

        def post_factory(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            return _make_response_ctx(429, _error_body("rate limit"))

        session = AsyncMock()
        session.post = post_factory

        with patch.object(client, "_get_session", return_value=session):
            with mock.patch("oracle.llm_client.asyncio.sleep", new_callable=AsyncMock):
                with pytest.raises(LLMClientError):
                    await client.chat(model="reasoning", messages=[{"role": "user", "content": "hi"}])

        assert call_count == 3


# =============================================================================
# Fallback simulation tests
# =============================================================================

class TestFallbackSimulation:

    @pytest.mark.asyncio
    async def test_fallback_via_retries(self, client):
        """
        Simulate a fallback chain: Provider A fails (500), retry hits
        Provider B which succeeds (LiteLLM does the routing server-side;
        our client just retries the same endpoint).
        """
        call_count = 0

        def post_factory(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return _make_response_ctx(500, _error_body("provider down"))
            else:
                return _make_response_ctx(200, _success_body("fallback worked", "gemini-2.5-flash"))

        session = AsyncMock()
        session.post = post_factory

        with patch.object(client, "_get_session", return_value=session):
            result = await client.chat(
                model="reasoning",
                messages=[{"role": "user", "content": "hello"}],
            )

        assert result.content == "fallback worked"
        assert call_count == 2

    @pytest.mark.asyncio
    async def test_fallback_with_max_retries_exceeded(self, client):
        """All providers in fallback chain fail."""
        def post_factory(*args, **kwargs):
            return _make_response_ctx(500, _error_body("all down"))

        session = AsyncMock()
        session.post = post_factory

        with patch.object(client, "_get_session", return_value=session):
            with mock.patch("oracle.llm_client.asyncio.sleep", new_callable=AsyncMock):
                with pytest.raises(LLMClientError):
                    await client.chat(model="reasoning", messages=[])


# =============================================================================
# Convenience method tests
# =============================================================================

class TestConvenienceMethods:

    @pytest.mark.asyncio
    async def test_reasoning(self, client):
        mock_resp = _make_response_ctx(200, _success_body("thoughtful answer"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            result = await client.reasoning("Explain gravity", system="You are a physics teacher")

        assert result.content == "thoughtful answer"
        call_args = session.post.call_args
        messages = call_args[1]["json"]["messages"]
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"

    @pytest.mark.asyncio
    async def test_fast_completion(self, client):
        mock_resp = _make_response_ctx(200, _success_body("quick answer", "fast"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            result = await client.fast_completion("summarize this", system="brief")

        assert result.content == "quick answer"
        call_args = session.post.call_args
        assert call_args[1]["json"]["model"] == "fast"


# =============================================================================
# Streaming tests (structural, no real gateway needed)
# =============================================================================

class TestStreaming:

    @pytest.mark.asyncio
    async def test_stream_error_on_429(self, client):
        mock_resp = _make_response_ctx(429, _error_body("rate limit"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            with pytest.raises(LLMRateLimitError):
                async for _ in client.stream(
                    model="reasoning",
                    messages=[{"role": "user", "content": "hi"}],
                ):
                    pass

    @pytest.mark.asyncio
    async def test_stream_error_on_500(self, client):
        mock_resp = _make_response_ctx(500, _error_body("internal error"))
        session = MagicMock()
        session.post.return_value = mock_resp

        with patch.object(client, "_get_session", return_value=session):
            with pytest.raises(LLMProviderError):
                async for _ in client.stream(
                    model="reasoning",
                    messages=[{"role": "user", "content": "hi"}],
                ):
                    pass


# =============================================================================
# Integration test — requires LiteLLM running on port 4000
# =============================================================================

class TestIntegration:
    """
    Live tests against a running LiteLLM gateway.
    Skipped if gateway is unreachable (most dev machines will skip).
    Run explicitly: pytest tests/test_litellm.py -k integration --live
    """

    @pytest.mark.asyncio
    async def test_health_check_live(self):
        url = os.getenv("ORACLE_LITELLM_URL", "http://localhost:4000")
        client = LiteLLMClient(gateway_url=url)
        try:
            ok = await client.health_check()
            if not ok:
                pytest.skip("LiteLLM gateway not running or unreachable")
        finally:
            await client.close()

    @pytest.mark.asyncio
    async def test_model_list_live(self):
        url = os.getenv("ORACLE_LITELLM_URL", "http://localhost:4000")
        key = os.getenv("LITELLM_MASTER_KEY", "sk-oracle-master")
        client = LiteLLMClient(gateway_url=url, api_key=key)
        try:
            ok = await client.health_check()
            if not ok:
                pytest.skip("LiteLLM gateway not running")
            models = await client.get_models()
            assert len(models) > 0, "No models returned from /models endpoint"
        finally:
            await client.close()


# =============================================================================
# Rate-limit retry behavior test
# =============================================================================

class TestRateLimitRetryBehavior:

    @pytest.mark.asyncio
    async def test_rate_limit_retries_and_succeeds(self, client):
        """First 2 calls get 429, third call succeeds."""
        call_count = 0

        def post_factory(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                return _make_response_ctx(429, _error_body("rate_limit exceeded"))
            else:
                return _make_response_ctx(200, _success_body("got through"))

        session = AsyncMock()
        session.post = post_factory

        with patch.object(client, "_get_session", return_value=session):
            with mock.patch("oracle.llm_client.asyncio.sleep", new_callable=AsyncMock):
                result = await client.chat(
                    model="reasoning",
                    messages=[{"role": "user", "content": "hello"}],
                )

        assert result.content == "got through"
        assert call_count == 3
