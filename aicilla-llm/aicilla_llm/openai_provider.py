"""OpenAI-compatible LLMProvider (OpenAI, OpenRouter, vLLM, LM Studio, custom endpoints)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import httpx

from .base import ChatMessage, LLMProvider, LLMResponse, StreamChunk, ToolCall, ToolDefinition


class OpenAICompatibleProvider(LLMProvider):
    """Generic OpenAI Chat Completions API provider with tool calling and streaming."""

    provider_name = "openai_compatible"

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "gpt-4.1",
        base_url: str = "https://api.openai.com/v1",
        custom_headers: dict[str, str] | None = None,
        timeout: float = 90.0,
        client: httpx.Client | None = None,
    ) -> None:
        super().__init__(model=model)
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.custom_headers = dict(custom_headers or {})
        self.timeout = timeout
        self._client = client

    def _headers(self) -> dict[str, str]:
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        headers.update(self.custom_headers)
        return headers

    @staticmethod
    def _encode_messages(messages: list[ChatMessage]) -> list[dict[str, Any]]:
        encoded: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role in {"system", "user"}:
                encoded.append({"role": msg.role, "content": msg.content})
            elif msg.role == "assistant":
                item: dict[str, Any] = {"role": "assistant", "content": msg.content or None}
                if msg.tool_calls:
                    item["tool_calls"] = [
                        {
                            "id": tc.id,
                            "type": "function",
                            "function": {
                                "name": tc.name,
                                "arguments": json.dumps(tc.arguments),
                            },
                        }
                        for tc in msg.tool_calls
                    ]
                encoded.append(item)
            elif msg.role == "tool":
                encoded.append(
                    {
                        "role": "tool",
                        "tool_call_id": msg.tool_call_id or "unknown",
                        "content": msg.content,
                    }
                )
        return encoded

    @staticmethod
    def _encode_tools(tools: list[ToolDefinition] | None) -> list[dict[str, Any]]:
        if not tools:
            return []
        return [
            {
                "type": "function",
                "function": {
                    "name": t.name,
                    "description": t.description,
                    "parameters": t.input_schema,
                },
            }
            for t in tools
        ]

    @staticmethod
    def _decode_response(data: dict[str, Any], default_model: str) -> LLMResponse:
        choices = data.get("choices") or []
        if not choices:
            return LLMResponse(content="", model=default_model)
        choice = choices[0]
        message = choice.get("message") or {}
        tool_calls: list[ToolCall] = []
        for raw_tc in message.get("tool_calls") or []:
            fn = raw_tc.get("function") or {}
            raw_args = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
            except json.JSONDecodeError:
                args = {}
            tool_calls.append(
                ToolCall(
                    id=str(raw_tc.get("id", "")),
                    name=str(fn.get("name", "")),
                    arguments=args,
                )
            )
        usage_raw = data.get("usage") or {}
        return LLMResponse(
            content=str(message.get("content") or "").strip(),
            tool_calls=tool_calls,
            stop_reason=str(choice.get("finish_reason") or "stop"),
            model=str(data.get("model") or default_model),
            usage={
                "input_tokens": int(usage_raw.get("prompt_tokens", 0)),
                "output_tokens": int(usage_raw.get("completion_tokens", 0)),
            },
        )

    def complete(
        self,
        messages: list[ChatMessage],
        *,
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._encode_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        encoded_tools = self._encode_tools(tools)
        if encoded_tools:
            payload["tools"] = encoded_tools
            payload["tool_choice"] = "auto"

        url = f"{self.base_url}/chat/completions"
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
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": self._encode_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }
        encoded_tools = self._encode_tools(tools)
        if encoded_tools:
            payload["tools"] = encoded_tools
            payload["tool_choice"] = "auto"

        url = f"{self.base_url}/chat/completions"
        full_text: list[str] = []
        tc_acc: dict[int, dict[str, Any]] = {}
        finish_reason = "stop"

        def _consume(resp: httpx.Response) -> Iterator[StreamChunk]:
            nonlocal finish_reason
            resp.raise_for_status()
            for raw_line in resp.iter_lines():
                if not raw_line or not raw_line.startswith("data:"):
                    continue
                data_str = raw_line[5:].strip()
                if data_str == "[DONE]":
                    break
                try:
                    ev = json.loads(data_str)
                except json.JSONDecodeError:
                    continue
                choices = ev.get("choices") or []
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                if choices[0].get("finish_reason"):
                    finish_reason = str(choices[0]["finish_reason"])
                txt = delta.get("content")
                if txt:
                    full_text.append(txt)
                    yield StreamChunk(text_delta=txt, done=False)
                for raw_tc in delta.get("tool_calls") or []:
                    idx = int(raw_tc.get("index", 0))
                    entry = tc_acc.setdefault(idx, {"id": "", "name": "", "arguments": []})
                    if raw_tc.get("id"):
                        entry["id"] = raw_tc["id"]
                    fn = raw_tc.get("function") or {}
                    if fn.get("name"):
                        entry["name"] = fn["name"]
                    if fn.get("arguments"):
                        entry["arguments"].append(fn["arguments"])

            tool_calls: list[ToolCall] = []
            for idx in sorted(tc_acc.keys()):
                entry = tc_acc[idx]
                raw_args = "".join(entry["arguments"]).strip()
                try:
                    args = json.loads(raw_args) if raw_args else {}
                except json.JSONDecodeError:
                    args = {}
                tool_calls.append(ToolCall(id=entry["id"], name=entry["name"], arguments=args))

            yield StreamChunk(
                text_delta="",
                done=True,
                response=LLMResponse(
                    content="".join(full_text).strip(),
                    tool_calls=tool_calls,
                    stop_reason=finish_reason,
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
