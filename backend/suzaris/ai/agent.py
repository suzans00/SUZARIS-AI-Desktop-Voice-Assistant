"""The reasoning loop: ask the model, run the tools it picks, repeat until it answers."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from ..automation.registry import ToolRunner, TurnContext
from .base import Prompt, Provider, ProviderError, Reply, TextDelta
from .local_intents import parse

log = logging.getLogger(__name__)

MAX_STEPS = 12
KEPT_TURNS = 16
Emit = Callable[[str], Awaitable[None]]


@dataclass
class TurnRecord:
    """Everything said and done in one turn. Valid to save at any moment."""

    messages: list[dict] = field(default_factory=list)
    text: str = ""
    error: str = ""

    def seal(self) -> None:
        """Answer any tool call that was cut off, so the history stays valid."""
        if self.messages and self.messages[-1]["role"] == "assistant":
            open_calls = [p for p in self.messages[-1]["content"] if p["type"] == "tool_call"]
            if open_calls:
                self.messages.append({"role": "user", "content": [
                    {"type": "tool_result", "id": p["id"], "is_error": True,
                     "text": "The user interrupted. This may not have finished."} for p in open_calls]})
        if self.messages and self.messages[-1]["role"] == "user":
            self.messages.append({"role": "assistant", "content": [
                {"type": "text", "text": "(The user interrupted me here.)" if not self.error
                    else f"(I hit an error: {self.error})"}]})


def history(turns: list[dict]) -> list[dict]:
    """Earlier turns as messages, with bulky or untrusted tool output left out."""
    messages: list[dict] = []
    for turn in turns[-KEPT_TURNS:]:
        for message in turn["messages"]:
            content = []
            for part in message["content"]:
                if part["type"] == "tool_result":
                    if part.get("untrusted"):
                        part = {**part, "text": "[Contents left out. Use the tool again if they're needed.]"}
                    elif len(part["text"]) > 1500:
                        part = {**part, "text": part["text"][:1500] + " …"}
                content.append(part)
            messages.append({"role": message["role"], "content": content})
    return messages


class Agent:
    def __init__(self, runner: ToolRunner, provider: Provider | None):
        self.runner, self.provider = runner, provider

    async def run(self, text: str, earlier: list[dict], system: str, context: str, record: TurnRecord,
                  turn: TurnContext, emit: Emit) -> None:
        record.messages.append({"role": "user", "content": [{"type": "text", "text": text}]})
        if self.provider is None:
            await self._run_local(text, record, turn, emit, "")
            return
        try:
            await self._run_model(earlier, system, context, record, turn, emit)
        except ProviderError as error:
            log.warning("Provider error: %s", error)
            if error.offline and len(record.messages) == 1:
                await self._run_local(text, record, turn, emit, str(error))
            else:
                record.error = str(error)

    async def _run_model(self, earlier: list[dict], system: str, context: str, record: TurnRecord,
                         turn: TurnContext, emit: Emit) -> None:
        for step in range(MAX_STEPS):
            tools = self.runner.schemas()
            reply: Reply | None = None
            if record.text and not record.text.endswith((" ", "\n")):
                record.text += " "
                await emit(" ")
            async for event in self.provider.stream(Prompt(system, context, earlier + record.messages, tools)):
                if isinstance(event, TextDelta):
                    record.text += event.text
                    await emit(event.text)
                else:
                    reply = event
            assert reply is not None
            if reply.refused:
                record.error = "The AI provider declined to answer that."
                return
            calls = [p for p in reply.content if p["type"] == "tool_call"]
            if reply.truncated and calls:
                record.error = "The reply was cut off before I could act on it."
                return
            record.messages.append({"role": "assistant", "content": reply.content or [{"type": "text", "text": ""}],
                                    "raw": reply.raw, "provider": self.provider.name})
            if not calls:
                if not record.text.strip():
                    record.error = "The AI provider sent back an empty reply."
                return
            results = []
            for call in calls:  # One at a time, since steps can depend on each other.
                outcome = await self.runner.run(call["name"], call["args"], turn)
                body = {"ok": outcome.ok, "message": outcome.message}
                if outcome.data is not None:
                    body["data"] = outcome.data
                results.append({"type": "tool_result", "id": call["id"], "is_error": not outcome.ok,
                                "text": json.dumps(body, ensure_ascii=False, default=str)[:60_000],
                                "untrusted": outcome.untrusted})
            record.messages.append({"role": "user", "content": results})
        record.error = "That needed more steps than I allow in one go, so I stopped."

    async def _run_local(self, text: str, record: TurnRecord, turn: TurnContext, emit: Emit, why: str) -> None:
        intent = parse(text)
        if intent is None:
            answer = (f"{why} " if why else "") + \
                "I can handle everyday commands on my own, like opening apps or finding files, but I need an AI " \
                "provider for that one." + ("" if why else " You can add a key in Settings.")
        else:
            result = await self.runner.run(intent[0], intent[1], turn)
            answer = result.message
            if not result.ok and answer.startswith("The user did not approve"):
                answer = "Okay, I left it alone."
        record.text = answer
        record.messages.append({"role": "assistant", "content": [{"type": "text", "text": answer}]})
        await emit(answer)
