"""Text to speech with interchangeable engines.

local  Piper neural voices, on this computer. The default.
sapi   The voices built into Windows. Also the fallback while a voice downloads.
edge   Microsoft's online neural voices. Sends the reply text to Microsoft.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import sys
import tempfile
import threading
import wave
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .models import LOCAL_VOICES, voice_dir, voice_ready

log = logging.getLogger(__name__)


class SpeechError(RuntimeError):
    pass


@dataclass
class Audio:
    data: bytes
    mime: str


def speakable(text: str) -> str:
    """Remove what sounds wrong aloud: markdown, code, links and emoji."""
    text = re.sub(r"```.*?(```|$)", " I've put the code on screen. ", text, flags=re.DOTALL)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://(?:www\.)?([^/\s)]+)\S*", r"\1", text)
    text = re.sub(r"[*_#`>|~]+", " ", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]", "", text)
    text = text.replace("°C", " degrees").replace("°F", " degrees").replace("SUZARIS", "Suzaris")
    return re.sub(r"\s+", " ", text).strip()


class SentenceSplitter:
    """Turns streamed text into sentences, so speech can start before the reply ends."""

    _END = re.compile(r"(?<=[.!?…])[\"')\]]*\s+(?=\S)|\n+")
    _ABBREVIATION = re.compile(r"(\b(mr|mrs|ms|dr|prof|st|vs|etc|e\.g|i\.e|no)|\b[A-Z]|^\d+)\.$", re.IGNORECASE)

    def __init__(self) -> None:
        self._buffer = ""

    def feed(self, text: str) -> list[str]:
        self._buffer += text
        out, start = [], 0
        if self._buffer.count("```") % 2:
            return []  # Wait for the code block to finish.
        for match in self._END.finditer(self._buffer):
            piece = self._buffer[start:match.start()].strip()
            if self._ABBREVIATION.search(piece):
                continue
            if piece:
                out.append(piece)
            start = match.end()
        self._buffer = self._buffer[start:]
        return out

    def flush(self) -> list[str]:
        rest, self._buffer = self._buffer.strip(), ""
        return [rest] if rest else []


def pcm_to_wav(samples: np.ndarray, rate: int) -> bytes:
    pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2")
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(pcm.tobytes())
    return out.getvalue()


class Engine(ABC):
    @abstractmethod
    async def synthesize(self, text: str, voice: str, rate: float) -> Audio: ...


class LocalEngine(Engine):
    def __init__(self) -> None:
        self._name, self._tts = "", None
        self._lock = threading.Lock()

    def _load(self, voice: str):
        if self._name != voice:
            import sherpa_onnx as sherpa

            folder = voice_dir(voice)
            config = sherpa.OfflineTtsConfig(model=sherpa.OfflineTtsModelConfig(
                vits=sherpa.OfflineTtsVitsModelConfig(
                    model=str(folder / f"{voice}.onnx"), lexicon="", tokens=str(folder / "tokens.txt"),
                    data_dir=str(folder / "espeak-ng-data")),
                num_threads=2))
            if not config.validate():
                raise SpeechError("The voice files are damaged. Delete them in Settings to download them again.")
            self._tts, self._name = sherpa.OfflineTts(config), voice
        return self._tts

    def _speak(self, text: str, voice: str, rate: float) -> Audio:
        with self._lock:
            result = self._load(voice).generate(text, sid=0, speed=rate)
        samples = np.asarray(result.samples, dtype=np.float32)
        if not len(samples):
            raise SpeechError("The voice produced no audio.")
        return Audio(pcm_to_wav(samples, result.sample_rate), "audio/wav")

    async def synthesize(self, text: str, voice: str, rate: float) -> Audio:
        name = voice if voice in LOCAL_VOICES else next(iter(LOCAL_VOICES))
        if not voice_ready(name):
            raise SpeechError("That voice hasn't finished downloading.")
        return await asyncio.to_thread(self._speak, text, name, rate)


class SapiEngine(Engine):
    @staticmethod
    def voices() -> list[str]:
        if sys.platform != "win32":
            return []
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            return [v.GetDescription() for v in speaker.GetVoices()]
        finally:
            pythoncom.CoUninitialize()

    @staticmethod
    def _speak(text: str, voice: str, rate: float) -> Audio:
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        handle, name = tempfile.mkstemp(suffix=".wav")
        os.close(handle)  # Windows can't delete a file that is still open.
        path = Path(name)
        try:
            speaker = win32com.client.Dispatch("SAPI.SpVoice")
            for candidate in speaker.GetVoices():
                if voice and voice == candidate.GetDescription():
                    speaker.Voice = candidate
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Open(str(path), 3)  # SSFMCreateForWrite
            speaker.AudioOutputStream = stream
            speaker.Rate = max(-10, min(10, round((rate - 1) * 10)))
            speaker.Speak(text, 16)  # SPF_IS_NOT_XML, so text can't carry SAPI markup.
            stream.Close()
            speaker = stream = candidate = None  # Release these before COM shuts down.
            return Audio(path.read_bytes(), "audio/wav")
        finally:
            pythoncom.CoUninitialize()
            path.unlink(missing_ok=True)

    async def synthesize(self, text: str, voice: str, rate: float) -> Audio:
        if sys.platform != "win32":
            raise SpeechError("Windows voices are only available on Windows.")
        try:
            return await asyncio.to_thread(self._speak, text, voice, rate)
        except Exception as error:
            log.warning("Windows voice failed", exc_info=error)
            raise SpeechError(f"The Windows voice didn't respond ({type(error).__name__}).") from error


class EdgeEngine(Engine):
    VOICES = {
        "en-GB-RyanNeural": "Ryan, British", "en-GB-SoniaNeural": "Sonia, British",
        "en-US-AndrewNeural": "Andrew, American", "en-US-AvaNeural": "Ava, American",
        "en-IN-PrabhatNeural": "Prabhat, Indian English", "en-IN-NeerjaNeural": "Neerja, Indian English",
        "ne-NP-SagarNeural": "Sagar, Nepali", "ne-NP-HemkalaNeural": "Hemkala, Nepali",
    }

    async def synthesize(self, text: str, voice: str, rate: float) -> Audio:
        import edge_tts

        name = voice if voice in self.VOICES else next(iter(self.VOICES))
        out = b""
        try:
            async for chunk in edge_tts.Communicate(text, name, rate=f"{round((rate - 1) * 100):+d}%").stream():
                if chunk["type"] == "audio":
                    out += chunk["data"]
        except Exception as error:
            raise SpeechError("The online voice service didn't respond.") from error
        if not out:
            raise SpeechError("The online voice service sent no audio.")
        return Audio(out, "audio/mpeg")


class Speaker:
    """Picks the configured engine and falls back to another when it fails."""

    def __init__(self) -> None:
        self.engines: dict[str, Engine] = {"local": LocalEngine(), "sapi": SapiEngine(), "edge": EdgeEngine()}

    async def synthesize(self, text: str, engine: str, voice: str, rate: float) -> Audio | None:
        clean = speakable(text)
        if engine == "off" or not re.search(r"\w", clean):
            return None
        order = [engine] + [name for name in ("local", "sapi") if name != engine]  # Never falls back to online.
        problem: Exception | None = None
        for name in order:
            try:
                return await self.engines[name].synthesize(clean, voice if name == engine else "", rate)
            except Exception as error:
                problem = problem or error
                log.info("Speech engine %s failed: %s", name, error)
        raise SpeechError(str(problem))
