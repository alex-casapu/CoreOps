"""
Privacy Router — the SOLE authorised caller of external LLMs.

Architectural rule (Invariante 5):
  No other module may import anthropic, openai, or use httpx to contact
  openrouter.ai / anthropic.com / openai.com.
  The CI script backend/scripts/check_llm_imports.py enforces this.

Public interface:
  router = PrivacyRouter(settings)
  async for token in router.chat(messages):
      ...
  stats = router.last_call_stats  # available after the generator is exhausted
"""

import asyncio
import json
import time
import uuid
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

import httpx
import structlog

from caro.config import Settings

logger = structlog.get_logger(__name__)

_OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
_OPENROUTER_EMBED_URL = "https://openrouter.ai/api/v1/embeddings"
_EMBEDDING_DIM = 1536  # openai/text-embedding-3-small
_MOCK_TOKENS = [
    "I'm",
    "Caro,",
    "your",
    "executive",
    "assistant.",
    "I'm",
    "here",
    "to",
    "help",
    "you",
    "manage",
    "emails,",
    "calendar,",
    "and",
    "tasks.",
    "What",
    "would",
    "you",
    "like",
    "to",
    "work",
    "on",
    "today?",
]


class ModelTier(StrEnum):
    ECONOMY = "economy"  # → anthropic/claude-haiku-4-5  (fast, cheap)
    PREMIUM = "premium"  # → anthropic/claude-sonnet-4-5 (more capable)


_TIER_MODEL: dict[ModelTier, str] = {
    ModelTier.ECONOMY: "anthropic/claude-haiku-4-5",
    ModelTier.PREMIUM: "anthropic/claude-sonnet-4-5",
}


@dataclass
class CallStats:
    """Populated after chat() generator is exhausted."""

    model: str = ""
    tier: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    cost_usd_estimate: Decimal = field(default_factory=lambda: Decimal("0"))


@dataclass
class ToolCall:
    """A tool call requested by the LLM during a chat_with_tools() call."""

    id: str
    name: str
    arguments: dict[str, Any]

    def to_assistant_message(self) -> dict[str, Any]:
        """Format as the assistant message that triggered this tool call."""
        return {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": self.id,
                    "type": "function",
                    "function": {
                        "name": self.name,
                        "arguments": json.dumps(self.arguments),
                    },
                }
            ],
        }

    @staticmethod
    def tool_result_message(tool_call_id: str, content: str) -> dict[str, Any]:
        """Format as a tool result message for the next LLM call."""
        return {
            "role": "tool",
            "tool_call_id": tool_call_id,
            "content": content,
        }


@dataclass
class ToolCallResult:
    """
    Filled in-place after chat_with_tools() generator is exhausted.
    Pattern mirrors CallStats — pass an instance in, check it after.
    """

    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: str = "stop"


