"""Tool definitions and the one gate every action goes through.

The model can only ask for a tool by name. ``ToolRunner.run`` validates the
arguments, decides in code whether the user has to approve, runs the handler,
and records what really happened.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Awaitable, Callable

from pydantic import BaseModel, ConfigDict, ValidationError

from ..security.paths import PathDenied
from .platform_base import AutomationError

log = logging.getLogger(__name__)


class Args(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Risk(Enum):
    READ = "read"  # Looks something up. Never asks.
    ACT = "act"  # Changes something small. Asks only after reading untrusted text.
    CONFIRM = "confirm"  # Destructive or private. Always asks.


@dataclass
class ToolResult:
    message: str  # A sentence that is true and can be spoken as is.
    data: Any = None  # Extra detail for the model.
    ok: bool = True
    untrusted: bool = False  # Holds text written by someone other than the user.
    ui: dict | None = None  # Something for the interface to show, such as file results.


@dataclass
class Approval:
    """The question the user sees. It is written by code, never by the model."""

    title: str
    detail: str
    danger: bool = False


@dataclass
class Tool:
    name: str
    description: str
    args: type[Args]
    handler: Callable[..., ToolResult | Awaitable[ToolResult]]
    risk: Risk
    label: Callable[[Any], str]
    # Returns the approval to ask for, or None for the default. May raise to refuse early.
    approval: Callable[[Any], Approval | None] | None = None
    timeout: float = 45

    def schema(self) -> dict:
        schema = self.args.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        return {"name": self.name, "description": self.description, "input_schema": schema}


@dataclass
class TurnContext:
    """State for one user request."""

    tainted: bool = False
    ui: list[dict] = field(default_factory=list)


class ToolRunner:
    def __init__(self, ask: Callable[[Approval], Awaitable[bool]], record: Callable[..., None]):
        self.tools: dict[str, Tool] = {}
        self._ask = ask
        self._record = record

    def add(self, tool: Tool) -> None:
        if tool.name in self.tools:
            raise ValueError(f"Duplicate tool {tool.name}")
        self.tools[tool.name] = tool

    def schemas(self) -> list[dict]:
        return [tool.schema() for tool in self.tools.values()]

    async def run(self, name: str, raw_args: dict, turn: TurnContext) -> ToolResult:
        tool = self.tools.get(name)
        if tool is None:
            return ToolResult(f"There is no tool called {name}.", ok=False)
        try:
            args = tool.args.model_validate(raw_args)
        except ValidationError as error:
            problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
            return ToolResult(f"Those arguments weren't valid. {problems}", ok=False)

        label = tool.label(args)
        try:
            approval = await asyncio.to_thread(tool.approval, args) if tool.approval else None
            if approval is None and (tool.risk is Risk.CONFIRM or (tool.risk is Risk.ACT and turn.tainted)):
                why = "This came up while I was reading outside text, so I'm checking with you first." \
                    if tool.risk is Risk.ACT else ""
                approval = Approval(f"{label}?", why)
            if approval and not await self._ask(approval):
                self._record(name, label, "You said no, or didn't answer in time.", "declined")
                return ToolResult("The user did not approve this, so nothing was done. Don't try it another way.",
                                  ok=False)
            if inspect.iscoroutinefunction(tool.handler):
                work = tool.handler(args)
            else:
                work = asyncio.to_thread(tool.handler, args)
            result = await asyncio.wait_for(work, tool.timeout)
        except (AutomationError, PathDenied, ValueError) as error:
            result = ToolResult(str(error), ok=False)
        except asyncio.TimeoutError:
            result = ToolResult("That took too long, so I can't say whether it finished.", ok=False)
        except asyncio.CancelledError:
            self._record(name, label, "Interrupted. It may not have finished.", "failed")
            raise
        except PermissionError:
            result = ToolResult("The system denied access to that.", ok=False)
        except OSError as error:
            result = ToolResult(f"That didn't work: {error.strerror or error}.", ok=False)
        except Exception as error:
            log.exception("Tool %s crashed", name)
            result = ToolResult(f"That didn't work because of an internal error ({type(error).__name__}).", ok=False)

        turn.tainted = turn.tainted or result.untrusted
        if result.ui:
            turn.ui.append(result.ui)
        if tool.risk is not Risk.READ or not result.ok:
            self._record(name, label, result.message, "done" if result.ok else "failed")
        return result
