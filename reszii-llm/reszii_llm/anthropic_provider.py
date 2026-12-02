"""Optional Anthropic Messages API provider (API-Key mode) built on the official `anthropic` SDK."""

from __future__ import annotations

from typing import Any

import anthropic
from reszii_auth import DEFAULT_API_BASE_URL, DEFAULT_API_MODEL, normalize_base_url

from .base import DEFAULT_MAX_TOKENS, ChatMessage, LLMProvider, LLMResponse, ToolCall, ToolDefinition

# Models whose safety classifiers can decline a request and that support the server-side
# `fallbacks: "default"` re-run on another model (not available for Haiku or older generations).
_SERVER_FALLBACK_BETA = "server-side-fallback-2026-07-01"
_SERVER_FALLBACK_PREFIXES = ("claude-fable-5", "claude-mythos-5", "claude-opus-5", "claude-sonnet-5-5")


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API provider authenticated with an API key."""

    provider_name = "anthropic"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str = DEFAULT_API_MODEL,
        base_url: str = DEFAULT_API_BASE_URL,
        timeout: float = 120.0,
        client: Any | None = None,
    ) -> None:
        super().__init__(model=model or DEFAULT_API_MODEL)
        if client is None:
            if not api_key:
                raise ValueError("AnthropicProvider benötigt einen `api_key`.")
            # The SDK retries 408/409/429/5xx and connection errors with backoff (max_retries).
            client = anthropic.Anthropic(
                api_key=api_key,
                base_url=normalize_base_url(base_url),
                timeout=timeout,
                max_retries=2,
            )
        self._client = client

    @staticmethod
    def _encode_messages(messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        api_messages: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
            elif msg.role == "user":
                api_messages.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                if msg.raw_content:
                    # Replay the original blocks unchanged (thinking blocks must not be dropped or edited).
                    api_messages.append({"role": "assistant", "content": msg.raw_content})
                    continue
                blocks: list[dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append({"type": "tool_use", "id": tc.id, "name": tc.name, "input": tc.arguments})
                if blocks:  # the API rejects empty assistant content
                    api_messages.append({"role": "assistant", "content": blocks})
            elif msg.role == "tool":
                tool_block = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id or "unknown",
                    "content": msg.content,
                }
                # All tool_results answering one assistant turn must share a single user message
                if (
                    api_messages
                    and api_messages[-1]["role"] == "user"
                    and isinstance(api_messages[-1]["content"], list)
                ):
                    api_messages[-1]["content"].append(tool_block)
                else:
                    api_messages.append({"role": "user", "content": [tool_block]})

        return "\n\n".join(system_parts), api_messages

    @staticmethod
    def _decode_response(response: Any, default_model: str) -> LLMResponse:
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        blocks = list(getattr(response, "content", None) or [])

        for block in blocks:
            btype = getattr(block, "type", None)
            if btype == "text":
                text_parts.append(getattr(block, "text", "") or "")
            elif btype == "tool_use":
                raw_input = getattr(block, "input", None)
                tool_calls.append(
                    ToolCall(
                        id=str(getattr(block, "id", "")),
                        name=str(getattr(block, "name", "")),
                        arguments=dict(raw_input) if isinstance(raw_input, dict) else {},
                    )
                )

        usage_raw = getattr(response, "usage", None)
        usage = {
            "input_tokens": int(getattr(usage_raw, "input_tokens", 0) or 0),
            "output_tokens": int(getattr(usage_raw, "output_tokens", 0) or 0),
        }
        return LLMResponse(
            content="\n".join(p for p in text_parts if p).strip(),
            tool_calls=tool_calls,
            stop_reason=str(getattr(response, "stop_reason", None) or "end_turn"),
            model=str(getattr(response, "model", None) or default_model),
            usage=usage,
            raw_content=blocks or None,
        )

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        max_tokens: int = DEFAULT_MAX_TOKENS,
    ) -> LLMResponse:
        system_prompt, encoded_msgs = self._encode_messages(messages)
        # No sampling parameters and no explicit thinking config: current models reject both
        # and run adaptive thinking on their own.
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": encoded_msgs,
        }
        if system_prompt:
            params["system"] = system_prompt
        if tools:
            params["tools"] = [
                {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools
            ]

        try:
            if self.model.startswith(_SERVER_FALLBACK_PREFIXES):
                response = self._client.beta.messages.create(
                    betas=[_SERVER_FALLBACK_BETA], fallbacks="default", **params
                )
            else:
                response = self._client.messages.create(**params)
        except anthropic.AuthenticationError as exc:
            raise RuntimeError("Anthropic API-Key ungültig oder widerrufen. Bitte unter 'Claude verbinden' prüfen.") from exc
        except anthropic.NotFoundError as exc:
            raise RuntimeError(f"Modell '{self.model}' ist über die Anthropic API nicht verfügbar.") from exc
        except anthropic.RateLimitError as exc:
            raise RuntimeError("Anthropic API Rate-Limit erreicht. Bitte kurz warten und erneut senden.") from exc
        except anthropic.APIStatusError as exc:
            raise RuntimeError(f"Anthropic API Fehler ({exc.status_code}): {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            raise RuntimeError("Keine Verbindung zur Anthropic API. Bitte Internetverbindung prüfen.") from exc

        return self._decode_response(response, self.model)
