"""Every tool the assistant can use, grouped by area.

To add one: write an ``Args`` class, a handler that returns a ``ToolResult``,
and an ``add(...)`` call with the right ``Risk``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Literal
from urllib.parse import quote_plus, urlsplit

from pydantic import Field

from ..config import Settings
from ..database.store import Store
from ..file_manager.extract import extract_text
from ..file_manager.index import KINDS, FileHit, FileIndex
from ..security.paths import PathDenied, check_change, check_read, known_folder, resolve, runs_code, safe_name
from ..system_monitor.monitor import SystemMonitor
from . import web
from .calculator import calculate
from .platform_base import App, AutomationError, Platform, match_app
from .registry import Approval, Args, Risk, Tool, ToolResult, ToolRunner

ORGANISE_FOLDERS = {
    "Images": KINDS["image"], "Videos": KINDS["video"], "Music": KINDS["audio"], "Archives": KINDS["archive"],
    "Spreadsheets": KINDS["spreadsheet"], "Presentations": KINDS["presentation"], "Documents": KINDS["document"],
    "Code": KINDS["code"], "Installers": {"exe", "msi", "msix", "appx"},
}


def when(timestamp: float) -> str:
    moment, today = datetime.fromtimestamp(timestamp), datetime.now().date()
    clock = moment.strftime("%I:%M %p").lstrip("0")
    gap = (moment.date() - today).days
    if gap == 0:
        return f"today at {clock}"
    if gap in (1, -1):
        return f"{'tomorrow' if gap == 1 else 'yesterday'} at {clock}"
    return f"{moment.strftime('%A, %B')} {moment.day} at {clock}"


def size_text(size: float) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "bytes" or size >= 100 else f"{size:.1f} {unit}"
        size /= 1024
    return ""


def hits_result(hits: list[FileHit], what: str) -> ToolResult:
    if not hits:
        return ToolResult(f"I didn't find {what}.", {"results": []})
    first = hits[0]
    noun = "folder" if first.is_dir else "file"
    where = Path(first.folder).name or first.folder
    if len(hits) == 1:
        message = f"I found the {noun} {first.name}, in {where}. Would you like me to open it?"
    else:
        message = f"I found {len(hits)} matches. The best one is {first.name}, in {where}. Shall I open it?"
    rows = [{"path": h.path, "type": "folder" if h.is_dir else "file", "modified": when(h.modified),
             **({"match": h.snippet} if h.snippet else {})} for h in hits[:12]]
    return ToolResult(message, {"results": rows}, untrusted=any(h.snippet for h in hits),
                      ui={"type": "files", "query": what, "items": [h.as_dict() for h in hits]})


class Desk:
    """What the tools share: storage, the OS adapter, the app list and the last file."""

    def __init__(self, platform: Platform, store: Store, index: FileIndex, monitor: SystemMonitor,
                 settings: Callable[[], Settings]):
        self.platform, self.store, self.index, self.monitor, self.settings = platform, store, index, monitor, settings
        self.last_file: Path | None = None
        self._apps: list[App] = []
        self._apps_read = 0.0

    def apps(self) -> list[App]:
        if not self._apps or time.monotonic() - self._apps_read > 300:
            self._apps, self._apps_read = self.platform.list_apps(), time.monotonic()
        return self._apps

    def existing(self, raw: str) -> Path:
        path = self.last_file if raw in {"last", "it"} and self.last_file else resolve(raw)
        if not path.exists():
            raise PathDenied(f"I can't find {path.name}.")
        return path


# Arguments ------------------------------------------------------------------
class NoArgs(Args):
    pass


class AppArgs(Args):
    name: str = Field(description="The app's name as the user said it, such as 'Chrome'", min_length=1, max_length=80)


class WindowArgs(Args):
    window: str = Field(description="App name or part of the window title, or 'current'", max_length=120)
    action: Literal["minimize", "maximize", "restore", "focus"]


class UrlArgs(Args):
    url: str = Field(description="A website address, such as 'github.com'", min_length=3, max_length=1500)


class QueryArgs(Args):
    query: str = Field(min_length=1, max_length=300)


class SearchArgs(Args):
    query: str = Field("", description="Only the words in the name. Leave empty to list by type or date.",
                       max_length=200)
    kind: Literal["", "file", "folder", "project", "pdf", "document", "spreadsheet", "presentation", "image", "video",
                  "audio", "code", "archive"] = ""
    extension: str = Field("", description="An exact extension, such as 'py'", max_length=12)
    location: str = Field("", description="Limit to a folder, such as 'downloads' or a full path", max_length=500)
    modified_within_days: float | None = Field(None, gt=0, le=36500)
    newest_first: bool = Field(False, description="True for 'latest' or 'most recent'")


class PathArgs(Args):
    path: str = Field(description="A full path from a search result, a form like 'desktop/Notes', or 'last' for the "
                                  "file most recently opened, created or read", min_length=1, max_length=1000)


class CreateFolderArgs(Args):
    name: str = Field(min_length=1, max_length=200)
    location: str = Field("desktop", max_length=1000)


class CreateFileArgs(CreateFolderArgs):
    content: str = Field("", max_length=100_000)


class RenameArgs(PathArgs):
    new_name: str = Field(min_length=1, max_length=200)


class MoveArgs(PathArgs):
    destination: str = Field(description="The folder to move it into", min_length=1, max_length=1000)


class CommandArgs(Args):
    command: str = Field(description="One name from the approved list", max_length=60)


class MediaArgs(Args):
    action: Literal["play_pause", "next", "previous", "mute", "volume_up", "volume_down"]
    steps: int = Field(5, ge=1, le=50, description="For volume only. Each step is about 2 percent.")


class WeatherArgs(Args):
    place: str = Field("", description="City name. Leave empty for the user's saved location.", max_length=100)


class CalculateArgs(Args):
    expression: str = Field(description="Such as '18% of 2450' or 'sqrt(2) * 5'", min_length=1, max_length=300)


class NoteArgs(Args):
    text: str = Field(min_length=1, max_length=10_000)


class NoteSearchArgs(Args):
    query: str = Field("", max_length=200)


class IdArgs(Args):
    id: int


class ReminderArgs(Args):
    text: str = Field(description="What to remind the user about", min_length=1, max_length=500)
    minutes_from_now: float | None = Field(None, gt=0, le=527_040)
    at: str = Field("", description="Local date and time as YYYY-MM-DDTHH:MM, when a clock time was given")


class FactArgs(Args):
    fact: str = Field(description="A short lasting fact or preference the user asked you to remember",
                      min_length=2, max_length=300)


def build_tools(runner: ToolRunner, desk: Desk) -> None:
    platform, store, index, monitor = desk.platform, desk.store, desk.index, desk.monitor

    def add(name: str, risk: Risk, args: type[Args], label, description: str, approval=None, timeout: float = 45):
        def wrap(handler):
            text = label if callable(label) else (lambda _: label)
            runner.add(Tool(name, description, args, handler, risk, text, approval, timeout))
            return handler
        return wrap

    # Apps and windows -------------------------------------------------------
    @add("open_application", Risk.ACT, AppArgs, lambda a: f"Open {a.name}",
         "Open an installed app. Use open_website for websites and open_path for files.")
    def open_application(a: AppArgs) -> ToolResult:
        app = match_app(a.name, desk.apps())
        if app is None:
            raise AutomationError(f"I couldn't find an app called {a.name} on this computer.")
        if platform.launch(app):
            return ToolResult(f"{app.name} is open.")
        return ToolResult(f"I asked Windows to start {app.name}, but I haven't seen its window yet.")

    @add("close_application", Risk.ACT, AppArgs, lambda a: f"Close {a.name}",
         "Ask an app to close, as its X button would. Unsaved work still gets the app's own save prompt.")
    def close_application(a: AppArgs) -> ToolResult:
        return ToolResult(platform.close_app(a.name))

    @add("list_applications", Risk.READ, NoteSearchArgs, "List apps",
         "List installed apps, optionally filtered by a word.")
    def list_applications(a: NoteSearchArgs) -> ToolResult:
        names = [x.name for x in desk.apps() if a.query.casefold() in x.name.casefold()]
        return ToolResult(f"I found {len(names)} apps.", names[:150])

    @add("list_windows", Risk.READ, NoArgs, "List open windows", "List the titles of open windows.")
    def list_windows(a: NoArgs) -> ToolResult:
        titles = platform.windows()
        return ToolResult(f"There are {len(titles)} open windows.", titles, untrusted=True)

    @add("control_window", Risk.ACT, WindowArgs, lambda a: f"{a.action.capitalize()} {a.window}",
         "Minimize, maximize, restore or focus a window.")
    def control_window(a: WindowArgs) -> ToolResult:
        title = platform.control_window(a.window, a.action)
        done = {"minimize": "Minimized", "maximize": "Maximized", "restore": "Restored", "focus": "Switched to"}
        return ToolResult(f"{done[a.action]} {title or a.window}.")

    # Web ----------------------------------------------------------------------
    @add("open_website", Risk.ACT, UrlArgs, lambda a: f"Open {a.url[:100]}",
         "Open a website in the default browser.")
    def open_website(a: UrlArgs) -> ToolResult:
        url = a.url if "://" in a.url else f"https://{a.url}"
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or \
                any(ch.isspace() or ord(ch) < 32 for ch in url):
            raise AutomationError("I can only open ordinary web addresses.")
        if "." not in parts.hostname and parts.hostname != "localhost":
            raise AutomationError(f"{a.url} isn't a full web address.")
        platform.open_url(url)
        return ToolResult(f"I sent {parts.hostname} to your browser.")

    @add("search_web", Risk.ACT, QueryArgs, lambda a: f"Search the web for {a.query}",
         "Show web search results in the user's browser. You can't see them. To answer a question yourself, use "
         "your own knowledge or look_up.")
    def search_web(a: QueryArgs) -> ToolResult:
        platform.open_url("https://www.google.com/search?q=" + quote_plus(a.query))
        return ToolResult(f"I sent a search for {a.query} to your browser.")

    @add("look_up", Risk.READ, QueryArgs, lambda a: f"Look up {a.query}",
         "Read short encyclopedia summaries (Wikipedia) about a person, place or topic so you can answer aloud.")
    async def look_up(a: QueryArgs) -> ToolResult:
        data = await web.encyclopedia(a.query)
        top = data["articles"][0]
        return ToolResult(". ".join(top["summary"].split(". ")[:2]).strip(), data, untrusted=True)

    @add("get_weather", Risk.READ, WeatherArgs, "Check the weather", "Current weather and a four-day forecast.")
    async def get_weather(a: WeatherArgs) -> ToolResult:
        place = a.place or desk.settings().weather_location
        if not place:
            raise AutomationError("Tell me which city, or save one in Settings.")
        r = await web.weather(place, desk.settings().units)
        today = r["days"][0]
        return ToolResult(f"It's {r['temperature']}{r['unit']} and {r['sky']} in {r['place'].split(',')[0]}, with a "
                          f"high of {today['high']} and a low of {today['low']} today.", r)

    # Files --------------------------------------------------------------------
    @add("search_files", Risk.READ, SearchArgs, lambda a: f"Search files for {a.query or a.kind or 'recent items'}",
         "Find files, folders or software projects anywhere on the computer by name, type, place or date. Use "
         "kind='project' for software projects, such as 'my Python project' (query 'python').")
    def search_files(a: SearchArgs) -> ToolResult:
        location = desk.existing(a.location) if a.location else None
        hits = index.search(a.query, kind="" if a.kind == "file" else a.kind, ext=a.extension, location=location,
                            days=a.modified_within_days, newest_first=a.newest_first)
        what = " ".join(filter(None, [a.query, a.kind if a.kind not in {"", "file"} else a.extension]))
        result = hits_result(hits, what or "recent files")
        if not hits and index.status()["scanning"]:
            result.message += " I'm still indexing this computer, so try again in a few minutes."
        return result

    @add("search_file_contents", Risk.READ, QueryArgs, lambda a: f"Search inside documents for {a.query}",
         "Find documents by the words inside them (PDF, Word, Excel, PowerPoint, text and code in the user's folders).")
    def search_file_contents(a: QueryArgs) -> ToolResult:
        if not desk.settings().index_contents:
            raise AutomationError("Searching inside documents is turned off in Settings.")
        return hits_result(index.search_contents(a.query), f"documents about {a.query}")

    def program_check(a: PathArgs) -> Approval | None:
        path = desk.existing(a.path)
        if path.is_file() and runs_code(path):
            return Approval(f"Run {path.name}?", f"This file can run code on your computer.\n{path}", True)
        return None

    @add("open_path", Risk.ACT, PathArgs, lambda a: f"Open {Path(a.path).name}",
         "Open a file with its default app, or a folder in File Explorer.", program_check)
    def open_path(a: PathArgs) -> ToolResult:
        path = desk.existing(a.path)
        platform.open_path(path)
        if path.is_file():
            desk.last_file = path
        return ToolResult(f"I opened {path.name}.", {"path": str(path)})

    @add("show_in_folder", Risk.ACT, PathArgs, lambda a: f"Show {Path(a.path).name} in its folder",
         "Open File Explorer with this item selected.")
    def show_in_folder(a: PathArgs) -> ToolResult:
        path = desk.existing(a.path)
        platform.reveal(path)
        return ToolResult(f"{path.name} is in {path.parent}.")

    @add("list_folder", Risk.READ, PathArgs, lambda a: f"List {Path(a.path).name}", "List what's inside a folder.")
    def list_folder(a: PathArgs) -> ToolResult:
        path = desk.existing(a.path)
        if not path.is_dir():
            raise AutomationError(f"{path.name} isn't a folder.")
        entries = sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.casefold()))
        folders = sum(p.is_dir() for p in entries)
        return ToolResult(f"{path.name} has {folders} folders and {len(entries) - folders} files.",
                          [p.name + ("/" if p.is_dir() else "") for p in entries[:200]])

    @add("read_file", Risk.READ, PathArgs, lambda a: f"Read {Path(a.path).name}",
         "Read the text of a document so you can explain or summarise it. Use path='last' for 'the file I just "
         "opened'. The text goes to the AI provider.")
    def read_file(a: PathArgs) -> ToolResult:
        if a.path == "last" and desk.last_file is None:
            raise AutomationError("I haven't opened a file for you yet. Tell me its name and I'll read it.")
        path = check_read(desk.existing(a.path))
        text = extract_text(path)
        desk.last_file = path
        return ToolResult(f"I read {path.name}.", {"name": path.name, "text": text}, untrusted=True)

    @add("create_folder", Risk.ACT, CreateFolderArgs, lambda a: f"Create the folder {a.name}", "Create a folder.")
    def create_folder(a: CreateFolderArgs) -> ToolResult:
        path = check_change(desk.existing(a.location) / safe_name(a.name), existing_item=False)
        if path.exists():
            raise AutomationError(f"There's already something called {path.name} there.")
        path.mkdir()
        return ToolResult(f"I created the folder {path.name} in {path.parent.name}.", {"path": str(path)})

    @add("create_file", Risk.ACT, CreateFileArgs, lambda a: f"Create the file {a.name}",
         "Create a new text file. It never replaces an existing file.")
    def create_file(a: CreateFileArgs) -> ToolResult:
        path = check_change(desk.existing(a.location) / safe_name(a.name), existing_item=False)
        if runs_code(path) and path.suffix.lower() not in {".py", ".js"}:
            raise PathDenied("I don't create files that can run commands on their own.")
        if path.exists():
            raise AutomationError(f"There's already something called {path.name} there.")
        with path.open("x", encoding="utf-8") as handle:
            handle.write(a.content)
        desk.last_file = path
        return ToolResult(f"I created {path.name} in {path.parent.name}.", {"path": str(path)})

    def move(moves: list[tuple[Path, Path]]) -> None:
        done: list[tuple[str, str]] = []
        try:
            for source, target in moves:
                if target.exists() and not (target.name.lower() == source.name.lower() and
                                            target.parent == source.parent):
                    raise AutomationError(f"{target.name} already exists in {target.parent.name}.")
                shutil.move(str(source), str(target))
                done.append((str(source), str(target)))
        finally:
            if done:
                store.journal_moves(done)

    @add("rename", Risk.ACT, RenameArgs, lambda a: f"Rename {Path(a.path).name} to {a.new_name}",
         "Rename a file or folder. It never replaces another item. A missing extension is kept.")
    def rename(a: RenameArgs) -> ToolResult:
        path = check_change(desk.existing(a.path))
        name = safe_name(a.new_name)
        if path.is_file() and path.suffix and not Path(name).suffix:
            name += path.suffix
        if path.is_file() and not runs_code(path) and runs_code(Path(name)):
            raise PathDenied("I won't rename a file so that it becomes a program.")
        move([(path, path.with_name(name))])
        return ToolResult(f"I renamed {path.name} to {name}.", {"path": str(path.with_name(name))})

    @add("move_item", Risk.ACT, MoveArgs, lambda a: f"Move {Path(a.path).name} to {a.destination}",
         "Move a file or folder into another folder. It never replaces another item.")
    def move_item(a: MoveArgs) -> ToolResult:
        path, folder = check_change(desk.existing(a.path)), desk.existing(a.destination)
        if not folder.is_dir():
            raise AutomationError(f"{folder.name} isn't a folder.")
        if path == folder or path in folder.parents:
            raise AutomationError("I can't move a folder into itself.")
        target = check_change(folder / path.name, existing_item=False)
        move([(path, target)])
        return ToolResult(f"I moved {path.name} to {folder.name}.", {"path": str(target)})

    def organise_plan(raw: str) -> tuple[Path, list[tuple[Path, Path]]]:
        folder = desk.existing(raw)
        if not folder.is_dir():
            raise AutomationError(f"{folder.name} isn't a folder.")
        check_change(folder / "x", existing_item=False)
        moves = []
        for item in sorted(folder.iterdir()):
            if not item.is_file() or item.name.startswith(".") or item.suffix.lower() in {".lnk", ".url", ".ini"}:
                continue
            ext = item.suffix[1:].lower()
            group = next((name for name, exts in ORGANISE_FOLDERS.items() if ext in exts), None)
            if group and not (folder / group / item.name).exists():
                moves.append((item, folder / group / item.name))
        if not moves:
            raise AutomationError(f"There's nothing to sort in {folder.name}.")
        return folder, moves

    def organise_approval(a: PathArgs) -> Approval:
        folder, moves = organise_plan(a.path)
        counts: dict[str, int] = {}
        for _, target in moves:
            counts[target.parent.name] = counts.get(target.parent.name, 0) + 1
        lines = "\n".join(f"{n} to {name}" for name, n in counts.items())
        return Approval(f"Sort {len(moves)} files in {folder.name} into folders by type?",
                        f"{lines}\nYou can undo this.")

    @add("organize_folder", Risk.CONFIRM, PathArgs, lambda a: f"Sort {Path(a.path).name} by file type",
         "Tidy a folder by sorting its loose files into subfolders by type. The user approves first.",
         organise_approval, 300)
    def organize_folder(a: PathArgs) -> ToolResult:
        folder, moves = organise_plan(a.path)
        for _, target in moves:
            target.parent.mkdir(exist_ok=True)
        move(moves)
        return ToolResult(f"I sorted {len(moves)} files in {folder.name}. Say undo that to put them back.")

    @add("undo_file_change", Risk.ACT, NoArgs, "Undo the last file change",
         "Undo the most recent rename, move or folder tidy.")
    def undo_file_change(a: NoArgs) -> ToolResult:
        entry = store.last_moves()
        if not entry:
            raise AutomationError("There's no rename or move for me to undo.")
        entry_id, moves = entry
        restored = 0
        for source, target in reversed(moves):
            if os.path.exists(target) and (not os.path.exists(source) or source.lower() == target.lower()):
                shutil.move(target, source)
                restored += 1
                parent = Path(target).parent
                if parent.name in ORGANISE_FOLDERS and parent != Path(source).parent and not any(parent.iterdir()):
                    parent.rmdir()
        store.drop_moves(entry_id)
        if restored < len(moves):
            return ToolResult(f"I put back {restored} of {len(moves)} items. The rest have changed since.",
                              ok=restored > 0)
        return ToolResult(f"Undone. I put back {restored} {'item' if restored == 1 else 'items'}.")

    def delete_approval(a: PathArgs) -> Approval:
        path = check_change(desk.existing(a.path))
        kind = "folder and everything in it" if path.is_dir() else "file"
        return Approval(f"Move {path.name} to the Recycle Bin?", f"This {kind} is at:\n{path}", True)

    @add("delete_item", Risk.CONFIRM, PathArgs, lambda a: f"Move {Path(a.path).name} to the Recycle Bin",
         "Move a file or folder to the Recycle Bin. The user approves first. Nothing is erased for good.",
         delete_approval, 120)
    def delete_item(a: PathArgs) -> ToolResult:
        from send2trash import send2trash

        path = check_change(desk.existing(a.path))
        send2trash(str(path))
        if path.exists():
            raise AutomationError(f"{path.name} is still there, so the delete didn't work.")
        if desk.last_file == path:
            desk.last_file = None
        return ToolResult(f"I moved {path.name} to the Recycle Bin.")

    # System -------------------------------------------------------------------
    @add("get_time", Risk.READ, NoArgs, "Check the time", "The current local date and time.")
    def get_time(a: NoArgs) -> ToolResult:
        now = datetime.now().astimezone()
        clock = now.strftime("%I:%M %p").lstrip("0")
        return ToolResult(f"It's {clock} on {now.strftime('%A, %B')} {now.day}.", now.isoformat(timespec="seconds"))

    @add("system_status", Risk.READ, NoArgs, "Check the system",
         "CPU, memory, disk and battery readings, computer details and the apps using most memory.")
    def system_status(a: NoArgs) -> ToolResult:
        monitor.snapshot()
        time.sleep(0.4)
        s = monitor.snapshot()
        message = f"The processor is at {s['cpu']:.0f} percent and memory is at {s['ram']:.0f} percent, with " \
                  f"{size_text(s['disk_free'])} of disk space free."
        return ToolResult(message, {**s, **monitor.details(), "top_memory": monitor.top_processes()})

    @add("battery_status", Risk.READ, NoArgs, "Check the battery", "Battery percentage and charging state.")
    def battery_status(a: NoArgs) -> ToolResult:
        battery = monitor.battery()
        if not battery:
            return ToolResult("This computer doesn't report a battery.")
        state = "and charging" if battery["charging"] else "and running on battery"
        return ToolResult(f"The battery is at {battery['percent']} percent {state}.", battery)

    commands = platform.system_commands()

    def command_approval(a: CommandArgs) -> Approval | None:
        command = commands.get(a.command)
        if command is None:
            raise AutomationError("That isn't on my list of approved commands, so I didn't run it.")
        if command.needs_approval:
            return Approval(f"Shall I {command.description}?", " ".join(Path(p).name for p in command.argv[:1]), True)
        return None

    listing = "; ".join(f"{name} ({c.description})" for name, c in commands.items())

    @add("run_system_command", Risk.ACT, CommandArgs, lambda a: f"Run {a.command.replace('_', ' ')}",
         f"Run one approved system command by name. No other command can be run. Approved: {listing}.",
         command_approval)
    def run_system_command(a: CommandArgs) -> ToolResult:
        command = commands[a.command]
        flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
        done = subprocess.run(list(command.argv), capture_output=True, timeout=40, stdin=subprocess.DEVNULL, **flags)
        output = (done.stdout or b"").decode("utf-8", "replace").strip()[:3000]
        opened_settings = any(part.startswith("ms-settings:") for part in command.argv)
        if done.returncode != 0 and not opened_settings:  # explorer.exe returns 1 even when it works.
            detail = (done.stderr or b"").decode("utf-8", "replace").strip()[:200]
            raise AutomationError(f"Windows couldn't {command.description}. {detail}".strip())
        return ToolResult(f"Done: {command.description}.", output if command.shows_output else None)

    @add("media_control", Risk.ACT, MediaArgs, lambda a: a.action.replace("_", " ").capitalize(),
         "Press a media key: play or pause, skip, mute, or change the volume.")
    def media_control(a: MediaArgs) -> ToolResult:
        platform.media(a.action, a.steps if a.action.startswith("volume") else 1)
        return ToolResult(f"Sent {a.action.replace('_', ' ')}.")

    @add("read_clipboard", Risk.CONFIRM, NoArgs, "Read your clipboard",
         "Read the text on the clipboard. The user approves each time.",
         lambda a: Approval("Let me read your clipboard?", "Its text will be sent to your AI provider."))
    def read_clipboard(a: NoArgs) -> ToolResult:
        text = platform.read_clipboard()
        if not text.strip():
            raise AutomationError("There's no text on the clipboard.")
        return ToolResult("I read your clipboard.", text[:20_000], untrusted=True)

    @add("take_screenshot", Risk.CONFIRM, NoArgs, "Take a screenshot",
         "Save a picture of the screen in Pictures/SUZARIS. The user approves each time. You can't see the picture.",
         lambda a: Approval("Take a screenshot?", "It will be saved in Pictures, in the SUZARIS folder."))
    def take_screenshot(a: NoArgs) -> ToolResult:
        import mss
        import mss.tools

        time.sleep(0.5)  # Let the approval dialog fade out first.
        folder = known_folder("Pictures") / "SUZARIS"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"Screenshot {datetime.now():%Y-%m-%d %H-%M-%S}.png"
        try:
            with mss.mss() as screen:
                shot = screen.grab(screen.monitors[0])
                mss.tools.to_png(shot.rgb, shot.size, output=str(path))
        except mss.exception.ScreenShotError as error:
            raise AutomationError("I couldn't capture the screen.") from error
        desk.last_file = path
        return ToolResult("I saved the screenshot in your Pictures folder.", {"path": str(path)}, ui={
            "type": "files", "query": "Screenshot",
            "items": [FileHit(str(path), path.name, str(folder), False, path.stat().st_size, time.time()).as_dict()]})

    # Everyday helpers -----------------------------------------------------------
    @add("calculate", Risk.READ, CalculateArgs, "Calculate", "Exact arithmetic. Use it for any sum beyond the trivial.")
    def calc(a: CalculateArgs) -> ToolResult:
        answer = calculate(a.expression)
        return ToolResult(f"That's {answer}.", answer)

    @add("create_note", Risk.ACT, NoteArgs, "Save a note", "Save a note in SUZARIS.")
    def create_note(a: NoteArgs) -> ToolResult:
        return ToolResult("I saved that note.", {"id": store.add_note(a.text)}, ui={"type": "refresh", "what": "notes"})

    @add("find_notes", Risk.READ, NoteSearchArgs, "Look through notes", "List saved notes, optionally filtered.")
    def find_notes(a: NoteSearchArgs) -> ToolResult:
        notes = store.notes(a.query, 30)
        first = f" The latest says: {notes[0]['body'][:200]}" if notes else ""
        return ToolResult(f"You have {len(notes)} matching {'note' if len(notes) == 1 else 'notes'}.{first}",
                          [{"id": n["id"], "text": n["body"], "updated": when(n["updated"])} for n in notes])

    def note_approval(a: IdArgs) -> Approval:
        note = next((n for n in store.notes() if n["id"] == a.id), None)
        if note is None:
            raise AutomationError("I can't find that note.")
        return Approval("Delete this note?", note["body"][:300], True)

    @add("delete_note", Risk.CONFIRM, IdArgs, "Delete a note", "Delete a note by id. The user approves first.",
         note_approval)
    def delete_note(a: IdArgs) -> ToolResult:
        store.delete_note(a.id)
        return ToolResult("I deleted that note.", ui={"type": "refresh", "what": "notes"})

    @add("create_reminder", Risk.ACT, ReminderArgs, lambda a: f"Remind you: {a.text}",
         "Set a reminder. Give minutes_from_now for 'in 10 minutes', or 'at' for a clock time.")
    def create_reminder(a: ReminderArgs) -> ToolResult:
        if a.minutes_from_now:
            due = datetime.now() + timedelta(minutes=a.minutes_from_now)
        elif a.at:
            try:
                due = datetime.fromisoformat(a.at)
            except ValueError as error:
                raise AutomationError("I couldn't understand that time.") from error
            due = due.astimezone().replace(tzinfo=None) if due.tzinfo else due
        else:
            raise AutomationError("Tell me when to remind you.")
        if due <= datetime.now():
            raise AutomationError("That time has already passed.")
        store.add_reminder(a.text, due.timestamp())
        return ToolResult(f"I'll remind you {when(due.timestamp())}: {a.text}.",
                          ui={"type": "refresh", "what": "reminders"})

    @add("list_reminders", Risk.READ, NoArgs, "List reminders", "List upcoming reminders.")
    def list_reminders(a: NoArgs) -> ToolResult:
        items = store.reminders()
        first = f" Next is {items[0]['body']}, {when(items[0]['due'])}." if items else ""
        return ToolResult(f"You have {len(items)} upcoming {'reminder' if len(items) == 1 else 'reminders'}.{first}",
                          [{"id": r["id"], "text": r["body"], "due": when(r["due"])} for r in items])

    @add("cancel_reminder", Risk.ACT, IdArgs, "Cancel a reminder", "Cancel a reminder by id, from list_reminders.")
    def cancel_reminder(a: IdArgs) -> ToolResult:
        if not store.delete_reminder(a.id):
            raise AutomationError("I can't find that reminder.")
        return ToolResult("I cancelled that reminder.", ui={"type": "refresh", "what": "reminders"})

    @add("remember", Risk.ACT, FactArgs, lambda a: f"Remember: {a.fact}",
         "Remember a lasting fact across conversations, only when the user asks. Never store passwords or card numbers.")
    def remember(a: FactArgs) -> ToolResult:
        store.remember(a.fact)
        return ToolResult("I'll remember that.")

    @add("forget", Risk.ACT, QueryArgs, lambda a: f"Forget {a.query}", "Forget remembered facts containing these words.")
    def forget(a: QueryArgs) -> ToolResult:
        matches = [m for m in store.memories() if a.query.casefold() in m["fact"].casefold()]
        for memory in matches:
            store.forget(memory["id"])
        if not matches:
            raise AutomationError("I don't have anything saved about that.")
        return ToolResult(f"I forgot {len(matches)} saved {'fact' if len(matches) == 1 else 'facts'}.")

