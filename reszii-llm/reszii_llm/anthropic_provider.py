"""Primary Anthropic Claude LLMProvider supporting API-Key and OAuth Bearer tokens."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from .base import ChatMessage, LLMProvider, LLMResponse, StreamChunk, ToolCall, ToolDefinition


class AnthropicProvider(LLMProvider):
    """Anthropic Messages API provider (API-Key and Claude CLI OAuth Bearer auth)."""

    provider_name = "anthropic"
    ANTHROPIC_VERSION = "2023-06-01"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        oauth_access_token: str | None = None,
        model: str = "claude-sonnet-4-5",
        base_url: str = "https://api.anthropic.com",
        timeout: float = 90.0,
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(model=model)
        if not api_key and not oauth_access_token:
            raise ValueError("AnthropicProvider benötigt entweder `api_key` oder `oauth_access_token`.")
        self.api_key = api_key
        self.oauth_access_token = oauth_access_token
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._client = client

    def _headers(self) -> dict[str, str]:
        headers = {
            "anthropic-version": self.ANTHROPIC_VERSION,
            "content-type": "application/json",
        }
        if self.oauth_access_token and not self.api_key:
            headers["Authorization"] = f"Bearer {self.oauth_access_token}"
            headers["anthropic-beta"] = "oauth-2025-04-20"
        elif self.api_key:
            headers["x-api-key"] = self.api_key
        return headers

    @staticmethod
    def _encode_messages(messages: list[ChatMessage]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        api_messages: list[dict[str, Any]] = []

        for msg in messages:
            if msg.role == "system":
                if msg.content:
                    system_parts.append(msg.content)
                continue

            if msg.role == "user":
                api_messages.append({"role": "user", "content": msg.content})
            elif msg.role == "assistant":
                blocks: list[dict[str, Any]] = []
                if msg.content:
                    blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    blocks.append(
                        {
                            "type": "tool_use",
                            "id": tc.id,
                            "name": tc.name,
                            "input": tc.arguments,
                        }
                    )
                api_messages.append({"role": "assistant", "content": blocks or ""})
            elif msg.role == "tool":
                tool_block = {
                    "type": "tool_result",
                    "tool_use_id": msg.tool_call_id or "unknown",
                    "content": msg.content,
                }
                # Anthropic expects consecutive tool_results inside a single user turn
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
    def _encode_tools(tools: list[ToolDefinition] | None) -> list[dict[str, Any]]:
        if not tools:
            return []
        return [
            {
                "name": t.name,
                "description": t.description,
                "input_schema": t.input_schema,
            }
            for t in tools
        ]

    @staticmethod
    def _decode_response(data: dict[str, Any], default_model: str) -> LLMResponse:
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []

        for block in data.get("content") or []:
            btype = block.get("type")
            if btype == "text":
                text_parts.append(block.get("text", ""))
            elif btype == "tool_use":
                tool_calls.append(
                    ToolCall(
                        id=str(block.get("id", "")),
                        name=str(block.get("name", "")),
                        arguments=dict(block.get("input") or {}),
                    )
                )

        usage_raw = data.get("usage") or {}
        usage = {
            "input_tokens": int(usage_raw.get("input_tokens", 0)),
            "output_tokens": int(usage_raw.get("output_tokens", 0)),
        }
        return LLMResponse(
            content="\n".join(p for p in text_parts if p).strip(),
            tool_calls=tool_calls,
            stop_reason=str(data.get("stop_reason") or "end_turn"),
            model=str(data.get("model") or default_model),
            usage=usage,
        )

    def _build_payload(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None,
        temperature: float,
        max_tokens: int,
        stream: bool = False,
    ) -> dict[str, Any]:
        system_prompt, encoded_msgs = self._encode_messages(messages)
        payload: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": encoded_msgs,
        }
        if system_prompt:
            payload["system"] = system_prompt
        encoded_tools = self._encode_tools(tools)
        if encoded_tools:
            payload["tools"] = encoded_tools
        if stream:
            payload["stream"] = True
        return payload

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        payload = self._build_payload(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=False,
        )
        url = f"{self.base_url}/v1/messages"
        if self._client is not None:
            resp = self._client.post(url, headers=self._headers(), json=payload, timeout=self.timeout)
        else:
            with httpx.Client(timeout=self.timeout) as client:
                resp = client.post(url, headers=self._headers(), json=payload)
        resp.raise_for_status()
        return self._decode_response(resp.json(), self.model)

    def stream(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> Iterator[StreamChunk]:
        payload = self._build_payload(
            messages,
            tools=tools,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        url = f"{self.base_url}/v1/messages"
        full_text: list[str] = []
        tool_calls: list[ToolCall] = []
        active_tool: dict[str, Any] | None = None
        active_tool_json: list[str] = []
        stop_reason = "end_turn"

        def _consume(resp: httpx.Response) -> Iterator[StreamChunk]:
            nonlocal active_tool, active_tool_json, stop_reason
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                data_str = raw_line[5:].strip()
                if not data_str or data_str == "[DONE]":
                    continue
                try:
                    ev = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                etype = ev.get("type")
                if etype == "content_block_start":
                    blk = ev.get("content_block") or {}
                    if blk.get("type") == "tool_use":
                        active_tool = {"id": blk.get("id", ""), "name": blk.get("name", "")}
                        active_tool_json = []
                elif etype == "content_block_delta":
                    delta = ev.get("delta") or {}
                    if delta.get("type") == "text_delta":
                        txt = delta.get("text", "")
                        full_text.append(txt)
                        yield StreamChunk(text_delta=txt, done=False)
                    elif delta.get("type") == "input_json_delta" and active_tool is not None:
                        active_tool_json.append(delta.get("partial_json", ""))
                elif etype == "content_block_stop" and active_tool is not None:
                    raw_args = "".join(active_tool_json).strip()
                    try:
                        parsed_args = json.loads(raw_args) if raw_args else {}
                    except json.JSONDecodeError:
                        parsed_args = {}
                    tool_calls.append(
                        ToolCall(
                            id=str(active_tool["id"]),
                            name=str(active_tool["name"]),
                            arguments=parsed_args,
                        )
                    )
                    active_tool = None
                    active_tool_json = []
                elif etype == "message_delta":
                    stop_reason = str((ev.get("delta") or {}).get("stop_reason") or stop_reason)

            yield StreamChunk(
                text_delta="",
                done=True,
                response=LLMResponse(
                    content="".join(full_text).strip(),
                    tool_calls=tool_calls,
                    stop_reason=stop_reason,
                    model=self.model,
                ),
            )

        if self._client is not None:
            with self._client.stream("POST", url, headers=self._headers(), json=payload, timeout=self.timeout) as r:
                yield from _consume(r)
        else:
            with (
                httpx.Client(timeout=self.timeout) as client,
                client.stream("POST", url, headers=self._headers(), json=payload) as r,
            ):
                yield from _consume(r)
