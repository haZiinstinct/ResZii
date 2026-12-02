"""Tests for aicilla-auth, aicilla-llm (Anthropic & OpenAI-compat), RescueAgent, and MCP server."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
from aicilla_agent import MCPToolServer, RescueAgent
from aicilla_auth import AuthProfile, AuthStore, ClaudeOAuthFlow
from aicilla_core import AiCillaEngine
from aicilla_llm import (
    AnthropicProvider,
    ChatMessage,
    LLMProvider,
    LLMResponse,
    OpenAICompatibleProvider,
    ToolCall,
    ToolDefinition,
)

from tests.test_engines_mocked import FakeExecutor


def test_auth_store_encrypted_roundtrip_and_oauth_pkce(tmp_path: Path) -> None:
    store = AuthStore(config_dir=tmp_path)
    profile = AuthProfile(
        provider="anthropic",
        auth_mode="api_key",
        api_key="sk-ant-test-1234567890",
        model="claude-sonnet-4-5",
    )
    store.save(profile)

    # Verify file on disk does NOT contain plaintext API key
    raw_bytes = (tmp_path / AuthStore.DATA_FILENAME).read_bytes()
    assert b"sk-ant-test-1234567890" not in raw_bytes

    loaded = store.load(include_env=False)
    assert loaded.provider == "anthropic"
    assert loaded.api_key == "sk-ant-test-1234567890"
    assert loaded.masked_secret() == "sk-ant...7890"

    # Verify PKCE OAuth URL generation
    flow = ClaudeOAuthFlow()
    url = flow.build_authorize_url()
    assert "code_challenge_method=S256" in url
    assert f"state={flow.state}" in url


def test_anthropic_provider_api_key_and_oauth_mock_transport() -> None:
    captured_headers: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal captured_headers
        captured_headers = dict(request.headers)
        body = json.loads(request.content.decode("utf-8"))
        assert body["model"] == "claude-sonnet-4-5"
        assert "tools" in body
        return httpx.Response(
            200,
            json={
                "model": "claude-sonnet-4-5",
                "stop_reason": "tool_use",
                "content": [
                    {"type": "text", "text": "Prüfe Laufwerke..."},
                    {"type": "tool_use", "id": "tu_1", "name": "inspect_storage", "input": {}},
                ],
                "usage": {"input_tokens": 50, "output_tokens": 25},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    prov = AnthropicProvider(oauth_access_token="oauth-tok-xyz", client=client)
    resp = prov.complete(
        [ChatMessage(role="system", content="Sys"), ChatMessage(role="user", content="Zeige Disks")],
        tools=[ToolDefinition(name="inspect_storage", description="Read disks")],
    )
    assert captured_headers.get("authorization") == "Bearer oauth-tok-xyz"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "inspect_storage"


def test_openai_compatible_provider_mock_transport() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={
                "model": "anthropic/claude-sonnet-4.5",
                "choices": [
                    {
                        "finish_reason": "tool_calls",
                        "message": {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "check_health",
                                        "arguments": '{"device": "/dev/sda"}',
                                    },
                                }
                            ],
                        },
                    }
                ],
                "usage": {"prompt_tokens": 40, "completion_tokens": 15},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    prov = OpenAICompatibleProvider(
        api_key="or-key",
        base_url="https://openrouter.ai/api/v1",
        model="anthropic/claude-sonnet-4.5",
        client=client,
    )
    resp = prov.complete([ChatMessage(role="user", content="SMART check")])
    assert resp.tool_calls[0].name == "check_health"
    assert resp.tool_calls[0].arguments == {"device": "/dev/sda"}


class ScriptedProvider(LLMProvider):
    """Deterministic multi-turn mock LLM exercising Read-Only auto-call + Safety-Gated Write proposal."""

    provider_name = "scripted-mock"

    def __init__(self, responses: list[LLMResponse]) -> None:
        super().__init__(model="mock-claude")
        self._responses = list(responses)

    def complete(self, messages, *, tools=None, temperature=0.1, max_tokens=2048) -> LLMResponse:
        return self._responses.pop(0)


def test_rescue_agent_auto_readonly_and_safety_gate_pause(tmp_path: Path) -> None:
    src = tmp_path / "home"
    src.mkdir()
    dst = tmp_path / "nas"
    dst.mkdir()

    fx = FakeExecutor()
    engine = AiCillaEngine(executor=fx)

    scripted = ScriptedProvider(
        [
            # Round 1: Read-Only storage inspection
            LLMResponse(
                content="Ich prüfe zuerst die Laufwerke.",
                tool_calls=[ToolCall(id="t1", name="inspect_storage", arguments={})],
            ),
            # Round 2: Write action -> MUST pause in Safety Gate and NOT run rsync yet!
            LLMResponse(
                content="Ich bereite den rsync-Backup-Plan vor.",
                tool_calls=[
                    ToolCall(
                        id="t2",
                        name="run_rsync_backup",
                        arguments={"source": str(src), "destination": str(dst), "incremental_snapshot": True},
                    )
                ],
            ),
            # Round 3: Final explanation to user
            LLMResponse(
                content="Pre-Flight erfolgreich. Bitte bestätige den Backup-Plan im Safety Gate."
            ),
        ]
    )

    agent = RescueAgent(engine, scripted)
    turn = agent.chat("Prüfe Laufwerke und sichere /home per rsync auf das NAS.")

    assert len(turn.tool_records) == 2
    assert turn.tool_records[0].category == "read_only"
    assert turn.tool_records[1].category == "write_action"
    assert len(turn.pending_plans) == 1
    assert len(turn.executed_jobs) == 0

    # Confirm actual streaming rsync was NOT executed before approval
    assert not any(c[0] == "rsync" and "--dry-run" not in c for c in fx.recorded)

    # Now user clicks "Approve"
    plan_id = turn.pending_plans[0].plan_id
    job = agent.approve_and_execute(plan_id)
    assert job.success is True
    assert any(c[0] == "rsync" and "--dry-run" not in c for c in fx.recorded)


def test_mcp_server_jsonrpc_protocol() -> None:
    engine = AiCillaEngine(executor=FakeExecutor())
    server = MCPToolServer(engine)

    init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["serverInfo"]["name"] == "ai-cilla-mcp"

    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = {t["name"] for t in list_resp["result"]["tools"]}
    for required in (
        "inspect_storage",
        "check_health",
        "inspect_boot",
        "run_rsync_backup",
        "run_clonezilla_job",
        "repair_bootloader",
        "manage_partitions",
        "recover_data",
        "mount_targets",
    ):
        assert required in names

    call_resp = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "inspect_storage", "arguments": {}},
        }
    )
    assert call_resp["result"]["isError"] is False
    parsed = json.loads(call_resp["result"]["content"][0]["text"])
    assert parsed["devices"][0]["device"] == "/dev/sda"
