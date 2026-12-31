"""Servers with an OpenAI-style chat completions API: Google Gemini, OpenAI, Ollama, LM Studio and others."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator

import httpx

from .base import Prompt, Provider, ProviderError, Reply, TextDelta


log = logging.getLogger(__name__)


class Busy(ProviderError):
    """Overloaded or rate limited. Worth another try, and built-in commands can step in."""

    def __init__(self, message: str):
        super().__init__(message, offline=True)


def error_text(body: bytes) -> str:
    """The readable part of an error reply, whichever shape the server uses."""
    try:
        data = json.loads(body)
        data = data[0] if isinstance(data, list) else data
        error = data.get("error", data)
        return str(error.get("message", "") if isinstance(error, dict) else error)[:200]
    except (ValueError, AttributeError, IndexError):
        return ""


def simple_schema(schema: dict) -> dict:
    """Keep only the JSON Schema parts every server accepts. The tool gate still checks the full rules."""
    out = {}
    options = [o for o in schema.get("anyOf", []) if o.get("type") != "null"]
    for key, value in {**schema, **(options[0] if options else {})}.items():
        if key in {"type", "description", "required"}:
            out[key] = value
        elif key == "enum":
            out[key] = [v for v in value if v != ""]
        elif key == "items":
            out[key] = simple_schema(value)
        elif key == "properties":
            out[key] = {name: simple_schema(prop) for name, prop in value.items()}
    return out


class OpenAICompatibleProvider(Provider):
    name = "openai_compatible"
    extra_body: dict = {}
    fallback_models: tuple[str, ...] = ()
    retry_delays: tuple[float, ...] = (1.0, 3.0)

    def __init__(self, api_key: str, model: str, base_url: str):
        self.model, self.base_url = model, base_url
        self._active = model  # The model in use for this turn.
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(120, connect=8))

    def _call(self, part: dict) -> dict:
        call = {"id": part["id"], "type": "function",
                "function": {"name": part["name"], "arguments": json.dumps(part["args"])}}
        # Gemini signs its tool calls and rejects them if the signature isn't sent back unchanged.
        extra = part.get("extra") or {}
        return {**call, "extra_content": extra["content"]} if extra.get("model") == self._active else call

    def _messages(self, prompt: Prompt) -> list[dict]:
        out: list[dict] = [{"role": "system", "content": f"{prompt.system}\n\n{prompt.context}"}]
        for message in prompt.messages:
            text = "\n".join(p["text"] for p in message["content"] if p["type"] == "text")
            if message["role"] == "assistant":
                calls = [self._call(p) for p in message["content"] if p["type"] == "tool_call"]
                out.append({"role": "assistant", "content": text, **({"tool_calls": calls} if calls else {})})
                continue
            out += [{"role": "tool", "tool_call_id": p["id"], "content": p["text"]}
                    for p in message["content"] if p["type"] == "tool_result"]
            if text:
                out.append({"role": "user", "content": text})
        return out

    async def stream(self, prompt: Prompt) -> AsyncIterator[TextDelta | Reply]:
        mid_turn = any(p["type"] == "tool_result" for p in prompt.messages[-1]["content"]) if prompt.messages else False
        if mid_turn:
            # Signed tool calls belong to the model that made them, so finish the turn with it.
            plan = [(0.0, self._active)] + [(delay, self._active) for delay in self.retry_delays]
        else:
            others = [m for m in self.fallback_models if m != self.model]
            plan = [(0.0, m) for m in (self.model, *others)] + [(self.retry_delays[-1], self.model)]
        for position, (delay, model) in enumerate(plan):
            await asyncio.sleep(delay)
            self._active = model
            try:
                async for event in self._attempt(prompt):
                    yield event
                return
            except Busy as error:  # Raised before any text, so nothing is ever said twice.
                log.info("%s is busy: %s", model, error)
                if position == len(plan) - 1:
                    raise

    async def _attempt(self, prompt: Prompt) -> AsyncIterator[TextDelta | Reply]:
        body = {"model": self._active, "stream": True, "messages": self._messages(prompt),
                **self.extra_body}
        if prompt.tools:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"],
                **({"parameters": simple_schema(t["input_schema"])} if t["input_schema"].get("properties") else {})}}
                for t in prompt.tools]
        text, calls, finish = "", {}, None
        try:
            async with self._client.stream("POST", f"{self.base_url}/chat/completions", json=body) as response:
                if response.status_code >= 400:
                    raw = await response.aread()
                    detail, status = error_text(raw), response.status_code
                    if b"API key not valid" in raw or b"API_KEY_INVALID" in raw:
                        status = 401  # Gemini reports a bad key as 400.
                    if status == 429:
                        raise Busy("The AI's usage limit was reached. Wait a minute and try again. If it keeps "
                                   "happening, today's allowance may be used up.")
                    if status >= 500:
                        raise Busy("The AI is overloaded right now. Try again in a minute.")
                    reason = {401: "The AI server rejected the API key. Check it in Settings.",
                              404: f"The AI server doesn't have the model {self._active}. Check it in Settings."}
                    raise ProviderError(reason.get(status,
                                                   f"The AI server returned an error ({status}). {detail}"))
                async for line in response.aiter_lines():
                    if not line.startswith("data:") or line[5:].strip() == "[DONE]":
                        continue
                    choices = json.loads(line[5:]).get("choices") or []
                    if not choices:
                        continue
                    finish = choices[0].get("finish_reason") or finish
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        text += delta["content"]
                        yield TextDelta(delta["content"])
                    for part in delta.get("tool_calls") or []:
                        slot = part.get("index", 0)
                        # Some servers number every parallel call 0, so a new id also starts a new call.
                        while slot in calls and part.get("id") and calls[slot]["id"] not in {"", part["id"]}:
                            slot += 1
                        call = calls.setdefault(slot, {"id": "", "name": "", "args": "", "extra": None})
                        call["extra"] = part.get("extra_content") or call["extra"]
                        call["id"] = part.get("id") or call["id"]
                        function = part.get("function") or {}
                        call["name"] += function.get("name") or ""
                        call["args"] += function.get("arguments") or ""
        except httpx.TransportError as error:
            raise ProviderError(f"I can't reach the AI server at {self.base_url}.", offline=True) from error
        except json.JSONDecodeError as error:
            raise ProviderError("The AI server sent a reply I couldn't read.") from error
        content: list[dict] = [{"type": "text", "text": text}] if text else []
        for position, call in sorted(calls.items()):
            try:
                args = json.loads(call["args"] or "{}")
            except json.JSONDecodeError:
                args = {"invalid_json": call["args"][:200]}  # Fails validation, so the model can retry.
            content.append({"type": "tool_call", "id": call["id"] or f"call_{position}", "name": call["name"],
                            "args": args if isinstance(args, dict) else {"invalid_json": str(args)[:200]},
                            **({"extra": {"model": self._active, "content": call["extra"]}} if call["extra"] else {})})
        yield Reply(content, None, finish == "length")

    async def close(self) -> None:
        await self._client.aclose()


class GeminiProvider(OpenAICompatibleProvider):
    """Google Gemini. Its API key has a free tier."""

    name = "gemini"
    fallback_models = ("gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite")
    extra_body = {"reasoning_effort": "low"}  # Spoken replies need to start quickly.

    def __init__(self, api_key: str, model: str):
        super().__init__(api_key, model, "https://generativelanguage.googleapis.com/v1beta/openai")
