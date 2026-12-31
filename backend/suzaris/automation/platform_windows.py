"""Windows integration through the Shell, Win32 windows and media keys."""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import time
from pathlib import Path

import psutil

from .platform_base import App, AutomationError, Platform, SystemCommand, match_app

SYSTEM32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
POWERSHELL = str(SYSTEM32 / "WindowsPowerShell" / "v1.0" / "powershell.exe")
NO_WINDOW = 0x08000000

# Always present, even if the Start menu query fails.
BUILT_IN = {
    "Notepad": "notepad.exe",
    "Calculator": "calc.exe",
    "Paint": "mspaint.exe",
    "File Explorer": "explorer.exe",
    "Task Manager": "taskmgr.exe",
    "Command Prompt": "cmd.exe",
    "Settings": "ms-settings:",
    "Snipping Tool": "ms-screenclip:",
}
MEDIA_KEYS = {
    "mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "next": 0xB0, "previous": 0xB1, "play_pause": 0xB3,
}


class WindowsPlatform(Platform):
    def list_apps(self) -> list[App]:
        """Every Start menu entry, Store apps included, from one fixed query."""
        apps: dict[str, App] = {}
        try:
            done = subprocess.run(
                [POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                capture_output=True, timeout=25, creationflags=NO_WINDOW, check=True)
            entries = json.loads(done.stdout.decode("utf-8", "replace") or "[]")
            for entry in entries if isinstance(entries, list) else [entries]:
                name, app_id = entry.get("Name"), entry.get("AppID")
                if name and app_id and not app_id.lower().startswith(("http:", "https:")):
                    apps.setdefault(name, App(name, "shell:AppsFolder\\" + app_id))
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            pass
        for name, target in BUILT_IN.items():
            apps.setdefault(name, App(name, target))
        return sorted(apps.values(), key=lambda a: a.name.casefold())

    def launch(self, app: App) -> bool:
        before = set(self._window_map())
        foreground = ctypes.windll.user32.GetForegroundWindow()
        try:
            os.startfile(app.target)  # type: ignore[attr-defined]
        except OSError as error:
            raise AutomationError(f"Windows couldn't start {app.name}: {error.strerror or error}") from error
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            time.sleep(0.2)
            now_front = ctypes.windll.user32.GetForegroundWindow()
            # An app that was already running usually just comes to the front.
            if set(self._window_map()) - before or (now_front and now_front != foreground):
                return True
        return False

    @staticmethod
    def _window_map() -> dict[int, tuple[str, int]]:
        import win32gui
        import win32process

        found: dict[int, tuple[str, int]] = {}

        def visit(handle: int, _: object) -> bool:
            if win32gui.IsWindowVisible(handle) and win32gui.GetWindowText(handle):
                found[handle] = (win32gui.GetWindowText(handle), win32process.GetWindowThreadProcessId(handle)[1])
            return True

        win32gui.EnumWindows(visit, None)
        return found

    def _find_windows(self, name: str) -> list[int]:
        own = {os.getpid(), os.getppid()}
        app = match_app(name, self.list_apps() if len(name) > 1 else [])
        wanted = {name.casefold()} | ({app.name.casefold()} if app else set())
        matches = []
        for handle, (title, pid) in self._window_map().items():
            if pid in own or title in {"Program Manager", "SUZARIS"}:
                continue
            try:
                process = Path(psutil.Process(pid).name()).stem.casefold()
            except psutil.Error:
                process = ""
            lowered = title.casefold()
            if any(w in lowered or w == process or (process and process in w.split()) for w in wanted):
                matches.append(handle)
        return matches

    def close_app(self, name: str) -> str:
        import win32con
        import win32gui

        handles = self._find_windows(name)
        if not handles:
            raise AutomationError(f"I don't see an open window for {name}.")
        for handle in handles:
            win32gui.PostMessage(handle, win32con.WM_CLOSE, 0, 0)
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            time.sleep(0.2)
            if not any(win32gui.IsWindow(h) and win32gui.IsWindowVisible(h) for h in handles):
                return f"Closed {name}."
        raise AutomationError(f"I asked {name} to close, but it's still open. It may be asking you to save.")

    def open_path(self, path: Path) -> None:
        try:
            os.startfile(str(path))  # type: ignore[attr-defined]
        except OSError as error:
            raise AutomationError(f"Windows couldn't open {path.name}: {error.strerror or error}") from error

    def reveal(self, path: Path) -> None:
        subprocess.Popen(f'explorer.exe /select,"{path}"', creationflags=NO_WINDOW)

    def open_url(self, url: str) -> None:
        os.startfile(url)  # type: ignore[attr-defined]

    def windows(self) -> list[str]:
        return sorted({title for title, _ in self._window_map().values() if title != "Program Manager"})

    def control_window(self, title: str, action: str) -> str:
        import win32con
        import win32gui

        if title.casefold() in {"", "current", "active", "this", "this window"}:
            handles = [win32gui.GetForegroundWindow()]
        else:
            handles = self._find_windows(title)
        if not handles or not handles[0]:
            raise AutomationError(f"I don't see an open window for {title}.")
        handle = handles[0]
        if action == "focus":
            if win32gui.IsIconic(handle):
                win32gui.ShowWindow(handle, win32con.SW_RESTORE)
            # Windows only lets the active process change focus; a tapped Alt key lifts that.
            ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)
            try:
                win32gui.SetForegroundWindow(handle)
            except Exception as error:
                raise AutomationError("Windows wouldn't let me bring that window forward.") from error
        else:
            win32gui.ShowWindow(handle, {"minimize": win32con.SW_MINIMIZE, "maximize": win32con.SW_MAXIMIZE,
                                         "restore": win32con.SW_RESTORE}[action])
        return win32gui.GetWindowText(handle)

    def read_clipboard(self) -> str:
        import win32clipboard
        import win32con

        win32clipboard.OpenClipboard()
        try:
            if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                raise AutomationError("There's no text on the clipboard.")
            return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
        finally:
            win32clipboard.CloseClipboard()

    def system_commands(self) -> dict[str, SystemCommand]:
        exe = lambda name: str(SYSTEM32 / name)  # noqa: E731
        settings = lambda page: (str(SYSTEM32.parent / "explorer.exe"), f"ms-settings:{page}")  # noqa: E731
        return {
            "lock_screen": SystemCommand("lock the computer", (exe("rundll32.exe"), "user32.dll,LockWorkStation")),
            "sleep": SystemCommand("put the computer to sleep, or hibernate if that is turned on",
                                   (exe("rundll32.exe"), "powrprof.dll,SetSuspendState", "0,1,0"), True),
            "shut_down": SystemCommand("shut down the computer in 30 seconds",
                                       (exe("shutdown.exe"), "/s", "/t", "30"), True),
            "restart": SystemCommand("restart the computer in 30 seconds",
                                     (exe("shutdown.exe"), "/r", "/t", "30"), True),
            "cancel_shutdown": SystemCommand("cancel a pending shutdown", (exe("shutdown.exe"), "/a")),
            "sign_out": SystemCommand("sign you out and close your apps", (exe("shutdown.exe"), "/l"), True),
            "empty_recycle_bin": SystemCommand(
                "permanently empty the Recycle Bin",
                (POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                 "Clear-RecycleBin -Force -ErrorAction Stop"), True),
            "network_info": SystemCommand("show network addresses", (exe("ipconfig.exe"),), False, True),
            "test_connection": SystemCommand("test the internet connection",
                                             (exe("ping.exe"), "-n", "3", "1.1.1.1"), False, True),
            "flush_dns": SystemCommand("clear the DNS cache", (exe("ipconfig.exe"), "/flushdns"), True, True),
            "open_display_settings": SystemCommand("open display settings", settings("display")),
            "open_sound_settings": SystemCommand("open sound settings", settings("sound")),
            "open_wifi_settings": SystemCommand("open Wi-Fi settings", settings("network-wifi")),
            "open_bluetooth_settings": SystemCommand("open Bluetooth settings", settings("bluetooth")),
            "open_windows_update": SystemCommand("open Windows Update", settings("windowsupdate")),
        }

    def media(self, action: str, times: int = 1) -> None:
        key = MEDIA_KEYS[action]
        for _ in range(times):
            ctypes.windll.user32.keybd_event(key, 0, 1, 0)
            ctypes.windll.user32.keybd_event(key, 0, 3, 0)
