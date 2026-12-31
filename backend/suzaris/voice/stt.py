"""Speech recognition and voice detection, both on this computer."""

from __future__ import annotations

import logging
import threading

import numpy as np

from .models import models_dir

log = logging.getLogger(__name__)
RATE = 16_000
FRAME = 512  # Samples per voice-detection step, 32 ms.


class VoiceDetector:
    """Silero voice activity detection over a short rolling window."""

    def __init__(self) -> None:
        from faster_whisper.vad import get_vad_model

        self._model = get_vad_model()

    def probability(self, window: np.ndarray) -> float:
        """How likely the last ~100 ms of this window is speech."""
        usable = window[-(len(window) // FRAME) * FRAME:]
        return float(np.asarray(self._model(usable)).reshape(-1)[-3:].max())


class Transcriber:
    def __init__(self) -> None:
        self._model, self._name = None, ""
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        return self._model is not None

    def load(self, name: str) -> None:
        from faster_whisper import WhisperModel

        with self._lock:
            if self._name == name:
                return
            options = dict(device="cpu", compute_type="int8", cpu_threads=0, download_root=str(models_dir() / "whisper"))
            try:
                self._model = WhisperModel(name, local_files_only=True, **options)
            except Exception:  # Not downloaded yet.
                self._model = WhisperModel(name, **options)
            self._name = name

    def transcribe(self, samples: np.ndarray, language: str = "en", quick: bool = False) -> str:
        with self._lock:
            if self._model is None:
                return ""
            segments, _ = self._model.transcribe(
                samples, language=None if language == "auto" else language, beam_size=1 if quick else 3,
                condition_on_previous_text=False, temperature=0.0, hotwords="Suzaris", without_timestamps=True)
            kept = [s.text for s in segments if not (s.no_speech_prob > 0.6 and s.avg_logprob < -0.8)]
        text = " ".join(" ".join(kept).split())
        # With nothing clear to hear, Whisper tends to echo its hint or these stock phrases.
        if text.lower().strip(" .!") in {"you", "thank you", "thanks for watching", "bye", "suzaris suzaris", ""}:
            return "" if text.lower().strip(" .!") != "thank you" else text
        return text
