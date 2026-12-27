"""A small MCP-style JSON-RPC server backed by ToolRegistry.

The transport is newline-delimited JSON on stdin/stdout. Keeping protocol
handling separate from transport makes the server easy to test in memory.
"""

import json
import sys
from typing import Any, Callable


class MCPServer:
    """Expose registered tools through the core MCP JSON-RPC methods."""

    protocol_version = "2025-06-18"

    def __init__(self, registry, name: str = "agent-researcher"):
        self.registry = registry
        self.name = name

    def handle(self, request: dict[str, Any]) -> dict[str, Any] | None:
        """Handle one request; return None for JSON-RPC notifications."""
        request_id = request.get("id")
        if request.get("jsonrpc") != "2.0" or "method" not in request:
            return self._error(request_id, -32600, "Invalid Request")

        method = request["method"]
        params = request.get("params") or {}
        try:
            if method == "initialize":
                result = {
                    "protocolVersion": params.get("protocolVersion", self.protocol_version),
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": self.name, "version": "0.1.0"},
                }
            elif method == "server/discover":
                result = {
                    "name": self.name,
                    "version": "0.1.0",
                    "capabilities": {"tools": {}},
                    "protocolVersions": [self.protocol_version],
                }
            elif method == "notifications/initialized":
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.registry.describe()}
            elif method == "tools/call":
                result = self._call_tool(params)
            else:
                return self._error(request_id, -32601, f"Method not found: {method}")
        except (KeyError, TypeError, ValueError) as error:
            return self._error(request_id, -32602, str(error))
        except Exception as error:
            return self._error(request_id, -32000, f"Tool execution failed: {error}")

        if "id" not in request:
            return None
        return {"jsonrpc": "2.0", "id": request_id, "result": result}

    def _call_tool(self, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("tools/call requires a string name")
        result = self.registry.call(name, params.get("arguments", {}))
        return {
            "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}],
            "structuredContent": result,
            "isError": False,
        }

    @staticmethod
    def _error(request_id, code: int, message: str) -> dict[str, Any]:
        return {
            "jsonrpc": "2.0",
            "id": request_id,
            "error": {"code": code, "message": message},
        }

    def serve_stdio(self, input_stream=None, output_stream=None) -> None:
        """Serve newline-delimited JSON without writing logs to stdout."""
        input_stream = input_stream or sys.stdin
        output_stream = output_stream or sys.stdout
        for line in input_stream:
            if not line.strip():
                continue
            response = self.handle(json.loads(line))
            if response is not None:
                output_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
                output_stream.flush()


class MCPClient:
    """Minimal client for an in-process or stdio-like JSON-RPC transport."""

    def __init__(self, transport: Callable[[dict[str, Any]], dict[str, Any] | None]):
        self.transport = transport
        self._next_id = 1

    def request(self, method: str, params: dict[str, Any] | None = None) -> Any:
        request = {
            "jsonrpc": "2.0",
            "id": self._next_id,
            "method": method,
            "params": params or {},
        }
        self._next_id += 1
        response = self.transport(request)
        if response is None:
            raise RuntimeError(f"MCP server returned no response for {method}")
        if "error" in response:
            error = response["error"]
            raise RuntimeError(f"MCP error {error.get('code')}: {error.get('message')}")
        return response.get("result")

    def initialize(self) -> dict[str, Any]:
        return self.request("initialize", {"protocolVersion": "2025-06-18"})

    def list_tools(self) -> list[dict[str, Any]]:
        return self.request("tools/list")["tools"]

    def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        result = self.request(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
        )
        if result.get("isError"):
            raise RuntimeError(result.get("content", "MCP tool failed"))
        return result.get("structuredContent", {})


def build_demo_server(name: str = "agent-researcher") -> MCPServer:
    """Expose the four CLI demo tools over MCP stdio."""
    from agent_researcher.cli import demo_tools, open_knowledge
    from agent_researcher.registry import ToolRegistry

    memory, pipeline = open_knowledge()
    registry = ToolRegistry()
    registry.register_many(demo_tools(pipeline=pipeline, memory=memory))
    return MCPServer(registry, name=name)


if __name__ == "__main__":
    build_demo_server().serve_stdio()
