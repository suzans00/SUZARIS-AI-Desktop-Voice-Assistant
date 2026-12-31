"""`python backend/main.py --check` tries each part on this computer and says what works."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path


def run_checks() -> int:
    failures = 0

    def check(name: str, work) -> None:
        nonlocal failures
        try:
            print(f"  ok    {name}: {work()}")
        except Exception as error:
            failures += 1
            print(f"  FAIL  {name}: {type(error).__name__}: {error}")

    from .ai.providers import create_provider, missing_setup
    from .automation.platform_base import current_platform, match_app
    from .config import Settings
    from .database.store import Store
    from .file_manager.index import FileIndex, default_roots
    from .security.paths import user_folders
    from .system_monitor.monitor import SystemMonitor

    print("Checking SUZARIS on this computer\n")
    platform = current_platform()

    def apps() -> str:
        found = platform.list_apps()
        if sys.platform == "win32" and not match_app("notepad", found):
            raise RuntimeError("Notepad wasn't found")
        return f"{len(found)} apps found"

    def database() -> str:
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / "x.db")
            store.add_note("test")
            count = len(store.notes())
            store.close()
        return f"{count} note written and read"

    def files() -> str:
        with tempfile.TemporaryDirectory() as folder:
            seen = FileIndex(Path(folder) / "f.db").scan(user_folders(), max_seconds=5)
        return f"{seen} items in your folders; drives: {', '.join(map(str, default_roots()))}"

    def windows_voice() -> str:
        from .voice.tts import SapiEngine

        if sys.platform != "win32":
            return "skipped, not Windows"
        audio = asyncio.run(SapiEngine().synthesize("Hello from Suzaris.", "", 1.0))
        return f"{len(audio.data) // 1024} KB of speech"

    def recognition() -> str:
        from .voice.stt import Transcriber, VoiceDetector

        VoiceDetector()
        transcriber = Transcriber()
        transcriber.load("base.en")
        return "model loaded"

    def voice() -> str:
        from .voice.models import download_voice
        from .voice.tts import LocalEngine

        download_voice("en_GB-alan-medium")
        audio = asyncio.run(LocalEngine().synthesize("Hello from Suzaris.", "en_GB-alan-medium", 1.0))
        return f"{len(audio.data) // 1024} KB of speech"

    def provider() -> str:
        settings = Settings()
        if create_provider(settings) is None:
            return f"not set up yet. {missing_setup(settings)}"
        return f"{settings.provider}, model {settings.effective_model}"

    check("Database", database)
    check("System monitor", lambda: f"memory {SystemMonitor().snapshot()['ram']}%")
    check("App list", apps)
    if sys.platform == "win32":
        check("Window list", lambda: f"{len(platform.windows())} windows")
    check("File search", files)
    check("AI provider", provider)
    check("Windows voice", windows_voice)
    check("Speech recognition (first run downloads about 150 MB)", recognition)
    check("Neural voice (first run downloads about 65 MB)", voice)
    print(f"\n{'Everything checked out.' if not failures else f'{failures} check(s) failed.'}")
    return 1 if failures else 0
