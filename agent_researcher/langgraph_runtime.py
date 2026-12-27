"""Optional LangGraph integration for the existing research agent.

The dependency remains optional so the deterministic local runtime and its
tests work in a minimal Python installation. Installing the extra dependency
enables the same agent to run behind a StateGraph boundary.
"""

from dataclasses import dataclass
from typing import Any, TypedDict

from agent_researcher.schemas import AgentAction
from agent_researcher.security import redact_sensitive
from agent_researcher.state import AgentState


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

class WorkflowState(TypedDict, total=False):
    """Serializable state for the optional LangGraph plan/tool workflow."""

    task: str
    iteration: int
    max_iterations: int
    tool_results: list[Any]
    action: dict[str, Any] | None
    status: str
    answer: str
    error: str


def _load_workflow_api() -> tuple[Any, ...]:
    try:
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import Command, interrupt
    except ImportError as error:  # pragma: no cover - optional dependency
        raise LangGraphUnavailable(
            "LangGraph is optional. Install requirements-langgraph.txt to enable it."
        ) from error
    return StateGraph, START, END, Command, interrupt


def build_workflow(agent: Any, *, checkpointer: Any | None = None) -> Any:
    """Build a StateGraph loop with an approval interrupt and a checkpointer.

    The graph has two nodes: ``plan`` asks the same planner for one action and
    ``tool`` executes a tool call. A conditional edge loops back until the
    planner answers, a tool fails, the human rejects, or the step limit is
    reached. Sensitive tools pause the graph with ``interrupt()`` and resume
    through ``Command(resume=...)``.
    """
    StateGraph, START, END, _Command, interrupt = _load_workflow_api()
    if checkpointer is None:
        try:
            from langgraph.checkpoint.memory import InMemorySaver
        except ImportError as error:  # pragma: no cover - optional dependency
            raise LangGraphUnavailable(
                "LangGraph is optional. Install requirements-langgraph.txt to enable it."
            ) from error
        checkpointer = InMemorySaver()

    def view(state: WorkflowState) -> AgentState:
        return AgentState(
            task=state.get("task", ""),
            iteration=int(state.get("iteration", 0)),
            max_iterations=int(state.get("max_iterations", agent.max_steps)),
            tool_results=list(state.get("tool_results", [])),
        )

    def plan_node(state: WorkflowState) -> dict[str, Any]:
        iteration = int(state.get("iteration", 0))
        if iteration >= int(state.get("max_iterations", agent.max_steps)):
            return {
                "status": "max_iterations",
                "answer": "Reached the maximum number of iterations.",
                "action": None,
            }
        action = agent.llm.decide(view(state))
        if not isinstance(action, AgentAction):
            raise TypeError("LLM decide() must return AgentAction")
        iteration += 1
        if action.action_type in {"final", "stop"}:
            answer = action.content or agent.writer.write(view(state))
            return {
                "iteration": iteration,
                "action": None,
                "status": "completed" if action.action_type == "final" else "stopped",
                "answer": answer,
            }
        return {
            "iteration": iteration,
            "action": {"name": action.tool_name, "arguments": action.arguments},
            "status": "running",
        }

    def tool_node(state: WorkflowState) -> dict[str, Any]:
        action = state.get("action") or {}
        name = str(action.get("name") or "")
        arguments = action.get("arguments") or {}
        tool = agent.registry.get(name)
        if not name or tool is None:
            return {"status": "failed", "error": f"Unknown tool: {name}", "action": None}
        try:
            agent.security_policy.check(name)
        except Exception as error:
            return {
                "status": "failed",
                "error": str(redact_sensitive(str(error))),
                "action": None,
            }
        if agent.security_policy.requires_approval(name, tool):
            decision = interrupt({"tool": name, "arguments": arguments})
            if not decision:
                return {
                    "status": "rejected",
                    "error": f"Human rejected tool call: {name}",
                    "action": None,
                }
        try:
            if hasattr(agent.registry, "call"):
                result = agent.registry.call(name, arguments)
            else:
                result = tool.run(**arguments)
        except Exception as error:
            return {
                "status": "failed",
                "error": str(redact_sensitive(str(error))),
                "action": None,
            }
        results = list(state.get("tool_results", []))
        results.append(redact_sensitive(result))
        return {"tool_results": results, "action": None, "status": "running"}

    terminal = {"completed", "stopped", "failed", "rejected", "max_iterations"}

    def after_plan(state: WorkflowState) -> str:
        if state.get("status") in terminal:
            return "end"
        action = state.get("action")
        return "tool" if action and action.get("name") else "end"

    def after_tool(state: WorkflowState) -> str:
        if state.get("status") in {"failed", "rejected"}:
            return "end"
        return "plan"

    builder = StateGraph(WorkflowState)
    builder.add_node("plan", plan_node)
    builder.add_node("tool", tool_node)
    builder.add_edge(START, "plan")
    builder.add_conditional_edges("plan", after_plan, {"tool": "tool", "end": END})
    builder.add_conditional_edges("tool", after_tool, {"plan": "plan", "end": END})
    return builder.compile(checkpointer=checkpointer)


