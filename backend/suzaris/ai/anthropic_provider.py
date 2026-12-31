"""Anthropic Claude, through the official SDK."""

from __future__ import annotations

from typing import AsyncIterator

import anthropic

from .base import Prompt, Provider, ProviderError, Reply, TextDelta


class AnthropicProvider(Provider):
    name = "anthropic"

    def __init__(self, api_key: str, model: str):
        self.model = model
        self._client = anthropic.AsyncAnthropic(api_key=api_key, max_retries=2, timeout=90)

    @staticmethod
    def _messages(messages: list[dict]) -> list[dict]:
        out = []
        for message in messages:
            if message.get("raw") and message.get("provider") == "anthropic":
                out.append({"role": message["role"], "content": message["raw"]})
                continue
            blocks = []
            for part in message["content"]:
                if part["type"] == "text":
                    if part["text"].strip():
                        blocks.append({"type": "text", "text": part["text"]})
                elif part["type"] == "tool_call":
                    blocks.append({"type": "tool_use", "id": part["id"], "name": part["name"], "input": part["args"]})
                else:
                    blocks.append({"type": "tool_result", "tool_use_id": part["id"], "content": part["text"],
                                   "is_error": part.get("is_error", False)})
            out.append({"role": message["role"], "content": blocks or [{"type": "text", "text": "(no reply)"}]})
        return out

    async def stream(self, prompt: Prompt) -> AsyncIterator[TextDelta | Reply]:
        system = [{"type": "text", "text": prompt.system, "cache_control": {"type": "ephemeral"}},
                  {"type": "text", "text": prompt.context}]
        try:
            async with self._client.messages.stream(
                model=self.model, max_tokens=4096, system=system, messages=self._messages(prompt.messages),
                tools=prompt.tools,
            ) as stream:
                async for text in stream.text_stream:
                    yield TextDelta(text)
                final = await stream.get_final_message()
        except anthropic.AuthenticationError as error:
            raise ProviderError("Anthropic rejected the API key. Check it in Settings.") from error
        except anthropic.PermissionDeniedError as error:
            raise ProviderError("This API key isn't allowed to use that model.") from error
        except anthropic.NotFoundError as error:
            raise ProviderError(f"Anthropic doesn't recognise the model {self.model}. Check it in Settings.") from error
        except anthropic.RateLimitError as error:
            raise ProviderError("Anthropic's rate limit was reached. Try again in a moment.") from error
        except anthropic.APIConnectionError as error:
            raise ProviderError("I can't reach Anthropic. Check the internet connection.", offline=True) from error
        except anthropic.APIStatusError as error:
            if error.status_code == 529:
                raise ProviderError("Anthropic is overloaded right now. Try again in a moment.") from error
            detail = error.body.get("error", {}).get("message", "") if isinstance(error.body, dict) else ""
            raise ProviderError(f"Anthropic returned an error. {detail or f'Status {error.status_code}.'}") from error

        content, raw = [], []
        for block in final.content:
            raw.append(block.model_dump(exclude_none=True, exclude={"parsed_output"}))
            if block.type == "text":
                content.append({"type": "text", "text": block.text})
            elif block.type == "tool_use":
                content.append({"type": "tool_call", "id": block.id, "name": block.name, "args": block.input or {}})
        yield Reply(content, raw, final.stop_reason == "max_tokens", final.stop_reason == "refusal")

    async def close(self) -> None:
        await self._client.close()
