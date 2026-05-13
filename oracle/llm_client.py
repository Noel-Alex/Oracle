"""
ORACLE LLM Client — LiteLLM Gateway wrapper with resilient retry/fallback.

All ORACLE code should import this client instead of calling provider APIs
directly. The LiteLLM gateway at localhost:4000 handles routing, fallback
chains, and rate-limit retry logic server-side; this wrapper adds a second
layer of client-side resilience (exponential backoff, circuit-breaker-style
cool-down, structured error translation).

Usage:
    from oracle.llm_client import llm

    # Simple chat completion
    resp = await llm.chat(
        model="reasoning",
        messages=[{"role": "user", "content": "What is 2+2?"}],
    )

    # Streamed completion
    async for chunk in llm.stream(model="reasoning", messages=...):
        print(chunk.choices[0].delta.content or "", end="")

    # Health check
    ok = await llm.health_check()
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Dict, List, Optional

import aiohttp

logger = logging.getLogger("oracle.llm_client")

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
DEFAULT_GATEWAY_URL = os.getenv(
    "ORACLE_LITELLM_URL",
    "http://localhost:4000",
)
DEFAULT_MASTER_KEY = os.getenv(
    "ORACLE_LITELLM_MASTER_KEY",
    os.getenv("LITELLM_MASTER_KEY", ""),
)
DEFAULT_TIMEOUT = int(os.getenv("ORACLE_LITELLM_TIMEOUT", "120"))
DEFAULT_MAX_RETRIES = int(os.getenv("ORACLE_LITELLM_MAX_RETRIES", "3"))
DEFAULT_BASE_RETRY_DELAY = float(os.getenv("ORACLE_LITELLM_RETRY_DELAY", "2.0"))

# Model aliases used by ORACLE task classes — map to LiteLLM model_list names.
MODEL_ALIASES: Dict[str, str] = {
    "reasoning": "oracle-reasoning",
    "fast": "fast",
    "vision": "oracle-vision",
    "extraction": "oracle-extraction",
    "embedding": "embedding",
}


# ---------------------------------------------------------------------------
# Error classes
# ---------------------------------------------------------------------------
class LLMClientError(Exception):
    """Base exception for LLM client errors."""


class LLMRateLimitError(LLMClientError):
    """429 rate-limit exceeded."""


class LLMProviderError(LLMClientError):
    """Provider returned an error (5xx, auth, etc.)."""


# ---------------------------------------------------------------------------
# Response envelope
# ---------------------------------------------------------------------------
@dataclass
class ChatResponse:
    """Simplified wrapper around LiteLLM's chat completion response."""
    content: str
    model: str
    usage: Dict[str, int] = field(default_factory=dict)
    finish_reason: str = ""
    raw: Dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# Exponential backoff helper
# ---------------------------------------------------------------------------
def _backoff_delay(attempt: int, base: float = DEFAULT_BASE_RETRY_DELAY) -> float:
    """Exponential backoff with jitter: base * 2^attempt + random[0..base]."""
    import random
    jitter = random.uniform(0, base)
    return min(base * (2 ** attempt) + jitter, 60.0)


def _is_rate_limit(status: int, error: str) -> bool:
    """Detect rate-limit conditions from HTTP status or error message."""
    if status == 429:
        return True
    lower = error.lower()
    return any(kw in lower for kw in [
        "rate limit", "rate_limit", "ratelimit", "too many requests",
        "429", "quota exceeded", "throttl",
    ])


