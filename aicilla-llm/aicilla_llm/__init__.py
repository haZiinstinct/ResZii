"""Factory & public exports for `aicilla-llm` (lean Claude-only architecture)."""

from __future__ import annotations

from aicilla_auth import AuthProfile

from .anthropic_provider import AnthropicProvider
from .base import ChatMessage, LLMProvider, LLMResponse, StreamChunk, ToolCall, ToolDefinition
from .claude_cli_provider import ClaudeCLIProvider


def create_provider_from_profile(profile: AuthProfile) -> LLMProvider | None:
    """Instantiate the configured Claude LLMProvider, or return None in offline mode."""
    if not profile.is_configured or profile.provider == "offline":
        return None
    if profile.provider == "claude_cli":
        return ClaudeCLIProvider(model=profile.model or "sonnet")
    if profile.provider == "anthropic":
        return AnthropicProvider(
            api_key=profile.api_key,
            oauth_access_token=profile.oauth_access_token,
            model=profile.model,
            base_url=profile.base_url or "https://api.anthropic.com",
        )
    return None


__all__ = [
    "AnthropicProvider",
    "ChatMessage",
    "ClaudeCLIProvider",
    "LLMProvider",
    "LLMResponse",
    "StreamChunk",
    "ToolCall",
    "ToolDefinition",
    "create_provider_from_profile",
]
