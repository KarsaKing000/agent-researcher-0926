import json
from pathlib import Path

from agent_researcher.agent import ResearchAgent
from agent_researcher.langgraph_runtime import AgentGraphRunner, compare_runtimes
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction


ROOT = Path(__file__).resolve().parents[1]


class FinalLLM:
    def decide(self, state):
        return AgentAction("final", arguments={"content": "local result"})


def test_graph_runner_falls_back_without_optional_dependency():
    runner = AgentGraphRunner(
        ResearchAgent(FinalLLM(), ToolRegistry()), prefer_langgraph=False
    )

    state = runner.invoke("T59")

    assert runner.using_langgraph is False
    assert state["runtime"] == "custom"
    assert state["result"].final_answer == "local result"


def test_graph_runner_default_mode_is_available_without_callers_changing():
    state = AgentGraphRunner(ResearchAgent(FinalLLM(), ToolRegistry())).invoke("T59")

    assert state["runtime"] in {"custom", "langgraph"}
    assert state["result"].final_answer == "local result"


def test_runtime_comparison_documents_migration_boundary():
    comparison = compare_runtimes()

    assert "StateGraph" in comparison.langgraph_runtime
    assert "fallback" in comparison.recommendation


def test_evaluation_dataset_and_deployment_assets_are_present():
    cases = json.loads((ROOT / "evaluation" / "cases.json").read_text(encoding="utf-8"))

    assert len(cases) == 3
    assert (ROOT / "typescript_agent" / "Dockerfile").is_file()
    assert (ROOT / "docker-compose.yml").is_file()
    assert (ROOT / "deploy" / "render.yaml").is_file()
    assert "healthCheckPath: /health" in (ROOT / "deploy" / "render.yaml").read_text()
