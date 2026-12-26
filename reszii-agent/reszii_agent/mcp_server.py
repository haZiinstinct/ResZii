"""Minimal JSON-RPC 2.0 stdio MCP server exposing ResZii's Read-Only & Safety-Gated tools."""

from __future__ import annotations

import json
import sys
from typing import Any

from reszii_core import ResZiiEngine

from .tools import ToolRegistry

# A plan created here lives in this server process: an MCP client has no way to approve it.
# That is intentional - approval needs a human at ResZii Studio or an interactive `reszii-cli` prompt.
_MCP_PLAN_NOTICE = (
    "Nur Vorschau: Dieser Plan (Pre-Flight-Ergebnis + Befehle) kann über MCP NICHT freigegeben oder ausgeführt "
    "werden. Zeige ihn dem Benutzer; ausführen kann er die Aktion mit Safety Gate in ResZii Studio oder selbst im "
    "Terminal über `reszii-cli` (interaktive [J/n]-Bestätigung)."
)


class MCPToolServer:
    """Stdio MCP server implementing `initialize`, `ping`, `tools/list`, and `tools/call`."""

    PROTOCOL_VERSION = "2024-11-05"

    def __init__(self, engine: ResZiiEngine | None = None) -> None:
        self.engine = engine or ResZiiEngine()
        self.registry = ToolRegistry(self.engine)

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def handle_request(self, request: Any) -> dict[str, Any] | None:
        if not isinstance(request, dict):
            return self._error(None, -32600, "Invalid Request")

        method = request.get("method", "")
        req_id = request.get("id")
        if "id" not in request:
            # JSON-RPC notifications (initialized, cancelled, ...) never get a response.
            return None

        try:
            result = self._dispatch(str(method), request.get("params"))
        except Exception as exc:  # a malformed request must not kill the server process
            return self._error(req_id, -32603, f"Interner Fehler: {type(exc).__name__}: {exc}")
        if result is None:
            return self._error(req_id, -32601, f"Methode nicht unterstützt: {method}")
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    def _dispatch(self, method: str, params: Any) -> dict[str, Any] | None:
        params = params if isinstance(params, dict) else {}

        if method == "initialize":
            return {
                "protocolVersion": self.PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "reszii-mcp", "version": "1.1.1"},
            }
        if method == "ping":
            return {}
        if method == "tools/list":
            return {"tools": self.registry.get_mcp_tools_list()}
        if method == "tools/call":
            arguments = params.get("arguments")
            outcome = self.registry.call_tool(
                str(params.get("name", "")),
                arguments if isinstance(arguments, dict) else {},
            )
            payload = outcome.payload
            if outcome.pending_plan is not None:
                payload = {**payload, "status": "preview_only", "message": _MCP_PLAN_NOTICE}
                self.engine.safety_gate.reject(outcome.pending_plan.plan_id)
            return {
                "content": [
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2, default=str)}
                ],
                "isError": "error" in payload,
            }
        return None

    def serve_stdio(self) -> int:
        for line in sys.stdin:
            stripped = line.strip()
            if not stripped:
                continue
            try:
                req = json.loads(stripped)
            except json.JSONDecodeError as exc:
                resp: dict[str, Any] | None = self._error(None, -32700, f"Parse error: {exc}")
            else:
                resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
        return 0


def main() -> int:
    return MCPToolServer().serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
