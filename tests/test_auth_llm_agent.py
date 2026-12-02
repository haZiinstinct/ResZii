"""Tests for aicilla-auth, aicilla-llm (Claude Account CLI & Anthropic API), RescueAgent, and MCP server."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import httpx
import pytest
from aicilla_agent import MCPToolServer, RescueAgent
from aicilla_auth import AuthProfile, AuthStore, ClaudeOAuthFlow
from aicilla_core import AiCillaEngine
from aicilla_llm import (
    AnthropicProvider,
    ChatMessage,
    ClaudeCLIProvider,
    LLMProvider,
    LLMResponse,
    ToolCall,
    ToolDefinition,
    create_provider_from_profile,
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

    # Claude Account CLI mode (no API key needed)
    cli_prof = AuthProfile(provider="claude_cli", auth_mode="claude_account", model="sonnet")
    store.save(cli_prof)
    loaded_cli = store.load(include_env=False)
    assert loaded_cli.is_configured is True
    assert loaded_cli.provider == "claude_cli"
    assert isinstance(create_provider_from_profile(loaded_cli), ClaudeCLIProvider)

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


def test_claude_cli_provider_structured_tools_and_auth_error() -> None:
    captured_cmd: list[str] = []

    def ok_runner(cmd, **kwargs) -> subprocess.CompletedProcess[str]:
        nonlocal captured_cmd
        captured_cmd = list(cmd)
        payload = {
            "type": "result",
            "is_error": False,
            "structured_output": {
                "reply": "Ich prüfe zuerst die SMART-Werte.",
                "tool_calls": [{"name": "check_health", "arguments": {"device": "/dev/sda"}}],
            },
        }
        return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), "")

    prov = ClaudeCLIProvider(model="sonnet", binary="/usr/local/bin/claude", runner=ok_runner)
    resp = prov.complete(
        [ChatMessage(role="system", content="ResZii"), ChatMessage(role="user", content="SMART check")],
        tools=[ToolDefinition(name="check_health", description="SMART check")],
    )
    assert "--tools" in captured_cmd
    assert "--strict-mcp-config" in captured_cmd
    assert "--json-schema" in captured_cmd
    assert resp.content == "Ich prüfe zuerst die SMART-Werte."
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].name == "check_health"
    assert resp.tool_calls[0].arguments == {"device": "/dev/sda"}

    def unauth_runner(cmd, **kwargs) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, "", "Error: Not logged in. Please run claude auth login.")

    prov_unauth = ClaudeCLIProvider(model="sonnet", binary="/usr/local/bin/claude", runner=unauth_runner)
    with pytest.raises(RuntimeError, match="claude auth login"):
        prov_unauth.complete([ChatMessage(role="user", content="Hallo")])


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
