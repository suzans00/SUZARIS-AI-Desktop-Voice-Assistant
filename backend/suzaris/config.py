"""Paths, environment configuration and user settings.

Secrets only ever come from the environment (or a .env file). They are never
written to the settings table and never sent to the renderer.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, field_validator


def data_dir() -> Path:
    override = os.environ.get("SUZARIS_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SUZARIS"
    else:
        path = Path.home() / ".local" / "share" / "suzaris"
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_environment() -> None:
    """Load .env from the project root, then the data folder. Real env vars win."""
    root = Path(__file__).resolve().parents[2]
    for candidate in (root / ".env", data_dir() / ".env"):
        if candidate.is_file():
            load_dotenv(candidate, override=False)


DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-6",
    "gemini": "gemini-3.8-flash",
    "openai_compatible": "",
}


def _default_provider() -> str:
    value = os.environ.get("SUZARIS_PROVIDER", "anthropic")
    return value if value in DEFAULT_MODELS else "anthropic"


class Settings(BaseModel):
    """Everything the user can change from the Settings page."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    # AI
    provider: Literal["anthropic", "gemini", "openai_compatible"] = Field(default_factory=_default_provider)
    model: str = Field(default_factory=lambda: os.environ.get("SUZARIS_MODEL", ""), max_length=120)
    openai_base_url: str = Field(
        default_factory=lambda: os.environ.get("OPENAI_BASE_URL", "http://127.0.0.1:11434/v1"),
        max_length=300,
    )
    user_name: str = Field("", max_length=60)

    # Voice
    wake_word_enabled: bool = True
    stt_model: Literal["tiny.en", "base.en", "small.en", "tiny", "base", "small", "medium"] = "base.en"
    stt_language: str = Field("en", max_length=5)
    tts_engine: Literal["local", "sapi", "edge", "off"] = "local"
    tts_voice: str = Field("en_GB-alan-medium", max_length=80)
    tts_rate: float = Field(1.0, ge=0.6, le=1.6)
    barge_in: bool = True
    follow_up_seconds: int = Field(7, ge=0, le=30)

    # Files
    index_roots: list[str] = Field(default_factory=list, max_length=20)
    index_contents: bool = True

    # Interface and system
    theme: Literal["light", "dark", "system"] = "light"
    weather_location: str = Field("", max_length=80)
    units: Literal["metric", "imperial"] = "metric"
    hotkey: str = Field("Control+Shift+Space", max_length=60)
    launch_at_startup: bool = False
    pinned_apps: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("openai_base_url")
    @classmethod
    def _http_only(cls, value: str) -> str:
        if value and not value.startswith(("http://", "https://")):
            raise ValueError("The base URL must start with http:// or https://")
        return value.rstrip("/")

    @property
    def effective_model(self) -> str:
        return self.model or DEFAULT_MODELS[self.provider]


def api_key_for(provider: str) -> str:
    name = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "openai_compatible": "OPENAI_API_KEY"}[provider]
    return os.environ.get(name, "").strip()
