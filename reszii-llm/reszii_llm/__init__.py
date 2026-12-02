"""Factory & public exports for `reszii-llm` (lean Claude-only architecture)."""

from __future__ import annotations

from reszii_auth import AuthProfile

from .base import ChatMessage, LLMProvider, LLMResponse, ToolCall, ToolDefinition
from .claude_cli_provider import ClaudeCLIProvider


def create_provider_from_profile(profile: AuthProfile) -> LLMProvider | None:
    """Instantiate the configured Claude LLMProvider, or return None in offline mode."""
    if not profile.is_configured or profile.provider == "offline":
        return None
    if profile.provider == "claude_cli":
        return ClaudeCLIProvider(model=profile.model or "sonnet")
    if profile.provider == "anthropic":
        # Imported lazily: the `anthropic` SDK is only needed for the optional API-Key mode.
        from .anthropic_provider import AnthropicProvider  # noqa: PLC0415

        return AnthropicProvider(
            api_key=profile.api_key,
            model=profile.model,
            base_url=profile.base_url or "https://api.anthropic.com",
        )
    return None


def __getattr__(name: str):
    if name == "AnthropicProvider":
        from .anthropic_provider import AnthropicProvider  # noqa: PLC0415

        return AnthropicProvider
    raise AttributeError(name)


__all__ = [
    "AnthropicProvider",
    "ChatMessage",
    "ClaudeCLIProvider",
    "LLMProvider",
    "LLMResponse",
    "ToolCall",
    "ToolDefinition",
    "create_provider_from_profile",
]