class PrivacyRouter:
    """
    Streams LLM responses from OpenRouter.

    Usage::

        stats = CallStats()
        async for token in privacy_router.chat(messages, stats=stats):
            yield token          # forward to client
        # stats is now populated
        await _write_log(db, stats)
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    # ── Provider resolution (OpenRouter by default, override via LLM_* env) ──────

    @property
    def _api_key(self) -> str:
        return self._settings.llm_api_key or self._settings.openrouter_api_key

    @property
    def _base_url(self) -> str:
        return (self._settings.llm_base_url or "https://openrouter.ai/api/v1").rstrip("/")

    @property
    def _chat_url(self) -> str:
        return self._base_url + "/chat/completions"

    @property
    def _embed_url(self) -> str:
        return self._base_url + "/embeddings"

    def _model(self, tier: ModelTier) -> str:
        model = (
            self._settings.llm_model_premium
            if tier is ModelTier.PREMIUM
            else self._settings.llm_model_economy
        )
        if not model:
            raise RuntimeError(
                f"LLM model for tier {tier.name} is not configured (set LLM_MODEL_{tier.name})"
            )
        return model

    @staticmethod
    def count_tokens(text: str) -> int:
        """
        Conservative token estimate: 1 token ≈ 4 characters.
        Avoids adding a tokenizer dependency; accurate within ±15% for typical text.
        """
        return max(1, len(text) // 4)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        tier: ModelTier = ModelTier.ECONOMY,
        tenant_id: uuid.UUID | None = None,
        stats: CallStats | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Async generator that yields content tokens.
        Populates *stats* in-place when done (if provided).
        """
        if self._settings.mock_llm:
            async for token in self._mock_stream(tier, stats):
                yield token
        else:
            async for token in self._openrouter_stream(messages, tier, tenant_id, stats):
                yield token

    async def chat_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tier: ModelTier = ModelTier.PREMIUM,
        tenant_id: uuid.UUID | None = None,
        stats: CallStats | None = None,
        tool_call_result: ToolCallResult | None = None,
    ) -> AsyncGenerator[str, None]:
        """
        Like chat() but includes tool definitions.

        The LLM can respond with:
          - Content tokens   → yielded as usual (real-time streaming)
          - Tool calls       → accumulated in tool_call_result (not yielded)

        After exhausting the generator, check tool_call_result.tool_calls.
        If tool_calls is non-empty, execute them and call again with results.
        """
        if self._settings.mock_llm:
            # In mock mode: no tool calls, just stream a generic response
            async for token in self._mock_stream(tier, stats):
                yield token
        else:
            async for token in self._openrouter_stream_with_tools(
                messages, tools or [], tier, tenant_id, stats, tool_call_result
            ):
                yield token

    async def chat_complete(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        tier: ModelTier = ModelTier.PREMIUM,
        tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """
        Non-streaming call. Returns {content, tool_calls, finish_reason}.
        Use for lightweight tool-selection calls where latency matters less
        than simplicity (e.g. intent classification with tools).
        """
        if self._settings.mock_llm:
            return {"content": "Mock response.", "tool_calls": [], "finish_reason": "stop"}

        model = self._model(tier)
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "HTTP-Referer": "https://caro.app",
            "X-Title": "Caro",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": False,
        }
        if tools:
            body["tools"] = tools

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client:
                response = await client.post(self._chat_url, headers=headers, json=body)
                response.raise_for_status()
                data = response.json()

            msg = data["choices"][0]["message"]
            finish_reason = data["choices"][0].get("finish_reason", "stop")

            raw_tool_calls = msg.get("tool_calls") or []
            parsed: list[ToolCall] = []
            for tc in raw_tool_calls:
                try:
                    args = json.loads(tc["function"]["arguments"])
                except (json.JSONDecodeError, KeyError):
                    args = {}
                parsed.append(ToolCall(id=tc["id"], name=tc["function"]["name"], arguments=args))

            return {
                "content": msg.get("content"),
                "tool_calls": parsed,
                "finish_reason": finish_reason,
            }
        except httpx.HTTPStatusError as exc:
            logger.error("privacy_router.chat_complete_error", status=exc.response.status_code)
            raise
        except httpx.RequestError as exc:
            logger.error("privacy_router.chat_complete_request_error", error=str(exc))
            raise

    # ── Mock implementation ────────────────────────────────────────────────────

    async def _mock_stream(
        self,
        tier: ModelTier,
        stats: CallStats | None,
    ) -> AsyncGenerator[str, None]:
        model = self._model(tier)
        t0 = time.monotonic()
        tokens_out = 0

        for word in _MOCK_TOKENS:
            token = word + " "
            yield token
            tokens_out += 1
            await asyncio.sleep(0.05)  # simulate streaming latency

        latency_ms = int((time.monotonic() - t0) * 1000)
        if stats is not None:
            stats.model = model
            stats.tier = tier.value
            stats.tokens_in = 10  # mock — system prompt estimate
            stats.tokens_out = tokens_out
            stats.latency_ms = latency_ms
            stats.cost_usd_estimate = Decimal("0")  # no cost in mock mode

        logger.info(
            "privacy_router.mock_response",
            model=model,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
        )

    # ── Real OpenRouter implementation ────────────────────────────────────────

    async def _openrouter_stream(
        self,
        messages: list[dict[str, Any]],
        tier: ModelTier,
        tenant_id: uuid.UUID | None,
        stats: CallStats | None,
    ) -> AsyncGenerator[str, None]:
        model = self._model(tier)
        t0 = time.monotonic()
        tokens_in = 0
        tokens_out = 0
        content_buf: list[str] = []

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "HTTP-Referer": "https://caro.app",
            "X-Title": "Caro",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        try:
            async with (
                httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=10.0)) as client,
                client.stream("POST", self._chat_url, headers=headers, json=body) as response,
            ):
                response.raise_for_status()

                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data: "):
                        continue

                    data = line[6:]
                    if data == "[DONE]":
                        break

                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    # Extract usage stats from the final chunk
                    if usage := chunk.get("usage"):
                        tokens_in = usage.get("prompt_tokens", tokens_in)
                        tokens_out = usage.get("completion_tokens", tokens_out)

                    choices = chunk.get("choices", [])
                    if not choices:
                        continue

                    delta = choices[0].get("delta", {})
                    if content := delta.get("content"):
                        content_buf.append(content)
                        yield content

        except httpx.HTTPStatusError as exc:
            logger.error(
                "privacy_router.http_error",
                status=exc.response.status_code,
                body=repr(exc)[:200],
            )
            raise
        except httpx.RequestError as exc:
            logger.error("privacy_router.request_error", error=str(exc))
            raise

        latency_ms = int((time.monotonic() - t0) * 1000)

        # Fallback token count: estimate from content length if OpenRouter didn't send usage
        if tokens_out == 0:
            tokens_out = max(1, len("".join(content_buf)) // 4)

        from caro.privacy_router.models import LLMCallLog  # avoid circular at module level

        cost = LLMCallLog.estimate_cost(model, tokens_in, tokens_out)

        if stats is not None:
            stats.model = model
            stats.tier = tier.value
            stats.tokens_in = tokens_in
            stats.tokens_out = tokens_out
            stats.latency_ms = latency_ms
            stats.cost_usd_estimate = cost

        logger.info(
            "privacy_router.call_complete",
            model=model,
            tier=tier.value,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            cost_usd=str(cost),
            tenant_id=str(tenant_id) if tenant_id else None,
        )

    async def _openrouter_stream_with_tools(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tier: ModelTier,
        tenant_id: uuid.UUID | None,
        stats: CallStats | None,
        tool_call_result: ToolCallResult | None,
    ) -> AsyncGenerator[str, None]:
        """
        Streaming call that handles BOTH content tokens and tool_calls.

        Content tokens are yielded immediately (real-time streaming).
        Tool call fragments are accumulated and, after [DONE], parsed
        into ToolCall objects stored in tool_call_result.
        """
        model = self._model(tier)
        t0 = time.monotonic()
        tokens_in = 0
        tokens_out = 0
        content_buf: list[str] = []

        # Accumulator for streaming tool_call deltas
        # OpenAI format: [{index: int, id: str, function: {name: str, arguments: str}}]
        tc_buf: dict[int, dict[str, Any]] = {}
        finish_reason = "stop"

        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "HTTP-Referer": "https://caro.app",
            "X-Title": "Caro",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            body["tools"] = tools

        try:
            async with (
                httpx.AsyncClient(timeout=httpx.Timeout(90.0, connect=10.0)) as client,
                client.stream("POST", self._chat_url, headers=headers, json=body) as response,
            ):
                response.raise_for_status()

                async for raw_line in response.aiter_lines():
                    line = raw_line.strip()
                    if not line or not line.startswith("data: "):
                        continue
                    data = line[6:]
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        continue

                    if usage := chunk.get("usage"):
                        tokens_in = usage.get("prompt_tokens", tokens_in)
                        tokens_out = usage.get("completion_tokens", tokens_out)

                    choices = chunk.get("choices", [])
                    if not choices:
                        continue

                    choice = choices[0]
                    fr = choice.get("finish_reason")
                    if fr:
                        finish_reason = fr

                    delta = choice.get("delta", {})

                    # ── Content token ─────────────────────────────────────────
                    if content := delta.get("content"):
                        content_buf.append(content)
                        yield content

                    # ── Tool call delta ───────────────────────────────────────
                    for tc_delta in delta.get("tool_calls", []):
                        idx = tc_delta.get("index", 0)
                        if idx not in tc_buf:
                            tc_buf[idx] = {"id": "", "name": "", "arguments": ""}
                        if tc_id := tc_delta.get("id"):
                            tc_buf[idx]["id"] = tc_id
                        func = tc_delta.get("function", {})
                        if name := func.get("name"):
                            tc_buf[idx]["name"] = name
                        if args_fragment := func.get("arguments"):
                            tc_buf[idx]["arguments"] += args_fragment

        except httpx.HTTPStatusError as exc:
            logger.error(
                "privacy_router.tools_stream_http_error",
                status=exc.response.status_code,
                body=repr(exc)[:200],
            )
            raise
        except httpx.RequestError as exc:
            logger.error("privacy_router.tools_stream_request_error", error=str(exc))
            raise

        # ── Parse accumulated tool calls ──────────────────────────────────────
        if tool_call_result is not None:
            tool_call_result.finish_reason = finish_reason
            for idx in sorted(tc_buf.keys()):
                tc = tc_buf[idx]
                try:
                    args = json.loads(tc["arguments"]) if tc["arguments"] else {}
                except json.JSONDecodeError:
                    args = {"_raw": tc["arguments"]}
                tool_call_result.tool_calls.append(
                    ToolCall(id=tc["id"] or f"call_{idx}", name=tc["name"], arguments=args)
                )

        # ── Stats ─────────────────────────────────────────────────────────────
        latency_ms = int((time.monotonic() - t0) * 1000)
        if tokens_out == 0 and content_buf:
            tokens_out = max(1, len("".join(content_buf)) // 4)

        from caro.privacy_router.models import LLMCallLog

        cost = LLMCallLog.estimate_cost(model, tokens_in, tokens_out)
        if stats is not None:
            stats.model = model
            stats.tier = tier.value
            stats.tokens_in = tokens_in
            stats.tokens_out = tokens_out
            stats.latency_ms = latency_ms
            stats.cost_usd_estimate = cost

        logger.info(
            "privacy_router.tools_call_complete",
            model=model,
            tier=tier.value,
            finish_reason=finish_reason,
            tool_calls=len(tc_buf),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            tenant_id=str(tenant_id) if tenant_id else None,
        )

    # ── Embedding ─────────────────────────────────────────────────────────────

    async def embed(self, text: str) -> list[float]:
        """
        Generate a text embedding vector.

        Mock mode returns a zero vector (length _EMBEDDING_DIM).
        Real mode calls the configured OpenAI-compatible embeddings endpoint.
        mock_embeddings stays on when the chat provider (e.g. Ollama Cloud)
        has no 1536-dim embed model that matches the pgvector column.
        """
        if self._settings.mock_llm or self._settings.mock_embeddings:
            return [0.0] * _EMBEDDING_DIM

        model = self._settings.embedding_model
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "HTTP-Referer": "https://caro.app",
            "X-Title": "Caro",
            "Content-Type": "application/json",
        }
        body = {"model": model, "input": text}

        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
                response = await client.post(self._embed_url, headers=headers, json=body)
                response.raise_for_status()
                data = response.json()
                embedding: list[float] = data["data"][0]["embedding"]
                logger.debug(
                    "privacy_router.embed_complete",
                    model=model,
                    dim=len(embedding),
                )
                return embedding
        except httpx.HTTPStatusError as exc:
            logger.error(
                "privacy_router.embed_http_error",
                status=exc.response.status_code,
                body=repr(exc)[:200],
            )
            raise
        except httpx.RequestError as exc:
            logger.error("privacy_router.embed_request_error", error=str(exc))
            raise
