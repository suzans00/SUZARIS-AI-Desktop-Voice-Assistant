"""The contract every AI provider implements.

Messages use one neutral format so a provider can be swapped mid-conversation:

    {"role": "user", "content": [{"type": "text", "text": "..."}]}
    {"role": "assistant", "content": [{"type": "text", ...},
                                      {"type": "tool_call", "id", "name", "args"}]}
    {"role": "user", "content": [{"type": "tool_result", "id", "text", "is_error"}]}
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncIterator


class ProviderError(RuntimeError):
    """The provider failed. The message is safe to show and speak."""

    def __init__(self, message: str, *, offline: bool = False):
        super().__init__(message)
        self.offline = offline


@dataclass
class TextDelta:
    text: str


@dataclass
class Reply:
    """The finished message. ``raw`` holds provider blocks to send back unchanged."""

    content: list[dict]
    raw: list[dict] | None = None
    truncated: bool = False
    refused: bool = False


@dataclass
class Prompt:
    system: str  # Stable text, so providers can cache it.
    context: str  # Changes per turn: time, memories, state.
    messages: list[dict]
    tools: list[dict] = field(default_factory=list)


class Provider(ABC):
    name: str

    @abstractmethod
    def stream(self, prompt: Prompt) -> AsyncIterator[TextDelta | Reply]:
        """Yield text as it arrives, then exactly one ``Reply``."""

    async def close(self) -> None:
        """Release network resources."""
