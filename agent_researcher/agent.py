import asyncio
import time
from typing import Any

from agent_researcher.schemas import AgentAction
from agent_researcher.state import AgentState
from agent_researcher.writer import Writer


class ResearchAgent:
    """Run LLM decisions and tool calls until a terminal condition is met."""

    def __init__(
        self,
        llm,
        registry,
        critic=None,
        fact_checker=None,
        writer: Writer | None = None,
        max_steps: int = 8,
        tracer=None,
    ):
        if max_steps < 1:
            raise ValueError("max_steps must be at least 1")
        self.llm = llm
        self.registry = registry
        self.critic = critic
        self.fact_checker = fact_checker
        self.writer = writer or Writer()
        self.max_steps = max_steps
        self.tracer = tracer

    def execute_action(self, action: AgentAction) -> Any:
        if action.action_type != "tool_call":
            return None
        tool = self.registry.get(action.tool_name)
        if tool is None:
            raise ValueError(f"Unknown tool: {action.tool_name}")
        if hasattr(self.registry, "call"):
            return self.registry.call(action.tool_name, action.arguments)
        return tool.run(**action.arguments)

    def review_result(self, result: Any) -> dict[str, Any]:
        critique = self.critic.review(result) if self.critic else None
        facts = self.fact_checker.check(result) if self.fact_checker else None
        return {"critique": critique, "facts": facts}

    def run_once(self, state: AgentState) -> AgentState:
        """Advance one LLM decision and record all resulting state changes."""
        if state.finished:
            return state

        state.status = "running"
        decision_started = time.time()
        action = self.llm.decide(state)
        if self.tracer:
            self.tracer.record(
                "llm",
                "decide",
                started_at=decision_started,
                duration_ms=(time.time() - decision_started) * 1000,
                input_value=state.messages,
                output_value=action,
            )
        if not isinstance(action, AgentAction):
            raise TypeError("LLM decide() must return AgentAction")
        state.last_action = action
        state.iteration += 1
        state.add_message("assistant", action)

        if action.action_type in {"final", "stop"}:
            answer = action.content or self.writer.write(state)
            status = "completed" if action.action_type == "final" else "stopped"
            state.stop(status, answer)
            return state

        try:
            tool_started = time.time()
            result = self.execute_action(action)
            if self.tracer:
                self.tracer.record(
                    "tool",
                    action.tool_name or "unknown",
                    started_at=tool_started,
                    duration_ms=(time.time() - tool_started) * 1000,
                    attributes={"iteration": state.iteration},
                    input_value=action.arguments,
                    output_value=result,
                )
        except Exception as error:
            state.errors.append(str(error))
            state.add_message("tool", {"error": str(error)})
            state.stop("failed")
            return state

        state.tool_results.append(result)
        state.memory.absorb(result)
        state.add_message("tool", result)
        state.reviews.append(self.review_result(result))
        return state

    def run(
        self,
        task: str | Any,
        *,
        max_steps: int | None = None,
        memory=None,
    ) -> AgentState:
        """Run to completion or stop at the configured iteration limit."""
        limit = self.max_steps if max_steps is None else max_steps
        if limit < 1:
            raise ValueError("max_steps must be at least 1")
        state = AgentState(
            task=str(getattr(task, "description", task)),
            max_iterations=limit,
        )
        if memory is not None:
            state.memory = memory
        state.memory.update_status(current_task=state.task, run_status="running")
        while not state.finished and state.iteration < state.max_iterations:
            self.run_once(state)
        if not state.finished:
            state.stop("max_iterations", self.writer.write(state))
        state.memory.update_status(
            current_task=None,
            last_task=state.task,
            run_status=state.status,
        )
        return state

    def run_task(self, task: str | Any) -> list[Any]:
        """Keep the original API available for callers from earlier tasks."""
        return self.run(task).tool_results

    async def run_async(
        self,
        task: str | Any,
        *,
        max_steps: int | None = None,
        memory=None,
    ) -> AgentState:
        """Run the synchronous provider and tools without blocking the event loop."""
        return await asyncio.to_thread(
            self.run, task, max_steps=max_steps, memory=memory
        )