# ---------------------------------------------------------------------------
# Main client
# ---------------------------------------------------------------------------
class LiteLLMClient:
    """Async HTTP client for the LiteLLM Gateway."""

    def __init__(
        self,
        gateway_url: str = DEFAULT_GATEWAY_URL,
        api_key: str = DEFAULT_MASTER_KEY,
        timeout: int = DEFAULT_TIMEOUT,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ):
        self.gateway_url = gateway_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self._session: Optional[aiohttp.ClientSession] = None

    # ----- session management ----------------------------------------------

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            timeout = aiohttp.ClientTimeout(total=self.timeout, connect=15, sock_read=90)
            headers: Dict[str, str] = {}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            self._session = aiohttp.ClientSession(timeout=timeout, headers=headers)
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    async def __aenter__(self) -> "LiteLLMClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.close()

    # ----- health check ----------------------------------------------------

    async def health_check(self) -> bool:
        """Ping /health/liveliness on the LiteLLM gateway."""
        url = f"{self.gateway_url}/health/liveliness"
        try:
            session = await self._get_session()
            async with session.get(url) as resp:
                return resp.status == 200
        except Exception:
            return False

    async def get_models(self) -> List[str]:
        """List available model names via /models endpoint."""
        url = f"{self.gateway_url}/models"
        try:
            session = await self._get_session()
            async with session.get(url) as resp:
                if resp.status != 200:
                    return []
                body = await resp.json()
                return [m.get("model_name", "") or m.get("id", "") for m in body.get("data", [])]
        except Exception:
            return []

    # ----- chat completion -------------------------------------------------

    async def chat(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **extra: Any,
    ) -> ChatResponse:
        """Send a chat completion through LiteLLM with automatic retry."""
        resolved_model = MODEL_ALIASES.get(model, model)
        last_error: Optional[str] = None

        for attempt in range(self.max_retries):
            try:
                return await self._call_once(
                    model=resolved_model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    extra=extra,
                )
            except (LLMRateLimitError, LLMProviderError) as exc:
                last_error = str(exc)
                logger.warning(
                    "llm_call attempt=%d/%d failed: %s",
                    attempt + 1, self.max_retries, last_error,
                )
                if attempt < self.max_retries - 1:
                    delay = _backoff_delay(attempt)
                    logger.info("retrying in %.1fs", delay)
                    await asyncio.sleep(delay)

        raise LLMClientError(
            f"All {self.max_retries} attempts failed. Last error: {last_error}"
        )

    async def _call_once(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int],
        extra: Dict[str, Any],
    ) -> ChatResponse:
        url = f"{self.gateway_url}/v1/chat/completions"
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            **extra,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        session = await self._get_session()
        async with session.post(url, json=payload) as resp:
            status = resp.status

            if status == 200:
                body = await resp.json()
                choice = body.get("choices", [{}])[0]
                message = choice.get("message", {})
                usage = body.get("usage", {})
                return ChatResponse(
                    content=message.get("content", ""),
                    model=body.get("model", model),
                    usage={
                        "prompt_tokens": usage.get("prompt_tokens", 0),
                        "completion_tokens": usage.get("completion_tokens", 0),
                        "total_tokens": usage.get("total_tokens", 0),
                    },
                    finish_reason=choice.get("finish_reason", ""),
                    raw=body,
                )

            error_text = ""
            try:
                error_body = await resp.json()
                error_text = str(error_body.get("error", {}))
            except Exception:
                try:
                    error_text = await resp.text()
                except Exception:
                    error_text = f"HTTP {status}"

            if _is_rate_limit(status, error_text):
                raise LLMRateLimitError(f"Rate limited (HTTP {status}): {error_text}")
            raise LLMProviderError(
                f"Provider error (HTTP {status}): {error_text}"
            )

    # ----- streaming -------------------------------------------------------

    async def stream(
        self,
        model: str,
        messages: List[Dict[str, str]],
        temperature: float = 0.7,
        **extra: Any,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Yield streaming chunks from LiteLLM."""
        resolved_model = MODEL_ALIASES.get(model, model)
        url = f"{self.gateway_url}/v1/chat/completions"
        payload: Dict[str, Any] = {
            "model": resolved_model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
            **extra,
        }

        session = await self._get_session()
        async with session.post(url, json=payload) as resp:
            if resp.status != 200:
                error_text = await resp.text()
                if _is_rate_limit(resp.status, error_text):
                    raise LLMRateLimitError(f"Rate limited: {error_text}")
                raise LLMProviderError(f"Stream error (HTTP {resp.status}): {error_text}")

            buffer = bytearray()
            async for raw_chunk in resp.content.iter_any():
                buffer.extend(raw_chunk)
                while b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    line = line.strip()
                    if not line or not line.startswith(b"data: "):
                        continue
                    data_str = line[6:].decode("utf-8")
                    if data_str == "[DONE]":
                        return
                    try:
                        chunk = __import__("json").loads(data_str)
                        yield chunk
                    except Exception as exc:
                        logger.warning("stream_parse_error: %s", exc)

    # ----- convenience methods for ORACLE task classes ---------------------

    async def reasoning(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> ChatResponse:
        """Convenience: single-turn reasoning request."""
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return await self.chat("reasoning", messages, **kwargs)

    async def fast_completion(
        self,
        prompt: str,
        system: Optional[str] = None,
        **kwargs: Any,
    ) -> ChatResponse:
        """Convenience: fast/cheap completion for routine tasks."""
        messages: List[Dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return await self.chat("fast", messages, **kwargs)


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------
llm = LiteLLMClient()
