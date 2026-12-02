"""Abstract LLMProvider interface and provider-agnostic chat/tool-calling data models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_MAX_TOKENS = 16000


class ToolDefinition(BaseModel):
    """MCP-compatible tool schema passed to LLM providers."""

    name: str
    description: str
    input_schema: dict[str, Any] = Field(
        default_factory=lambda: {"type": "object", "properties": {}, "required": []}
    )


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    tool_call_id: str | None = None
    tool_name: str | None = None
    # Provider-native content blocks of an assistant turn (thinking, tool_use, ...). Providers that
    # need them replayed unchanged (Anthropic API) read this; others ignore it.
    raw_content: list[Any] | None = Field(default=None, exclude=True, repr=False)


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    stop_reason: str = "end_turn"
    model: str = ""
    usage: dict[str, int] = Field(default_factory=dict)
    raw_content: list[Any] | None = Field(default=None, exclude=True, repr=False)


class LLMProvider(ABC):
    """Extensible interface for Claude providers (Claude Account CLI & Anthropic Messages API)."""

    provider_name: str = "abstract"

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMResponse:
        """Perform a single chat completion with optional structured tool definitions."""
