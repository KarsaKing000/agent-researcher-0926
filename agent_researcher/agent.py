import asyncio
import time
from typing import Any

from agent_researcher.schemas import AgentAction
from agent_researcher.security import (
    SecurityPolicy,
    mark_untrusted_tool_output,
    redact_sensitive,
)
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
        security_policy: SecurityPolicy | None = None,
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
        self.security_policy = security_policy or SecurityPolicy()
        self._pending_actions: dict[int, AgentAction] = {}

    def execute_action(self, action: AgentAction, *, approved: bool = False) -> Any:
        if action.action_type != "tool_call":
            return None
        self.security_policy.check(action.tool_name)
        tool = self.registry.get(action.tool_name)
        if tool is None:
            raise ValueError(f"Unknown tool: {action.tool_name}")
        if self.security_policy.requires_approval(action.tool_name, tool) and not approved:
            raise PermissionError(f"Human approval is required for tool: {action.tool_name}")
        if hasattr(self.registry, "call"):
            return self.registry.call(action.tool_name, action.arguments)
        return tool.run(**action.arguments)

    def review_result(self, result: Any) -> dict[str, Any]:
        critique = self.critic.review(result) if self.critic else None
        facts = self.fact_checker.check(result) if self.fact_checker else None
        return {"critique": critique, "facts": facts}

    def run_once(self, state: AgentState) -> AgentState:
        """Advance one LLM decision and record all resulting state changes."""
        if state.finished or state.status == "awaiting_approval":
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
                input_value=redact_sensitive(state.messages),
                output_value=redact_sensitive(action),
            )
        if not isinstance(action, AgentAction):
            raise TypeError("LLM decide() must return AgentAction")
        state.last_action = redact_sensitive(action)
        state.iteration += 1
        state.add_message("assistant", redact_sensitive(action))

        if action.action_type in {"final", "stop"}:
            answer = action.content or self.writer.write(state)
            status = "completed" if action.action_type == "final" else "stopped"
            state.stop(status, answer)
            return state

        self._execute_tool_action(state, action)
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
        return self._drive(state)

    def approve_pending(self, state: AgentState, *, approved: bool) -> AgentState:
        """Resume a paused run after a human approves or rejects its pending tool call."""
        pending = state.pending_approval
        if state.status != "awaiting_approval" or pending is None:
            raise ValueError("Agent state has no pending approval")
        action = self._pending_actions.pop(id(state), None)
        if action is None:
            raise ValueError("Pending tool action is no longer available")

        state.pending_approval = None
        tool_name = action.tool_name or "unknown"
        if not approved:
            message = f"Human rejected tool call: {tool_name}"
            state.errors.append(message)
            state.add_message("human", {"approval": "rejected", "tool": tool_name})
            state.stop("rejected")
            state.memory.update_status(
                current_task=None, last_task=state.task, run_status=state.status
            )
            return state

        state.status = "running"
        state.memory.update_status(current_task=state.task, run_status="running")
        state.add_message("human", {"approval": "approved", "tool": tool_name})
        self._execute_tool_action(state, action, approved=True)
        return self._drive(state)

    def _execute_tool_action(
        self, state: AgentState, action: AgentAction, *, approved: bool = False
    ) -> None:
        tool_name = action.tool_name or "unknown"
        tool = self.registry.get(tool_name)
        try:
            self.security_policy.check(tool_name)
            if self.security_policy.requires_approval(tool_name, tool) and not approved:
                self._pending_actions[id(state)] = action
                state.pending_approval = {
                    "tool_name": tool_name,
                    "arguments": redact_sensitive(action.arguments),
                    "iteration": state.iteration,
                }
                state.status = "awaiting_approval"
                return

            tool_started = time.time()
            result = self.execute_action(action, approved=approved)
            safe_result = redact_sensitive(result)
            if self.tracer:
                self.tracer.record(
                    "tool",
                    tool_name,
                    started_at=tool_started,
                    duration_ms=(time.time() - tool_started) * 1000,
                    attributes={"iteration": state.iteration},
                    input_value=redact_sensitive(action.arguments),
                    output_value=safe_result,
                )
        except Exception as error:
            message = str(redact_sensitive(str(error)))
            state.errors.append(message)
            state.add_message("tool", {"error": message})
            state.stop("failed")
            return

        state.tool_results.append(safe_result)
        state.memory.absorb(safe_result)
        state.add_message("tool", mark_untrusted_tool_output(tool_name, safe_result))
        state.reviews.append(self.review_result(safe_result))

    def _drive(self, state: AgentState) -> AgentState:
        while (
            not state.finished
            and state.status != "awaiting_approval"
            and state.iteration < state.max_iterations
        ):
            self.run_once(state)
        if not state.finished and state.status != "awaiting_approval":
            state.stop("max_iterations", self.writer.write(state))
        state.memory.update_status(
            current_task=state.task if state.status == "awaiting_approval" else None,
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
