"""Abstract LLMProvider interface and provider-agnostic chat/tool-calling data models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, Field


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


class LLMResponse(BaseModel):
    content: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    stop_reason: str = "end_turn"
    model: str = ""
    usage: dict[str, int] = Field(default_factory=dict)


class StreamChunk(BaseModel):
    text_delta: str = ""
    done: bool = False
    response: LLMResponse | None = None


class LLMProvider(ABC):
    """Extensible interface for remote APIs (Claude, OpenAI/OpenRouter) and local LLMs (Ollama)."""

    provider_name: str = "abstract"

    def __init__(self, model: str) -> None:
        self.model = model

    @abstractmethod
    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """Perform a single chat completion with optional structured tool definitions."""

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> Iterator[StreamChunk]:
        """Default streaming implementation falling back to `complete()`."""
        resp = self.complete(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        if resp.content:
            yield StreamChunk(text_delta=resp.content, done=False)
        yield StreamChunk(text_delta="", done=True, response=resp)

    def health_check(self) -> tuple[bool, str]:
        """Return (is_healthy, status_message)."""
        return True, f"{self.provider_name} ({self.model}) bereit"
