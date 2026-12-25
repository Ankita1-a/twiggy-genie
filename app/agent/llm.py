"""Free-tier LLMs behind one streaming interface.

Every provider speaks the OpenAI chat format. When one hits its limit or fails, the next in
LLM_MODELS takes over, as long as nothing has been shown to the user yet.
"""

import asyncio
import json
import logging
import re
import time
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any

import httpx2

from app.config import Settings, get_settings

log = logging.getLogger("twiggy.llm")

# US dollars per million tokens (input, output) on each paid tier. We pay nothing. These only
# let the evals report what the same calls would cost. Checked December 2026.
PAID_PRICES = {
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-3.1-flash-lite": (0.25, 1.50),
    "openai/gpt-oss-120b": (0.33, 0.71),
}
MAX_WAIT_SECONDS = 40
# Gemini 3 refuses a tool call in the history that has no signature. This documented value marks
# calls that another model made.
_SKIP_SIGNATURE = {"google": {"thought_signature": "skip_thought_signature_validator"}}


class LLMUnavailable(Exception):
    """No provider can answer right now."""


@dataclass
class Completion:
    message: dict[str, Any]
    model: str
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def paid_cost(self) -> float:
        price_in, price_out = PAID_PRICES.get(self.model, (0.0, 0.0))
        return (self.input_tokens * price_in + self.output_tokens * price_out) / 1_000_000


@dataclass
class Provider:
    kind: str
    model: str
    url: str
    key: str
    rpm: int
    ready_at: float = 0.0
    plain: bool = False  # leave out optional settings, after a request with them was refused
    calls: deque[float] = field(default_factory=deque)

    def wait(self, now: float) -> float:
        """Seconds until this provider may be called."""
        while self.calls and self.calls[0] <= now - 60:
            self.calls.popleft()
        window = self.calls[0] + 60 - now if len(self.calls) >= self.rpm else 0.0
        return max(0.0, self.ready_at - now, window)


class _Failed(Exception):
    def __init__(self, reason: str, cooldown: float):
        super().__init__(reason)
        self.cooldown = cooldown


class LLM:
    def __init__(self, settings: Settings):
        self.providers = _providers(settings)
        self._http = httpx2.AsyncClient(timeout=httpx2.Timeout(60, connect=10))

    async def aclose(self) -> None:
        await self._http.aclose()

    async def stream(
        self, messages: list[dict], tools: list[dict], use_tools: bool = True
    ) -> AsyncIterator[str | Completion]:
        """Yield pieces of text as they arrive, then one Completion."""
        if not self.providers:
            raise LLMUnavailable("No LLM key is set. Add GEMINI_API_KEY or GROQ_API_KEY.")
        waited = 0.0
        while True:
            now = time.monotonic()
            provider = min(self.providers, key=lambda p: p.wait(now))  # ties keep our order
            if (pause := provider.wait(now)) > 0:
                if waited + pause > MAX_WAIT_SECONDS:
                    raise LLMUnavailable("The free LLM limits are used up for now.")
                waited += pause
                await asyncio.sleep(pause)
                continue
            provider.calls.append(now)
            shown = False
            try:
                async for piece in self._call(provider, messages, tools, use_tools):
                    shown = True
                    yield piece
                return
            except (_Failed, httpx2.HTTPError) as error:
                cooldown = error.cooldown if isinstance(error, _Failed) else 20
                provider.ready_at = time.monotonic() + cooldown
                log.warning("%s failed, resting %.0fs: %s", provider.model, cooldown, error)
                if shown:
                    raise LLMUnavailable("The answer was cut off.") from None

    async def _call(
        self, provider: Provider, messages: list[dict], tools: list[dict], use_tools: bool
    ) -> AsyncIterator[str | Completion]:
        body: dict[str, Any] = {
            "model": provider.model,
            "messages": _for_provider(messages, provider),
            "tools": tools,
            "tool_choice": "auto" if use_tools else "none",
            "stream": True,
        }
        if not provider.plain:
            body["stream_options"] = {"include_usage": True}
            if not provider.model.startswith("gemma"):
                body["reasoning_effort"] = "low"
        headers = {"Authorization": f"Bearer {provider.key}"}
        async with self._http.stream(
            "POST", f"{provider.url}/chat/completions", json=body, headers=headers
        ) as response:
            if response.status_code >= 400:
                failure = _failure(response, (await response.aread()).decode(errors="replace"))
                if response.status_code == 400 and not provider.plain:
                    provider.plain, failure.cooldown = True, 0  # try once more, more simply
                raise failure
            text, calls, usage = "", _ToolCalls(), {}
            async for line in response.aiter_lines():
                data = line.removeprefix("data:").strip()
                if not line.startswith("data:") or data == "[DONE]":
                    continue
                chunk = json.loads(data)
                if "error" in chunk:
                    raise _Failed(str(chunk["error"])[:300], 20)
                usage = chunk.get("usage") or usage
                for choice in chunk.get("choices") or []:
                    delta = choice.get("delta") or {}
                    if piece := delta.get("content"):
                        text += piece
                        yield piece
                    calls.add(delta.get("tool_calls") or [])
        if not text and not calls.done:
            raise _Failed("empty answer", 2)
        message: dict[str, Any] = {"role": "assistant", "content": text, "_model": provider.model}
        if calls.done:
            message["tool_calls"] = calls.done
        yield Completion(
            message,
            provider.model,
            usage.get("prompt_tokens") or 0,
            usage.get("completion_tokens") or 0,
        )