def pending_interrupt(result: dict[str, Any]) -> Any:
    """Return the first interrupt payload from a graph invocation result."""
    if not isinstance(result, dict):
        return None
    interrupts = result.get("__interrupt__")
    if not interrupts:
        return None
    first = interrupts[0] if isinstance(interrupts, (list, tuple)) else interrupts
    return getattr(first, "value", first)


class LangGraphWorkflow:
    """Run the plan/tool loop as a StateGraph with thread checkpoints."""

    def __init__(self, agent: Any, *, checkpointer: Any | None = None) -> None:
        _StateGraph, _START, _END, Command, _interrupt = _load_workflow_api()
        self.agent = agent
        self._command = Command
        self._graph = build_workflow(agent, checkpointer=checkpointer)

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def start(
        self,
        task: str,
        *,
        thread_id: str | None = None,
        max_steps: int | None = None,
    ) -> tuple[str, dict[str, Any]]:
        import uuid

        graph_thread = thread_id or uuid.uuid4().hex[:12]
        initial: WorkflowState = {
            "task": str(task),
            "iteration": 0,
            "max_iterations": int(max_steps or self.agent.max_steps),
            "tool_results": [],
            "action": None,
            "status": "running",
            "answer": "",
            "error": "",
        }
        result = self._graph.invoke(initial, config=self._config(graph_thread))
        return graph_thread, result

    def resume(self, thread_id: str, approved: bool) -> dict[str, Any]:
        return self._graph.invoke(
            self._command(resume=bool(approved)), config=self._config(thread_id)
        )

    def get_state(self, thread_id: str) -> dict[str, Any]:
        return dict(self._graph.get_state(self._config(thread_id)).values)


def main() -> int:
    """Run the deterministic example through the optional LangGraph workflow."""
    import argparse
    import json
    import sys

    parser = argparse.ArgumentParser(
        description="Run the declutter example through the optional LangGraph workflow."
    )
    parser.add_argument("--task", required=True)
    parser.add_argument("--max-steps", type=int, default=8)
    args = parser.parse_args()

    try:
        from agent_researcher.agent import ResearchAgent
        from agent_researcher.cli import OutlinePlanner, demo_tools, open_knowledge
        from agent_researcher.registry import ToolRegistry

        memory, pipeline = open_knowledge()
        registry = ToolRegistry()
        registry.register_many(demo_tools(pipeline, memory))
        agent = ResearchAgent(OutlinePlanner(), registry, max_steps=args.max_steps)
        workflow = LangGraphWorkflow(agent)
    except LangGraphUnavailable as error:
        print(str(error), file=sys.stderr)
        return 2

    thread_id, result = workflow.start(args.task)
    while True:
        pending = pending_interrupt(result)
        if pending is None:
            break
        print(
            json.dumps(
                {
                    "type": "approval.required",
                    "threadId": thread_id,
                    "tool": pending.get("tool"),
                    "arguments": pending.get("arguments"),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        decision = sys.stdin.readline().strip().lower()
        result = workflow.resume(thread_id, decision in {"approve", "approved", "y", "yes"})
    print(
        json.dumps(
            {
                "type": "run." + str(result.get("status", "unknown")),
                "iterations": result.get("iteration"),
                "answer": result.get("answer", ""),
                "error": result.get("error", ""),
                "threadId": thread_id,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
