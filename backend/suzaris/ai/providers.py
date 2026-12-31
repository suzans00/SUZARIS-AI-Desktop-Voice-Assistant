"""Build the configured provider. New providers are registered here."""

from __future__ import annotations

from ..config import Settings, api_key_for
from .base import Provider


def is_local_url(url: str) -> bool:
    return any(url.startswith(f"http://{host}") for host in ("127.0.0.1", "localhost", "[::1]"))


def missing_setup(settings: Settings) -> str:
    """What still has to be configured, or an empty string when ready."""
    if settings.provider == "anthropic" and not api_key_for("anthropic"):
        return "Add an Anthropic API key in Settings to turn on conversation."
    if settings.provider == "gemini" and not api_key_for("gemini"):
        return "Add a Google Gemini API key in Settings to turn on conversation."
    if settings.provider == "openai_compatible":
        if not settings.effective_model:
            return "Choose a model name for your AI server in Settings."
        if not api_key_for("openai_compatible") and not is_local_url(settings.openai_base_url):
            return "Add an API key for your AI server in Settings."
    return ""


def create_provider(settings: Settings) -> Provider | None:
    if missing_setup(settings):
        return None
    if settings.provider == "anthropic":
        from .anthropic_provider import AnthropicProvider

        return AnthropicProvider(api_key_for("anthropic"), settings.effective_model)
    from .openai_compatible import GeminiProvider, OpenAICompatibleProvider

    if settings.provider == "gemini":
        return GeminiProvider(api_key_for("gemini"), settings.effective_model)
    return OpenAICompatibleProvider(api_key_for("openai_compatible"), settings.effective_model,
                                    settings.openai_base_url)
