"""The optional LangGraph workflow runs the planner/tool loop with HITL."""

from __future__ import annotations

import pytest

pytest.importorskip("langgraph")

from agent_researcher.agent import ResearchAgent
from agent_researcher.langgraph_runtime import LangGraphWorkflow, pending_interrupt
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.security import SecurityPolicy
from agent_researcher.tools import CallableTool


class ToolThenFinal:
    def __init__(self, tool_name: str = "echo") -> None:
        self.tool_name = tool_name

    def decide(self, state):
        if not state.tool_results:
            return AgentAction("tool_call", self.tool_name, {"text": "hello"})
        return AgentAction("final", arguments={"content": "done"})


def make_registry(name: str = "echo") -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(
        CallableTool(
            name,
            "Test tool",
            {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
            lambda text: {"echo": text},
        )
    )
    return registry


def test_langgraph_workflow_runs_plan_tool_and_final():
    agent = ResearchAgent(ToolThenFinal(), make_registry())
    workflow = LangGraphWorkflow(agent)

    thread_id, result = workflow.start("say hello")

    assert thread_id
    assert result["status"] == "completed"
    assert result["answer"] == "done"
    assert result["tool_results"] == [{"echo": "hello"}]
    assert result["iteration"] == 2
    assert pending_interrupt(result) is None


def test_langgraph_workflow_interrupts_for_approval_and_resumes():
    agent = ResearchAgent(
        ToolThenFinal("save_note"),
        make_registry("save_note"),
        security_policy=SecurityPolicy(approval_required_tools={"save_note"}),
    )
    workflow = LangGraphWorkflow(agent)

    thread_id, result = workflow.start("save it")

    pending = pending_interrupt(result)
    assert pending is not None
    assert pending["tool"] == "save_note"
    assert pending["arguments"] == {"text": "hello"}
    assert result.get("tool_results", []) == []

    resumed = workflow.resume(thread_id, True)
    assert resumed["status"] == "completed"
    assert resumed["tool_results"] == [{"echo": "hello"}]


def test_langgraph_workflow_reject_ends_without_running_the_tool():
    agent = ResearchAgent(
        ToolThenFinal("save_note"),
        make_registry("save_note"),
        security_policy=SecurityPolicy(approval_required_tools={"save_note"}),
    )
    workflow = LangGraphWorkflow(agent)
    thread_id, result = workflow.start("save it")
    assert pending_interrupt(result) is not None

    rejected = workflow.resume(thread_id, False)

    assert rejected["status"] == "rejected"
    assert rejected.get("tool_results", []) == []
    assert "rejected" in rejected.get("error", "").lower()
