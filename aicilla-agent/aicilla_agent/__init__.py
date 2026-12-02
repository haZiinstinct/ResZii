"""AI-Cilla Agent package: MCP tool registry, Safety-Gated RescueAgent, MCP server, and CLI."""

from .agent import SYSTEM_PROMPT, AgentTurnResult, RescueAgent, ToolExecutionRecord
from .mcp_server import MCPToolServer
from .tools import RegisteredTool, ToolCategory, ToolDispatchOutcome, ToolRegistry

__all__ = [
    "SYSTEM_PROMPT",
    "AgentTurnResult",
    "MCPToolServer",
    "RegisteredTool",
    "RescueAgent",
    "ToolCategory",
    "ToolDispatchOutcome",
    "ToolExecutionRecord",
    "ToolRegistry",
]
