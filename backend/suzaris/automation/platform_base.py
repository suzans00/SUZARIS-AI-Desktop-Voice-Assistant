"""What SUZARIS needs from an operating system, and the pick for this one."""

from __future__ import annotations

import difflib
import re
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

ALIASES = {
    "chrome": "google chrome",
    "vs code": "visual studio code",
    "vscode": "visual studio code",
    "code": "visual studio code",
    "edge": "microsoft edge",
    "explorer": "file explorer",
    "files": "file explorer",
    "calc": "calculator",
    "cmd": "command prompt",
    "powerpoint": "powerpoint",
    "excel": "excel",
    "word": "word",
    "teams": "microsoft teams",
    "store": "microsoft store",
    "browser": "google chrome",
}


class AutomationError(RuntimeError):
    """An action failed. The message is safe to read aloud."""


@dataclass(frozen=True)
class App:
    name: str
    target: str


def _words(text: str) -> str:
    return " ".join(re.findall(r"\w+", text.casefold()))


def match_app(query: str, apps: list[App]) -> App | None:
    wanted = _words(re.sub(r"\b(app|application|program|the|my)\b", "", query, flags=re.IGNORECASE))
    if not wanted:
        return None
    for name in dict.fromkeys((ALIASES.get(wanted, wanted), wanted)):
        exact = [a for a in apps if _words(a.name) == name]
        if exact:
            return exact[0]
        parts = [a for a in apps if re.search(rf"\b{re.escape(name)}", _words(a.name))
                 and not re.search(r"\b(uninstall|help|readme|documentation|manual)\b", _words(a.name))]
        if parts:
            return min(parts, key=lambda a: len(a.name))
    scored = [(difflib.SequenceMatcher(None, wanted, _words(a.name)).ratio(), a) for a in apps]
    best = max(scored, default=(0, None), key=lambda pair: pair[0])
    return best[1] if best[0] >= 0.78 else None


class Platform(ABC):
    @abstractmethod
    def list_apps(self) -> list[App]: ...

    @abstractmethod
    def launch(self, app: App) -> bool:
        """Start the app. True once a window or process is seen, False if unconfirmed."""

    @abstractmethod
    def close_app(self, name: str) -> str:
        """Ask the app to close, as its X button would. Returns what happened."""

    @abstractmethod
    def open_path(self, path: Path) -> None: ...

    @abstractmethod
    def reveal(self, path: Path) -> None: ...

    @abstractmethod
    def open_url(self, url: str) -> None: ...

    @abstractmethod
    def windows(self) -> list[str]: ...

    @abstractmethod
    def control_window(self, title: str, action: str) -> str: ...

    @abstractmethod
    def read_clipboard(self) -> str: ...

    @abstractmethod
    def system_commands(self) -> dict[str, "SystemCommand"]: ...

    @abstractmethod
    def media(self, action: str, times: int = 1) -> None: ...


@dataclass(frozen=True)
class SystemCommand:
    """One entry in the approved list. The model picks a name, never the arguments."""

    description: str
    argv: tuple[str, ...]
    needs_approval: bool = False
    shows_output: bool = False


def current_platform() -> Platform:
    if sys.platform == "win32":
        from .platform_windows import WindowsPlatform

        return WindowsPlatform()
    from .platform_posix import PosixPlatform

    return PosixPlatform()
