"""Optional LangGraph integration for the existing research agent.

The dependency remains optional so the deterministic local runtime and its
tests work in a minimal Python installation. Installing the extra dependency
enables the same agent to run behind a StateGraph boundary.
"""

from dataclasses import dataclass
from typing import Any, TypedDict


class LangGraphUnavailable(RuntimeError):
    """Raised when the optional LangGraph package is not installed."""


class AgentGraphState(TypedDict, total=False):
    task: str
    result: Any
    runtime: str


@dataclass(frozen=True)
class RuntimeComparison:
    """Record the decision between the local runtime and LangGraph."""

    custom_runtime: str = "Explicit Python loop with project-specific state"
    langgraph_runtime: str = "StateGraph with persistence and human-in-the-loop hooks"
    recommendation: str = (
        "Keep the custom loop as the zero-dependency fallback and use LangGraph "
        "for long-running or resumable deployments."
    )


def compare_runtimes() -> RuntimeComparison:
    """Return the architecture decision in a machine-readable form."""

    return RuntimeComparison()


def _load_langgraph() -> tuple[Any, Any, Any]:
    try:
        from langgraph.graph import END, START, StateGraph
    except ImportError as error:  # pragma: no cover - optional dependency
        raise LangGraphUnavailable(
            "LangGraph is optional. Install requirements-langgraph.txt to enable it."
        ) from error
    return StateGraph, START, END


def build_langgraph(agent: Any) -> Any:
    """Expose the existing agent loop behind a stable graph state boundary."""

    StateGraph, START, END = _load_langgraph()

    def run_agent(state: AgentGraphState) -> AgentGraphState:
        result = agent.run(state["task"])
        return {"result": result, "runtime": "langgraph"}

    graph = StateGraph(AgentGraphState)
    graph.add_node("research_agent", run_agent)
    graph.add_edge(START, "research_agent")
    graph.add_edge("research_agent", END)
    return graph.compile()


class AgentGraphRunner:
    """Invoke LangGraph when requested and fall back to the local runtime."""

    def __init__(self, agent: Any, *, prefer_langgraph: bool = True):
        self.agent = agent
        self.prefer_langgraph = prefer_langgraph
        self._graph: Any | None = None

    @property
    def using_langgraph(self) -> bool:
        return self._graph is not None

    def invoke(self, task: str) -> AgentGraphState:
        if self.prefer_langgraph:
            try:
                self._graph = self._graph or build_langgraph(self.agent)
            except LangGraphUnavailable:
                self._graph = None
        if self._graph is not None:
            return self._graph.invoke({"task": task})
        return {"task": task, "result": self.agent.run(task), "runtime": "custom"}
