"""Turns a stream of microphone audio into wake-ups, commands and interruptions."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from typing import Protocol

import numpy as np

from .stt import FRAME, RATE, Transcriber, VoiceDetector
from .wake import match_wake

log = logging.getLogger(__name__)

STEP = FRAME * 3  # 96 ms
WINDOW = FRAME * 16  # 0.5 s of context for voice detection
PREROLL_STEPS = 6
END_SILENCE = 0.65
MAX_UTTERANCE = 25.0
PARTIAL_EVERY = 0.8

YES = re.compile(r"^(yes|yeah|yep|yup|sure|okay|ok|do it|go ahead|confirm|approved?|please do|absolutely|of course)"
                 r"( (please|do it|go ahead|sure|yes))*$")
NO = re.compile(r"^(no|nope|nah|don't|do not|cancel|stop|never ?mind|deny|leave it)\b.{0,20}$")
STOP = re.compile(r"^(stop|stop it|stop talking|quiet|be quiet|shut up|enough|cancel|cancel that|never ?mind|hush|"
                  r"that's enough|okay stop|pause)$")


def plain(text: str) -> str:
    return re.sub(r"[^\w' ]", "", text.lower()).strip()


class Host(Protocol):
    """What the listener needs from the assistant."""

    speaking: bool
    confirming: bool

    async def voice_event(self, kind: str, **data) -> None: ...
    async def voice_command(self, text: str) -> None: ...
    async def voice_confirm(self, approved: bool) -> None: ...
    async def voice_stop(self) -> None: ...
    def spoken_recently(self) -> str: ...


class Listener:
    def __init__(self, host: Host, transcriber: Transcriber, detector: VoiceDetector):
        self.host, self.transcriber, self.detector = host, transcriber, detector
        self.wake_enabled, self.barge_in, self.language = True, True, "en"
        self.listen_until = 0.0  # While in the future, no wake phrase is needed.
        self._pending = np.zeros(0, dtype=np.float32)
        self._window = np.zeros(WINDOW, dtype=np.float32)
        self._preroll: deque[np.ndarray] = deque(maxlen=PREROLL_STEPS)
        self._speech: list[np.ndarray] = []
        self._in_speech = False
        self._hits = 0
        self._silence = 0.0
        self._began_while_speaking = False
        self._open = False  # This utterance is meant for us, so show it live.
        self._last_partial = 0.0
        self._partial: asyncio.Task | None = None
        self._utterance = 0
        self._finals: set[asyncio.Task] = set()

    # Control ------------------------------------------------------------------
    def open_window(self, seconds: float) -> None:
        self.listen_until = time.monotonic() + seconds

    def close_window(self) -> None:
        self.listen_until = 0.0

    @property
    def active(self) -> bool:
        return time.monotonic() < self.listen_until or (self._in_speech and self._open)

    def reset(self) -> None:
        self._pending = np.zeros(0, dtype=np.float32)
        self._window[:] = 0
        self._preroll.clear()
        self._speech, self._in_speech, self._hits, self._open = [], False, 0, False
        self._utterance += 1

    # Audio --------------------------------------------------------------------
    async def feed(self, pcm: bytes) -> None:
        samples = np.frombuffer(pcm[:len(pcm) // 2 * 2], dtype="<i2").astype(np.float32) / 32768
        self._pending = np.concatenate([self._pending, samples])
        while len(self._pending) >= STEP:
            step, self._pending = self._pending[:STEP], self._pending[STEP:]
            await self._step(step)

    async def _step(self, step: np.ndarray) -> None:
        self._window = np.concatenate([self._window[STEP:], step])
        chance = self.detector.probability(self._window)
        speaking = self.host.speaking

        if not self._in_speech:
            self._preroll.append(step)
            # Ask for clearer, longer speech before interrupting our own voice.
            level, needed = (0.8, 4) if speaking else (0.5, 2)
            self._hits = self._hits + 1 if chance >= level else 0
            if self._hits < needed or (speaking and not self.barge_in):
                return
            self._in_speech, self._hits, self._silence = True, 0, 0.0
            self._speech = list(self._preroll)
            self._utterance += 1
            self._began_while_speaking = speaking
            self._open = time.monotonic() < self.listen_until or speaking or self.host.confirming
            self._last_partial = time.monotonic()
            if speaking:
                await self.host.voice_event("duck")
            elif self._open:
                await self.host.voice_event("speech_start")
            return

        self._speech.append(step)
        self._silence = 0.0 if chance >= 0.35 else self._silence + STEP / RATE
        length = len(self._speech) * STEP / RATE
        if self._silence >= END_SILENCE or length >= MAX_UTTERANCE:
            samples, number, opened = np.concatenate(self._speech), self._utterance, self._open
            overlapped = self._began_while_speaking
            self._in_speech, self._speech, self._open = False, [], False
            self._preroll.clear()
            task = asyncio.create_task(self._finish(samples, number, opened, overlapped))
            self._finals.add(task)
            task.add_done_callback(self._finals.discard)
        elif time.monotonic() - self._last_partial >= PARTIAL_EVERY and (self._partial is None or self._partial.done()):
            if self._open or (self.wake_enabled and length < 4):
                self._last_partial = time.monotonic()
                self._partial = asyncio.create_task(self._preview(np.concatenate(self._speech), self._utterance))

    async def _preview(self, samples: np.ndarray, number: int) -> None:
        text = await asyncio.to_thread(self.transcriber.transcribe, samples, self.language, True)
        if number != self._utterance or not self._in_speech or not text:
            return
        if not self._open:
            woke, rest = match_wake(text)
            if not woke:
                return
            self._open = True
            await self.host.voice_event("wake")
            text = rest
        if not self._began_while_speaking:
            await self.host.voice_event("partial", text=text)

    # Finished utterances --------------------------------------------------------
    def _is_echo(self, text: str) -> bool:
        spoken = set(plain(self.host.spoken_recently()).split())
        words = plain(text).split()
        return bool(words and spoken) and sum(w in spoken for w in words) / len(words) >= 0.75

    async def _finish(self, samples: np.ndarray, number: int, opened: bool, overlapped: bool) -> None:
        text = await asyncio.to_thread(self.transcriber.transcribe, samples, self.language)
        woke, rest = match_wake(text)
        words = plain(rest if woke else text)

        if self.host.confirming:
            # An answer that overlapped our own voice could be an echo, so it never counts as approval.
            if YES.match(words) and not overlapped:
                await self.host.voice_confirm(True)
            elif NO.match(words):
                await self.host.voice_confirm(False)
            else:
                await self.host.voice_event("unclear" if words and not overlapped else "resume")
            return
        if overlapped:
            if not words or (not woke and self._is_echo(text)):
                await self.host.voice_event("resume")
                return
            await self.host.voice_stop()
            if STOP.match(words):
                await self.host.voice_event("idle")
                return
        elif not opened and not (woke and self.wake_enabled):
            return

        if woke and not rest:
            if not opened:
                await self.host.voice_event("wake")
            self.open_window(8)
            await self.host.voice_event("listening")
            return
        command = rest if woke else text
        if not plain(command):
            await self.host.voice_event("idle")
            return
        self.close_window()
        if STOP.match(plain(command)):
            await self.host.voice_stop()
            await self.host.voice_event("idle")
            return
        await self.host.voice_command(command)
