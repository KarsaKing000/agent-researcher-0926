import io

import pytest

from agent_researcher.agent import ResearchAgent
from agent_researcher.evaluation import AgentEvaluator, EvaluationCase
from agent_researcher.mcp_server import MCPClient, MCPServer
from agent_researcher.observability import TraceRecorder, estimate_tokens
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.tools import CallableTool


class SequenceLLM:
    def __init__(self, actions):
        self.actions = iter(actions)

    def decide(self, state):
        return next(self.actions)


def make_agent(tracer=None):
    registry = ToolRegistry()
    registry.register(
        CallableTool(
            "lookup",
            "Return a known fact.",
            {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
            },
            lambda topic: {"fact": f"{topic} is useful"},
        )
    )
    llm = SequenceLLM([
        AgentAction("tool_call", "lookup", {"topic": "RAG"}),
        AgentAction("final", arguments={"content": "RAG is useful"}),
    ])
    return ResearchAgent(llm, registry, tracer=tracer)


def test_registry_discovers_validates_and_calls_tools():
    registry = ToolRegistry()
    tool = CallableTool(
        "echo",
        "Echo text",
        {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
        lambda text: {"text": text},
        tags=["utility"],
    )
    assert registry.register_many([tool]) == ["echo"]
    assert registry.describe()[0]["name"] == "echo"
    assert registry.discover("echo", tags=["utility"]) == [tool]
    assert registry.call("echo", {"text": "ok"}) == {"text": "ok"}
    with pytest.raises(ValueError, match="Missing required"):
        registry.call("echo", {})
    assert registry.unregister("echo") is tool


def test_evaluator_reports_pass_rate():
    report = AgentEvaluator(lambda: make_agent()).evaluate([
        EvaluationCase("case-1", "RAG", ("useful",), ("RAG is useful",)),
        EvaluationCase("case-2", "RAG", ("missing",)),
    ])
    assert report.total == 2
    assert report.passed == 1
    assert report.pass_rate == 0.5
    assert report.as_dict()["results"][1]["missing_answer_terms"] == ["missing"]
    assert report.results[0].quality_score == 1.0
    with pytest.raises(AssertionError, match="regressed"):
        report.assert_no_regression(type("Baseline", (), {"pass_rate": 1.0})())


def test_trace_recorder_captures_llm_and_tool_events():
    tracer = TraceRecorder()
    state = make_agent(tracer).run("RAG")
    assert state.status == "completed"
    assert [event.kind for event in tracer.events] == ["llm", "tool", "llm"]
    assert tracer.total_input_tokens > 0
    assert tracer.total_output_tokens > 0
    assert estimate_tokens("") == 0


def test_mcp_server_and_client_share_registry():
    registry = ToolRegistry()
    registry.register(
        CallableTool(
            "echo",
            "Echo text",
            {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
            lambda text: {"text": text},
        )
    )
    server = MCPServer(registry)
    client = MCPClient(server.handle)
    assert client.initialize()["serverInfo"]["name"] == "agent-researcher"
    assert client.request("server/discover")["name"] == "agent-researcher"
    assert client.list_tools()[0]["name"] == "echo"
    assert client.call_tool("echo", {"text": "hello"}) == {"text": "hello"}


def test_mcp_stdio_transport_is_newline_delimited_json():
    registry = ToolRegistry()
    registry.register(CallableTool("ping_tool", "Ping", {"type": "object"}, lambda: {"ok": True}))
    server = MCPServer(registry)
    incoming = io.StringIO('{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n')
    outgoing = io.StringIO()
    server.serve_stdio(incoming, outgoing)
    assert '"tools"' in outgoing.getvalue()
