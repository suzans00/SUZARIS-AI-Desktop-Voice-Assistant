import os
import time
from pathlib import Path

import pytest

from suzaris.automation.platform_base import App, AutomationError, Platform, SystemCommand
from suzaris.automation.registry import ToolRunner, TurnContext
from suzaris.automation.tools import Desk, build_tools
from suzaris.config import Settings
from suzaris.database.store import Store
from suzaris.file_manager.index import FileIndex
from suzaris.system_monitor.monitor import SystemMonitor


class FakePlatform(Platform):
    """Records what would have happened to the real desktop."""

    def __init__(self):
        self.calls = []
        self.window_appears = True

    def list_apps(self):
        names = ["Google Chrome", "Visual Studio Code", "Visual Studio Code Help", "Notepad", "Calculator", "Word",
                 "WordPad"]
        return [App(n, n) for n in names]

    def launch(self, app):
        self.calls.append(("launch", app.name))
        return self.window_appears

    def close_app(self, name):
        raise AutomationError(f"I don't see an open window for {name}.")

    def open_path(self, path):
        self.calls.append(("open", str(path)))

    def reveal(self, path):
        self.calls.append(("reveal", str(path)))

    def open_url(self, url):
        self.calls.append(("url", url))

    def windows(self):
        return ["Inbox"]

    def control_window(self, title, action):
        self.calls.append((action, title))
        return title

    def read_clipboard(self):
        self.calls.append(("clipboard",))
        return "copied text"

    def system_commands(self):
        import sys

        run = (sys.executable, "-c", "print('ran')")
        return {"network_info": SystemCommand("show network addresses", run, False, True),
                "shut_down": SystemCommand("shut down the computer", run, True, True)}

    def media(self, action, times=1):
        self.calls.append((action, times))


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway home folder, so no test can touch real files."""
    folder = tmp_path / "home"
    for name in ("Desktop", "Documents", "Downloads", "Pictures"):
        (folder / name).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(folder))
    monkeypatch.setenv("USERPROFILE", str(folder))
    monkeypatch.setenv("SUZARIS_DATA_DIR", str(tmp_path / "data"))
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "SUZARIS_PROVIDER", "SUZARIS_MODEL", "OPENAI_BASE_URL"):
        monkeypatch.delenv(key, raising=False)

    def fake_known(name):
        return folder / name if name else folder

    monkeypatch.setattr("suzaris.security.paths.known_folder", fake_known)
    monkeypatch.setattr("suzaris.automation.tools.known_folder", fake_known)
    return folder


class Bench:
    """A tool runner with a scripted user behind the approval prompt."""

    def __init__(self, tmp_path: Path):
        self.platform = FakePlatform()
        self.store = Store(tmp_path / "test.db")
        self.index = FileIndex(tmp_path / "files.db")
        self.settings = Settings()
        self.answer = True
        self.asked = []
        self.log = []

        async def ask(approval):
            self.asked.append(approval)
            return self.answer

        self.runner = ToolRunner(ask, lambda *entry: self.log.append(entry))
        self.desk = Desk(self.platform, self.store, self.index, SystemMonitor(), lambda: self.settings)
        build_tools(self.runner, self.desk)

    async def run(self, name, turn=None, /, **args):
        return await self.runner.run(name, args, turn or TurnContext())


@pytest.fixture
def bench(home, tmp_path):
    made = Bench(tmp_path)
    yield made
    made.store.close()


def age(path, days):
    stamp = time.time() - days * 86400
    os.utime(path, (stamp, stamp))
