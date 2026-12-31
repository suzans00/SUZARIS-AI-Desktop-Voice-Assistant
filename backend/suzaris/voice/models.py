"""Downloads and locates the on-device voices."""

from __future__ import annotations

import hashlib
import shutil
import tarfile
import tempfile
from pathlib import Path
from typing import Callable

import httpx

from ..config import data_dir

_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/vits-piper-{}.tar.bz2"

# Voice name -> (label, SHA-256 of the download).
LOCAL_VOICES: dict[str, tuple[str, str]] = {
    "en_GB-alan-medium": ("Alan, British",
        "a48d4017da0f77668b27bed63fe6e04dd64c6397e1fadad4f460efb0ef7c9012"),
    "en_GB-cori-medium": ("Cori, British",
        "49c9a5361bbdd95d7ca9687c4de11e5908481f65e7c7c368960df79949fdac2b"),
    "en_US-ryan-medium": ("Ryan, American",
        "c546af78b6395b4e7c4ce1ed899438b64426a362f5d4ec5fecd090ded9ad7505"),
    "en_US-amy-medium": ("Amy, American",
        "9a5d1fc497f85e8022b785bff5f8105203b1e33099ee6265203efc70b0cb0264"),
    "en_US-joe-medium": ("Joe, American",
        "261b903a1fb2ce621e2b5b14233cd41223c3b9f9590f896c11daee4df22d9bd3"),
}


def models_dir() -> Path:
    path = data_dir() / "models"
    path.mkdir(exist_ok=True)
    return path


def voice_dir(name: str) -> Path:
    return models_dir() / f"vits-piper-{name}"


def voice_ready(name: str) -> bool:
    return (voice_dir(name) / f"{name}.onnx").is_file()


def download_voice(name: str, progress: Callable[[float], None] = lambda fraction: None) -> Path:
    """Fetch a voice once, check it, and unpack it. Raises on any mismatch."""
    if voice_ready(name):
        return voice_dir(name)
    _, expected = LOCAL_VOICES[name]
    digest = hashlib.sha256()
    with tempfile.TemporaryDirectory(dir=models_dir()) as scratch:
        archive = Path(scratch) / "voice.tar.bz2"
        with httpx.stream("GET", _BASE.format(name), follow_redirects=True, timeout=60) as response:
            response.raise_for_status()
            total, seen = int(response.headers.get("content-length", 0)), 0
            with archive.open("wb") as out:
                for chunk in response.iter_bytes(1 << 18):
                    out.write(chunk)
                    digest.update(chunk)
                    seen += len(chunk)
                    progress(seen / total if total else 0)
        if digest.hexdigest() != expected:
            raise RuntimeError("The voice download didn't match its checksum, so I discarded it.")
        with tarfile.open(archive, "r:bz2") as bundle:
            bundle.extractall(scratch, filter="data")
        shutil.rmtree(voice_dir(name), ignore_errors=True)
        shutil.move(str(Path(scratch) / f"vits-piper-{name}"), str(voice_dir(name)))
    return voice_dir(name)
