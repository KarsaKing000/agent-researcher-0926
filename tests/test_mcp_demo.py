"""The MCP entry point exposes the same tools as the demo Agent."""

from __future__ import annotations

from agent_researcher.mcp_server import MCPClient, build_demo_server


def test_demo_mcp_server_exposes_the_runtime_tools(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("AGENT_KNOWLEDGE_DB", str(tmp_path / "mcp.sqlite3"))
    server = build_demo_server()
    client = MCPClient(server.handle)

    assert client.initialize()["serverInfo"]["name"] == "agent-researcher"
    names = {tool["name"] for tool in client.list_tools()}
    assert {
        "research_preview",
        "readiness_check",
        "knowledge_search",
        "knowledge_store",
    } <= names

    result = client.call_tool("research_preview", {"topic": "Declutter clothes"})
    assert result["summary"].startswith("A starter declutter outline")
