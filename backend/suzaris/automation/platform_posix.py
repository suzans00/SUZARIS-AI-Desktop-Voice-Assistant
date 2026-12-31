"""A smaller Linux adapter, used for development and the automated tests."""

from __future__ import annotations

import configparser
import re
import shutil
import subprocess
import time
from pathlib import Path

import psutil

from .platform_base import App, AutomationError, Platform, SystemCommand


def _spawn(argv: list[str]) -> subprocess.Popen:
    try:
        return subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as error:
        raise AutomationError(f"I couldn't start {Path(argv[0]).name}: {error.strerror}") from error


class PosixPlatform(Platform):
    def list_apps(self) -> list[App]:
        apps = {}
        for folder in (Path("/usr/share/applications"), Path.home() / ".local/share/applications"):
            for file in folder.glob("*.desktop") if folder.is_dir() else ():
                parser = configparser.ConfigParser(interpolation=None, strict=False)
                try:
                    parser.read(file, encoding="utf-8")
                    entry = parser["Desktop Entry"]
                    if entry.get("NoDisplay") != "true":
                        apps[entry["Name"]] = App(entry["Name"], re.sub(r"%\w", "", entry["Exec"]).strip())
                except (configparser.Error, KeyError, UnicodeDecodeError):
                    continue
        return sorted(apps.values(), key=lambda a: a.name.casefold())

    def launch(self, app: App) -> bool:
        process = _spawn(app.target.split())
        time.sleep(0.4)
        if process.poll() not in (None, 0):
            raise AutomationError(f"{app.name} closed again right away.")
        return True

    def close_app(self, name: str) -> str:
        matches = [p for p in psutil.process_iter(["name"])
                   if (p.info["name"] or "").casefold() == name.casefold().replace(" ", "-")]
        if not matches:
            raise AutomationError(f"I don't see {name} running.")
        for process in matches:
            process.terminate()
        _, alive = psutil.wait_procs(matches, timeout=4)
        if alive:
            raise AutomationError(f"I asked {name} to close, but it's still running.")
        return f"Closed {name}."

    def _open(self, target: str) -> None:
        opener = shutil.which("xdg-open")
        if not opener:
            raise AutomationError("This computer has no way for me to open that.")
        _spawn([opener, target])

    def open_path(self, path: Path) -> None:
        self._open(str(path))

    def reveal(self, path: Path) -> None:
        self._open(str(path if path.is_dir() else path.parent))

    def open_url(self, url: str) -> None:
        self._open(url)

    def windows(self) -> list[str]:
        raise AutomationError("Window control only works on Windows.")

    def control_window(self, title: str, action: str) -> str:
        raise AutomationError("Window control only works on Windows.")

    def read_clipboard(self) -> str:
        tool = shutil.which("wl-paste") or shutil.which("xclip")
        if not tool:
            raise AutomationError("I can't reach the clipboard on this computer.")
        argv = [tool] if tool.endswith("wl-paste") else [tool, "-selection", "clipboard", "-o"]
        return subprocess.run(argv, capture_output=True, text=True, timeout=5).stdout

    def system_commands(self) -> dict[str, SystemCommand]:
        return {"network_info": SystemCommand("show network addresses", ("hostname", "-I"), False, True)}

    def media(self, action: str, times: int = 1) -> None:
        raise AutomationError("Media keys only work on Windows.")