class _ToolCalls:
    """Puts streamed pieces of tool calls together."""

    def __init__(self) -> None:
        self.done: list[dict] = []
        self._by_index: dict[int, dict] = {}

    def add(self, pieces: list[dict]) -> None:
        for piece in pieces:
            index = piece.get("index")
            call = self._by_index.get(index) if index is not None else None
            # Some providers send whole calls and reuse index 0, each with its own id.
            if call is None or (piece.get("id") and piece["id"] != call["id"]):
                call = {
                    "id": piece.get("id") or f"call_{time.time_ns()}_{len(self.done)}",
                    "type": "function",
                    "function": {"name": "", "arguments": ""},
                }
                self.done.append(call)
                if index is not None:
                    self._by_index[index] = call
            function = piece.get("function") or {}
            call["function"]["name"] += function.get("name") or ""
            call["function"]["arguments"] += function.get("arguments") or ""
            if piece.get("extra_content"):
                call["extra_content"] = piece["extra_content"]


def _for_provider(messages: list[dict], provider: Provider) -> list[dict]:
    """Drop our private "_" fields, and keep thought signatures only for the model they fit."""
    ready: list[dict] = []
    for message in messages:
        clean = {k: v for k, v in message.items() if not k.startswith("_")}
        if clean["role"] == "assistant" and "tool_calls" not in clean:
            if ready and ready[-1]["role"] == "assistant" and "tool_calls" not in ready[-1]:
                # Genie's words and the app's own line after them are one message to a model.
                ready[-1]["content"] += f"\n\n{clean['content']}"
                continue
        if calls := clean.get("tool_calls"):
            calls = [dict(call) for call in calls]
            if message.get("_model") != provider.model:
                for call in calls:
                    call.pop("extra_content", None)
            if provider.model.startswith("gemini"):
                calls[0].setdefault("extra_content", _SKIP_SIGNATURE)
            clean["tool_calls"] = calls
            clean["content"] = clean["content"] or None
        ready.append(clean)
    return ready


def _failure(response: httpx2.Response, body: str) -> _Failed:
    reason = f"HTTP {response.status_code}: {' '.join(body.split())[:300]}"
    if response.status_code == 429:
        if re.search(r"per\s*day|PerDay|\bRPD\b|\bTPD\b", body):
            return _Failed(reason, 3600)
        after = response.headers.get("retry-after") or ""
        in_body = re.search(
            r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"|try again in (\d+(?:\.\d+)?)s', body
        )
        if after.replace(".", "", 1).isdigit():
            return _Failed(reason, float(after) + 1)
        return _Failed(reason, float(in_body[1] or in_body[2]) + 1 if in_body else 30)
    if "tool_use_failed" in body:
        return _Failed(reason, 1)  # the model wrote a broken tool call: worth another try
    if response.status_code in {400, 401, 403, 404}:
        return _Failed(reason, 600)  # a wrong key, model or request will not fix itself
    return _Failed(reason, 20)


def _providers(settings: Settings) -> list[Provider]:
    access = {
        "gemini": (settings.gemini_base_url, settings.gemini_api_key.get_secret_value()),
        "groq": (settings.groq_base_url, settings.groq_api_key.get_secret_value()),
    }
    providers = []
    for entry in filter(None, (e.strip() for e in settings.llm_models.split(","))):
        kind, _, model = entry.partition(":")
        if kind not in access:
            raise ValueError(f"LLM_MODELS: '{entry}' must start with gemini: or groq:")
        url, key = access[kind]
        if key:
            providers.append(Provider(kind, model, url.rstrip("/"), key, settings.llm_rpm))
    return providers


_llm: LLM | None = None


def get_llm() -> LLM:
    global _llm
    if _llm is None:
        _llm = LLM(get_settings())
    return _llm


async def close_llm() -> None:
    global _llm
    if _llm is not None:
        await _llm.aclose()
        _llm = None
