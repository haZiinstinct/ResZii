"""Factory & public exports for `aicilla-llm`."""

from __future__ import annotations

from aicilla_auth import AuthProfile

from .anthropic_provider import AnthropicProvider
from .base import ChatMessage, LLMProvider, LLMResponse, StreamChunk, ToolCall, ToolDefinition
from .ollama_provider import OllamaProvider
from .openai_provider import OpenAICompatibleProvider


def create_provider_from_profile(profile: AuthProfile) -> LLMProvider | None:
    """Instantiate the configured LLMProvider, or return None in offline mode."""
    if not profile.is_configured or profile.provider == "offline":
        return None
    if profile.provider == "anthropic":
        return AnthropicProvider(
            api_key=profile.api_key,
            oauth_access_token=profile.oauth_access_token,
            model=profile.model,
            base_url=profile.base_url or "https://api.anthropic.com",
        )
    if profile.provider == "openai_compatible":
        return OpenAICompatibleProvider(
            api_key=profile.api_key or "",
            model=profile.model,
            base_url=profile.base_url or "https://api.openai.com/v1",
            custom_headers=profile.custom_headers,
        )
    if profile.provider == "ollama":
        return OllamaProvider(
            model=profile.model,
            base_url=profile.base_url or "http://127.0.0.1:11434",
        )
    return None


__all__ = [
    "AnthropicProvider",
    "ChatMessage",
    "LLMProvider",
    "LLMResponse",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "StreamChunk",
    "ToolCall",
    "ToolDefinition",
    "create_provider_from_profile",
]
