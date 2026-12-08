import asyncio

import pytest

from agent_researcher.agent import ResearchAgent
from agent_researcher.async_runner import AsyncAgentRunner
from agent_researcher.memory import ResearchContextMemory
from agent_researcher.registry import ToolRegistry
from agent_researcher.researcher import Researcher
from agent_researcher.roles import ResearchTeam
from agent_researcher.schemas import AgentAction
from agent_researcher.workflow import Workflow, WorkflowStep
from agent_researcher.writer import Writer


class AddTool:
    name = "add"

    def run(self, value):
        return {"fact": f"value={value}", "url": "https://example.test/source"}


class SequenceLLM:
    def __init__(self, actions):
        self.actions = iter(actions)

    def decide(self, state):
        return next(self.actions)


def make_agent(actions, max_steps=4):
    registry = ToolRegistry()
    registry.register(AddTool())
    return ResearchAgent(SequenceLLM(actions), registry, max_steps=max_steps)


def test_agent_loop_writes_final_answer_and_memory():
    agent = make_agent([
        AgentAction("tool_call", "add", {"value": 3}),
        AgentAction("final", arguments={"content": "done"}),
    ])
    state = agent.run("test topic")
    assert state.status == "completed"
    assert state.final_answer == "done"
    assert state.iteration == 2
    assert state.memory.facts == [{"value": "value=3"}]
    assert state.memory.sources == [{"url": "https://example.test/source"}]
    assert state.memory.status["run_status"] == "completed"


def test_agent_loop_terminates_at_max_steps():
    action = AgentAction("tool_call", "add", {"value": 1})
    state = make_agent([action, action, action], max_steps=2).run("topic")
    assert state.status == "max_iterations"
    assert state.finished is True
    assert state.iteration == 2


def test_researcher_honors_dependencies_and_shares_memory():
    agent = make_agent([
        AgentAction("tool_call", "add", {"value": 1}),
        AgentAction("final", arguments={"content": "first"}),
        AgentAction("tool_call", "add", {"value": 2}),
        AgentAction("final", arguments={"content": "second"}),
    ])
    first = type("Task", (), {"task_id": "1", "description": "one", "dependencies": [], "completed": False})()
    second = type("Task", (), {"task_id": "2", "description": "two", "dependencies": ["1"], "completed": False})()
    researcher = Researcher(agent)
    results = researcher.execute_plan([second, first])
    assert [first.status, second.status] == ["completed", "completed"]
    assert len(results) == 2
    assert [fact["value"] for fact in researcher.memory.facts] == [
        "value=1",
        "value=2",
    ]


def test_researcher_does_not_mark_failed_agent_task_complete():
    class FailedAgent:
        def run(self, description, memory=None):
            return type("State", (), {"status": "failed"})()

    task = type("Task", (), {"task_id": "1", "description": "one", "dependencies": [], "completed": False})()
    with pytest.raises(RuntimeError, match="did not complete"):
        Researcher(FailedAgent()).execute_plan([task])
    assert task.status == "failed"
    assert task.completed is False


def test_team_runs_roles_in_order():
    class Planner:
        def create_plan(self, goal):
            return [goal]

    class Researcher:
        def execute_plan(self, plan):
            return ["evidence"]

    class Critic:
        def review(self, result):
            return "ok"

    result = ResearchTeam(Planner(), Researcher(), Critic(), Writer()).run("RAG")
    assert result["answer"] == "Research results for research task:\n1. evidence"
    assert result["critique"] == "ok"


def test_async_runner_reports_completion():
    async def scenario():
        runner = AsyncAgentRunner()
        runner.submit("job-1", lambda: asyncio.sleep(0, result=42))
        return await runner.wait("job-1")

    job = asyncio.run(scenario())
    assert job.status == "completed"
    assert job.result == 42


def test_workflow_resolves_dependencies():
    workflow = Workflow([
        WorkflowStep("source", lambda context: "raw"),
        WorkflowStep("answer", lambda context: context["source"] + " answer", ["source"]),
    ])
    assert workflow.run()["answer"] == "raw answer"
    assert workflow.statuses == {"source": "completed", "answer": "completed"}


def test_workflow_blocks_dependents_after_failure():
    workflow = Workflow([
        WorkflowStep("source", lambda context: 1 / 0),
        WorkflowStep("answer", lambda context: "unreachable", ["source"]),
        WorkflowStep("independent", lambda context: "ok"),
    ])
    assert workflow.run()["independent"] == "ok"
    assert workflow.statuses == {
        "source": "failed",
        "answer": "blocked",
        "independent": "completed",
    }


def test_memory_deduplicates_evidence():
    memory = ResearchContextMemory()
    memory.add_fact("same")
    memory.add_fact("same")
    assert memory.snapshot()["facts"] == [{"value": "same"}]
