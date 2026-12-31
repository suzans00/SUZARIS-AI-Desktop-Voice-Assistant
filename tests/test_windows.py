"""Real Windows integration. Runs on Windows only, including in the GitHub workflow."""

import sys
import time

import pytest

from suzaris.automation.platform_base import AutomationError, match_app

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows only")


@pytest.fixture
def windows():
    from suzaris.automation.platform_windows import WindowsPlatform

    return WindowsPlatform()


def test_everyday_apps_are_found(windows):
    apps = windows.list_apps()
    for name in ("notepad", "calculator", "file explorer"):
        assert match_app(name, apps), name


def test_open_and_close_notepad(windows):
    assert windows.launch(match_app("notepad", windows.list_apps()))
    time.sleep(1)
    assert any("notepad" in title.lower() for title in windows.windows())
    windows.control_window("notepad", "minimize")
    assert "Closed" in windows.close_app("notepad")


def test_closing_an_app_that_is_not_open(windows):
    with pytest.raises(AutomationError):
        windows.close_app("no such app 123")


def test_approved_commands_point_to_real_programs(windows):
    from pathlib import Path

    assert all(Path(command.argv[0]).is_file() for command in windows.system_commands().values())


async def test_windows_voice(windows):
    from suzaris.voice.tts import SapiEngine

    audio = await SapiEngine().synthesize("Hello from Suzaris.", "", 1.0)
    assert audio.data[:4] == b"RIFF" and len(audio.data) > 10_000
