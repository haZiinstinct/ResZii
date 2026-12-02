"""Minimal JSON-RPC 2.0 stdio MCP server exposing AI-Cilla's Read-Only & Safety-Gated tools."""

from __future__ import annotations

import json
import sys
from typing import Any

from aicilla_core import AiCillaEngine

from .tools import ToolRegistry


class MCPToolServer:
    """Stdio MCP server implementing `initialize`, `tools/list`, and `tools/call`."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self, engine: AiCillaEngine | None = None) -> None:
        self.engine = engine or AiCillaEngine()
        self.registry = ToolRegistry(self.engine)

    def handle_request(self, request: dict[str, Any]) -> dict[str, Any] | None:
        method = request.get("method", "")
        req_id = request.get("id")
        params = request.get("params") or {}

        if method == "notifications/initialized":
            return None

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": self.PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "ai-cilla-mcp", "version": "1.0.0"},
                },
            }

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": self.registry.get_mcp_tools_list()},
            }

        if method == "tools/call":
            name = str(params.get("name", ""))
            arguments = dict(params.get("arguments") or {})
            outcome = self.registry.call_tool(name, arguments)
            is_error = "error" in outcome.payload
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {
                            "type": "text",
                            "text": json.dumps(outcome.payload, ensure_ascii=False, indent=2, default=str),
                        }
                    ],
                    "isError": is_error,
                },
            }

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Methode nicht unterstützt: {method}"},
        }

    def serve_stdio(self) -> int:
        for line in sys.stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                req = json.loads(stripped)
            except json.JSONDecodeError as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err_resp) + "\n")
                sys.stdout.flush()
                continue

            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return 0


def main() -> int:
    return MCPToolServer().serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
