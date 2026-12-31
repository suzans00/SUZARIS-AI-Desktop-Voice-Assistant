"""Connects the interface, the voice pipeline, the AI and the tools."""

from __future__ import annotations

import asyncio
import base64
import itertools
import logging
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

from .ai import prompts
from .ai.agent import Agent, TurnRecord, history
from .ai.base import Provider
from .ai.providers import create_provider, missing_setup
from .automation.platform_base import Platform, current_platform
from .automation.registry import Approval, ToolRunner, TurnContext
from .automation.tools import Desk, build_tools
from .config import api_key_for, data_dir
from .database.store import Store
from .file_manager.index import FileIndex, default_roots
from .system_monitor.monitor import SystemMonitor
from .voice.listener import Listener
from .voice.models import LOCAL_VOICES, download_voice, voice_ready
from .voice.stt import Transcriber, VoiceDetector
from .voice.tts import EdgeEngine, SapiEngine, SentenceSplitter, Speaker, SpeechError, speakable

log = logging.getLogger(__name__)
CONFIRM_SECONDS = 60
Send = Callable[[dict], Awaitable[None]]


class Assistant:
    def __init__(self, platform: Platform | None = None, *, voice: bool = True, indexing: bool = True):
        folder = data_dir()
        self.store = Store(folder / "suzaris.db")
        self.settings = self.store.load_settings()
        self.index = FileIndex(folder / "files.db", self._index_status)
        self.monitor = SystemMonitor()
        self.platform = platform or current_platform()
        self.desk = Desk(self.platform, self.store, self.index, self.monitor, lambda: self.settings)
        self.runner = ToolRunner(self._ask, self._record)
        build_tools(self.runner, self.desk)
        self.provider: Provider | None = None
        self.speaker = Speaker()
        self.transcriber = Transcriber()
        self.listener: Listener | None = None

        self.speaking = False
        self.confirming = False
        self.conversation_id: int | None = None
        self._clients: set[Send] = set()
        self._ids = itertools.count(1)
        self._turn: asyncio.Task | None = None
        self._turn_id = 0
        self._confirms: dict[int, tuple[asyncio.Future, dict]] = {}
        self._spoken: deque[tuple[float, str]] = deque(maxlen=12)
        self._playing: set[int] = set()
        self._tasks: set[asyncio.Task] = set()
        self._voice_state: dict[str, Any] = {"stt": "off", "tts": "off", "detail": "", "progress": None}
        self._use_voice, self._use_index = voice, indexing
        self._loop: asyncio.AbstractEventLoop | None = None
        self._state = "idle"

    # Lifecycle ----------------------------------------------------------------
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.provider = create_provider(self.settings)
        self._spawn(self._reminder_loop())
        self._spawn(asyncio.to_thread(self.desk.apps))
        if self._use_voice:
            self._spawn(self._load_voice())
        if self._use_index:
            self._spawn(self._index_loop())

    async def stop(self) -> None:
        self.index.stop()
        await self.cancel_turn()
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self.provider:
            await self.provider.close()
        self.store.close()

    def _spawn(self, work) -> asyncio.Task:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)

        def finished(done: asyncio.Task) -> None:
            self._tasks.discard(done)
            if not done.cancelled() and done.exception():
                log.error("Background task failed", exc_info=done.exception())

        task.add_done_callback(finished)
        return task

    # Messages to the interface --------------------------------------------------
    def connect(self, send: Send) -> None:
        self._clients.add(send)

    def disconnect(self, send: Send) -> None:
        self._clients.discard(send)
        if not self._clients:
            self.speaking = False
            self._playing.clear()

    async def emit(self, kind: str, **data) -> None:
        for send in list(self._clients):
            try:
                await send({"type": kind, **data})
            except Exception:
                self.disconnect(send)

    async def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            await self.emit("state", value=state)

    async def settle(self) -> None:
        """Show whatever state is true once something finishes."""
        if self.confirming:
            await self.set_state("listening")
        elif self.speaking:
            await self.set_state("speaking")
        elif self._turn and not self._turn.done():
            await self.set_state("thinking")
        elif self.listener and self.listener.active:
            await self.set_state("listening")
        else:
            await self.set_state("idle")

    def hello(self) -> dict:
        return {"state": self._state, "settings": self.settings.model_dump(), "voice": self._voice_state,
                "ai": self.ai_status(), "index": self.index.status(), "details": self.monitor.details(),
                "conversation": self.conversation_id,
                "confirms": [info for _, info in self._confirms.values()]}

    def ai_status(self) -> dict:
        return {"ready": self.provider is not None, "provider": self.settings.provider,
                "model": self.settings.effective_model, "problem": missing_setup(self.settings),
                "has_key": {p: bool(api_key_for(p)) for p in ("anthropic", "gemini", "openai_compatible")}}

    def _record(self, tool: str, title: str, detail: str, status: str) -> None:
        entry = self.store.log_activity(tool, title, detail, status)
        if self._loop:
            asyncio.run_coroutine_threadsafe(self.emit("activity", item=entry), self._loop)

    def _index_status(self, status: dict) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.emit("index", status=status), self._loop)

    # Turns ----------------------------------------------------------------------
    async def submit(self, text: str, source: str) -> None:
        text = text.strip()[:8000]
        if not text:
            return
        await self.cancel_turn()
        if self.listener:
            self.listener.close_window()
        self._turn_id = next(self._ids)
        self._turn = asyncio.create_task(self._run_turn(self._turn_id, text, source))

    async def cancel_turn(self) -> None:
        """Stop talking and stop working on the current request."""
        self.speaking = False
        self._playing.clear()
        for future, _ in list(self._confirms.values()):
            if not future.done():
                future.set_result(False)
        await self.emit("audio.stop")
        if self._turn and not self._turn.done():
            self._turn.cancel()
            await asyncio.gather(self._turn, return_exceptions=True)
        self._turn = None

    async def _run_turn(self, turn_id: int, text: str, source: str) -> None:
        record, context = TurnRecord(), TurnContext()
        await self.set_state("thinking")
        await self.emit("turn.start", turn=turn_id, text=text, source=source)
        voice = SpeechQueue(self, turn_id)
        splitter = SentenceSplitter()
        shown_ui = 0

        async def on_text(delta: str) -> None:
            nonlocal shown_ui
            await self.emit("turn.delta", turn=turn_id, text=delta)
            for sentence in splitter.feed(delta):
                voice.say(sentence)
            for item in context.ui[shown_ui:]:
                await self.emit("ui", item=item)
            shown_ui = len(context.ui)

        interrupted = False
        try:
            earlier = history(self.store.turns(self.conversation_id, 20)) if self.conversation_id else []
            info = prompts.context(self.settings, self.store.memories(), self.desk.last_file)
            await Agent(self.runner, self.provider).run(text, earlier, prompts.SYSTEM, info, record, context, on_text)
        except asyncio.CancelledError:
            interrupted = True
            voice.drop()
        except Exception as error:
            log.exception("Turn failed")
            record.error = f"Something went wrong inside me ({type(error).__name__})."
        for item in context.ui[shown_ui:]:
            await self.emit("ui", item=item)
        if not interrupted:
            for sentence in splitter.flush():
                voice.say(sentence)
            if record.error:
                voice.say(record.error)
        record.seal()
        answer = " ".join(filter(None, [record.text.strip(), record.error]))
        if self.conversation_id is None:
            self.conversation_id = self.store.create_conversation(text)
        self.store.add_turn(self.conversation_id, source, text, answer, history([{"messages": record.messages}]))
        await self.emit("turn.end", turn=turn_id, text=answer, error=record.error, interrupted=interrupted,
                        conversation=self.conversation_id)
        if interrupted:
            raise asyncio.CancelledError
        if record.error:
            await self.set_state("error")
        await voice.finish()
        if not self.speaking:
            if record.error:
                await asyncio.sleep(2.5)
            self._turn = None
            await self._after_speaking()

    async def _after_speaking(self) -> None:
        if self.listener and self.settings.follow_up_seconds and self._clients:
            self.listener.open_window(self.settings.follow_up_seconds)
            self._spawn(self._window_timer(self.settings.follow_up_seconds))
        await self.settle()

    async def _window_timer(self, seconds: float) -> None:
        await asyncio.sleep(seconds + 0.1)
        while self.listener and self.listener.active:
            await asyncio.sleep(0.25)
        if self._state == "listening":
            await self.settle()

    # Speaking -------------------------------------------------------------------
    def spoken_recently(self) -> str:
        cutoff = time.monotonic() - 20
        return " ".join(text for at, text in self._spoken if at > cutoff)

    async def play(self, turn_id: int, sequence: int, text: str) -> bool:
        s = self.settings
        try:
            audio = await self.speaker.synthesize(text, s.tts_engine, s.tts_voice, s.tts_rate)
        except SpeechError as error:
            await self.emit("notice", level="warning", text=f"I can't speak right now. {error}")
            return False
        if audio is None or not self._clients:
            return False
        self._spoken.append((time.monotonic(), speakable(text)))
        self.speaking = True
        self._playing.add(turn_id)
        await self.emit("audio", turn=turn_id, seq=sequence, mime=audio.mime,
                        data=base64.b64encode(audio.data).decode("ascii"))
        if not self.confirming:
            await self.set_state("speaking")
        return True

    async def playback_ended(self, turn_id: int) -> None:
        if turn_id not in self._playing:
            return
        self._playing.discard(turn_id)
        if self._playing:
            return
        self.speaking = False
        if self._turn is None or self._turn.done():
            await self._after_speaking()
        else:
            await self.settle()

    async def announce(self, text: str) -> None:
        """Say something outside a turn, such as a reminder."""
        voice = SpeechQueue(self, next(self._ids))
        voice.say(text)
        await voice.finish()

    # Approvals ------------------------------------------------------------------
    async def _ask(self, approval: Approval) -> bool:
        confirm_id = next(self._ids)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        info = {"id": confirm_id, "title": approval.title, "detail": approval.detail, "danger": approval.danger,
                "seconds": CONFIRM_SECONDS}
        self._confirms[confirm_id] = (future, info)
        self.confirming = True
        if self.listener:
            self.listener.reset()  # Speech from before the question can't answer it.
        try:
            await self.emit("confirm", item=info)
            await self.set_state("listening")
            self._spawn(self.announce(approval.title))
            return await asyncio.wait_for(future, CONFIRM_SECONDS)
        except asyncio.TimeoutError:
            return False
        finally:
            self._confirms.pop(confirm_id, None)
            self.confirming = bool(self._confirms)
            await self.emit("confirm.done", id=confirm_id)
            await self.settle()

    def answer_confirm(self, confirm_id: int, approved: bool) -> None:
        entry = self._confirms.get(confirm_id)
        if entry and not entry[0].done():
            entry[0].set_result(approved is True)

    # Listener callbacks -----------------------------------------------------------
    async def voice_event(self, kind: str, **data) -> None:
        if kind == "duck":
            await self.emit("audio.duck")
        elif kind == "resume":
            await self.emit("audio.resume")
        elif kind == "unclear":
            await self.emit("notice", level="info", text="Please say yes or no, or use the buttons.")
        elif kind == "partial":
            await self.emit("transcript", text=data["text"])
        elif kind in {"wake", "listening", "speech_start"}:
            if kind == "wake":
                await self.emit("wake")
            await self.set_state("listening")
            if kind == "listening":
                self._spawn(self._window_timer(8))
        elif kind == "idle":
            await self.settle()

    async def voice_command(self, text: str) -> None:
        await self.submit(text, "voice")

    async def voice_confirm(self, approved: bool) -> None:
        # With two questions open, a spoken yes would be ambiguous. Only the newest is ever answered.
        if self._confirms:
            self.answer_confirm(max(self._confirms), approved)

    async def voice_stop(self) -> None:
        await self.cancel_turn()

    async def activate_mic(self) -> None:
        """The microphone button or shortcut was pressed."""
        await self.cancel_turn()
        if not self.listener:
            await self.emit("notice", level="warning",
                            text=self._voice_state["detail"] or "Speech recognition is still starting.")
            await self.settle()
            return
        self.listener.reset()
        self.listener.open_window(9)
        self._spawn(self._window_timer(9))
        await self.set_state("listening")

    # Voice models -----------------------------------------------------------------
    async def _voice_status(self, **changes) -> None:
        self._voice_state = {**self._voice_state, **changes}
        await self.emit("voice", status=self._voice_state)

    async def _load_voice(self) -> None:
        s = self.settings
        await self._voice_status(stt="loading", detail="Preparing speech recognition. The first start downloads it.")
        try:
            await asyncio.to_thread(self.transcriber.load, s.stt_model)
            detector = await asyncio.to_thread(VoiceDetector)
            self.listener = Listener(self, self.transcriber, detector)
            self._apply_voice_settings()
            await self._voice_status(stt="ready", detail="")
        except Exception as error:
            log.exception("Speech recognition failed to load")
            await self._voice_status(stt="error", detail="Speech recognition couldn't start. Check the internet "
                                     f"connection for the first download ({type(error).__name__}).")
        await self._load_tts()

    async def _load_tts(self) -> None:
        name = self.settings.tts_voice if self.settings.tts_voice in LOCAL_VOICES else next(iter(LOCAL_VOICES))
        if self.settings.tts_engine != "local" or voice_ready(name):
            await self._voice_status(tts="off" if self.settings.tts_engine == "off" else "ready", progress=None)
            return
        loop, last = asyncio.get_running_loop(), 0.0

        def progress(fraction: float) -> None:
            nonlocal last
            if fraction - last >= 0.02:
                last = fraction
                asyncio.run_coroutine_threadsafe(self._voice_status(tts="loading", progress=round(fraction, 2)), loop)

        try:
            await self._voice_status(tts="loading", progress=0)
            await asyncio.to_thread(download_voice, name, progress)
            await asyncio.sleep(0.05)
            await self._voice_status(tts="ready", progress=None)
        except Exception as error:
            log.warning("Voice download failed: %s", error)
            await self._voice_status(tts="error", progress=None)
            await self.emit("notice", level="warning",
                            text="The voice couldn't be downloaded, so I'll use the Windows voice for now.")

    def _apply_voice_settings(self) -> None:
        if self.listener:
            self.listener.wake_enabled = self.settings.wake_word_enabled
            self.listener.barge_in = self.settings.barge_in
            self.listener.language = self.settings.stt_language if not self.settings.stt_model.endswith(".en") else "en"

    async def voices(self) -> dict:
        try:
            sapi = await asyncio.to_thread(SapiEngine.voices)
        except Exception:
            sapi = []
        return {"local": [{"id": k, "label": v[0]} for k, v in LOCAL_VOICES.items()],
                "edge": [{"id": k, "label": v} for k, v in EdgeEngine.VOICES.items()],
                "sapi": [{"id": v, "label": v} for v in sapi]}

    # Settings -----------------------------------------------------------------------
    async def update_settings(self, changes: dict) -> dict:
        before = self.settings
        self.settings = self.store.save_settings(changes)
        if {"provider", "model", "openai_base_url"} & changes.keys():
            old, self.provider = self.provider, create_provider(self.settings)
            if old:
                await old.close()
            await self.emit("ai", status=self.ai_status())
        self._apply_voice_settings()
        if self._use_voice and before.stt_model != self.settings.stt_model:
            self._spawn(self._load_voice())
        elif self._use_voice and (before.tts_voice, before.tts_engine) != (self.settings.tts_voice,
                                                                           self.settings.tts_engine):
            self._spawn(self._load_tts())
        if self._use_index and (before.index_roots, before.index_contents) != (self.settings.index_roots,
                                                                               self.settings.index_contents):
            self._spawn(self.rebuild_index())
        await self.emit("settings", value=self.settings.model_dump())
        return self.settings.model_dump()

    # Background loops ----------------------------------------------------------------
    async def rebuild_index(self) -> None:
        roots = [Path(r) for r in self.settings.index_roots if Path(r).is_dir()] or default_roots()
        await asyncio.to_thread(self.index.rebuild, roots, self.settings.index_contents)

    async def _index_loop(self) -> None:
        await asyncio.sleep(3)  # Let the window appear first.
        while True:
            last = self.index.status()["last_full"]
            if not last or time.time() - last > 6 * 3600:
                await self.rebuild_index()
            await asyncio.sleep(900)

    async def _reminder_loop(self) -> None:
        while True:
            # Hold reminders until someone is there to see them.
            for reminder in self.store.due_reminders() if self._clients else []:
                self.store.mark_fired(reminder["id"])
                late = time.time() - reminder["due"] > 120
                due = datetime.fromtimestamp(reminder["due"]).strftime("%I:%M %p").lstrip("0")
                await self.emit("reminder", id=reminder["id"], text=reminder["body"], late=late, due=due)
                self._record("reminder", f"Reminder: {reminder['body']}", f"Was due at {due}." if late else "On time.",
                             "done")
                if not self.confirming:
                    self._spawn(self.announce(f"Here's your reminder: {reminder['body']}."))
            await asyncio.sleep(2)


class SpeechQueue:
    """Synthesises sentences in order while the reply is still being written."""

    def __init__(self, assistant: Assistant, turn_id: int):
        self.assistant, self.turn_id = assistant, turn_id
        self._queue: asyncio.Queue[str | None] = asyncio.Queue()
        self._sent = 0
        self._task = asyncio.create_task(self._work())

    def say(self, sentence: str) -> None:
        self._queue.put_nowait(sentence)

    def drop(self) -> None:
        self._task.cancel()

    async def _work(self) -> None:
        while (sentence := await self._queue.get()) is not None:
            if await self.assistant.play(self.turn_id, self._sent, sentence):
                self._sent += 1

    async def finish(self) -> None:
        self._queue.put_nowait(None)
        await self._task
        if self._sent:
            await self.assistant.emit("audio.end", turn=self.turn_id, count=self._sent)
