"""Stream one Agent run as JSON Lines so the Web runtime can relay it over SSE.

The Fastify API starts this module as a child process. Every line written to
stdout is one event, and the event shapes match the TypeScript ``AgentEvent``
union used by the browser workspace:

    {"type": "run.started",   "task": "..."}
    {"type": "decision",      "iteration": 1, "action": {...}}
    {"type": "tool.started",  "iteration": 1, "name": "..."}
    {"type": "tool.completed","iteration": 1, "name": "...", "durationMs": 0.4, "result": {...}}
    {"type": "run.completed", "iterations": 2, "answer": "..."}
    {"type": "run.failed",    "iterations": 1, "error": "..."}
    {"type": "run.max_steps", "iterations": 4, "answer": "..."}

The demo planner is deterministic on purpose: the integration, the event
contract, the security policy and the trace can be exercised without provider
credentials. A hosted planner only has to replace ``build_agent``'s LLM.

Usage:
    python -m agent_researcher.cli --task "prepare for a backend interview"
    python -m agent_researcher.cli --task "..." --max-steps 4
    python -m agent_researcher.cli --describe
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any

from agent_researcher.agent import ResearchAgent
from agent_researcher.llm import (
    ChatCompletionClient,
    LLMError,
    LLMPlanner,
    LLMSettings,
    read_llm_settings,
)
from agent_researcher.observability import TraceRecorder
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.security import redact_sensitive
from agent_researcher.state import AgentState
from agent_researcher.tools import CallableTool, Tool

FINDINGS = (
    "Clarify the target company, role, and interview focus.",
    "Check company and role claims against current independent sources.",
    "Keep source links beside notes for later review.",
)

CHECKLIST = (
    "Confirm the role scope and the team's stack with the recruiter.",
    "Map each outline finding to one verified source.",
    "Prepare two concrete stories per finding.",
)


def emit(event: dict[str, Any]) -> None:
    """Write one protocol event to stdout and flush it immediately."""
    sys.stdout.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def research_preview(topic: str) -> dict[str, Any]:
    """Deterministic first tool: build a starter outline for the topic."""
    return {
        "summary": f"A starter preparation outline for {topic}.",
        "findings": list(FINDINGS),
    }


def readiness_check(topic: str, findings: list[str] | None = None) -> dict[str, Any]:
    """Deterministic second tool: turn the outline into a readiness checklist."""
    evidence = list(findings or [])
    return {
        "topic": topic,
        "evidence_items": len(evidence),
        "checklist": list(CHECKLIST),
        "ready": len(evidence) >= len(FINDINGS),
    }


class OutlinePlanner:
    """Two-step deterministic planner used when no provider is configured.

    Step 1 asks for an outline, step 2 turns the outline into a checklist and
    answers. The ordering is fixed so the demo output is reproducible.
    """

    def decide(self, state: AgentState) -> AgentAction:
        if not state.tool_results:
            return AgentAction("tool_call", "research_preview", {"topic": state.task})

        latest = state.tool_results[-1]
        if isinstance(latest, dict) and "findings" in latest:
            return AgentAction(
                "tool_call",
                "readiness_check",
                {"topic": state.task, "findings": list(latest["findings"])},
            )

        checklist = latest.get("checklist", []) if isinstance(latest, dict) else []
        findings = state.tool_results[0].get("findings", []) if state.tool_results else []
        lines = [f"- {item}" for item in findings]
        lines.append("")
        lines.extend(f"- [ ] {item}" for item in checklist)
        summary = (
            state.tool_results[0].get("summary", "")
            if state.tool_results
            else ""
        )
        return AgentAction(
            "final",
            arguments={"content": f"{summary}\n\n{chr(10).join(lines)}"},
        )


class StreamingPlanner:
    """Emit a ``decision`` event for every planner decision the Agent makes."""

    def __init__(self, inner: Any, context: dict[str, int]) -> None:
        self.inner = inner
        self.context = context

    def decide(self, state: AgentState) -> AgentAction:
        action = self.inner.decide(state)
        iteration = state.iteration + 1
        self.context["iteration"] = iteration
        if action.action_type == "tool_call":
            action_payload: dict[str, Any] = {
                "type": "tool_call",
                "name": action.tool_name,
                "arguments": redact_sensitive(action.arguments),
            }
        else:
            action_payload = {"type": "final", "content": action.content or ""}
        emit({"type": "decision", "iteration": iteration, "action": action_payload})
        return action


class StreamingTool(Tool):
    """Measure and report one tool execution around an inner tool."""

    def __init__(self, inner: Tool, context: dict[str, int]) -> None:
        self.inner = inner
        self.context = context
        self.name = inner.name
        self.description = inner.description
        self.input_schema = inner.input_schema
        self.tags = list(getattr(inner, "tags", []))

    def run(self, **kwargs: Any) -> Any:
        iteration = self.context.get("iteration", 0)
        emit({"type": "tool.started", "iteration": iteration, "name": self.name})
        started = time.perf_counter()
        result = self.inner.run(**kwargs)
        duration_ms = (time.perf_counter() - started) * 1000
        emit(
            {
                "type": "tool.completed",
                "iteration": iteration,
                "name": self.name,
                "durationMs": round(duration_ms, 3),
                "result": redact_sensitive(result),
            }
        )
        return result


def demo_tools() -> list[Tool]:
    return [
        CallableTool(
            "research_preview",
            "Build a deterministic starter outline for an interview topic.",
            {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
                "additionalProperties": False,
            },
            research_preview,
        ),
        CallableTool(
            "readiness_check",
            "Turn an outline into a preparation checklist with evidence counts.",
            {
                "type": "object",
                "properties": {
                    "topic": {"type": "string"},
                    "findings": {"type": "array"},
                },
                "required": ["topic"],
                "additionalProperties": False,
            },
            readiness_check,
        ),
    ]


def resolve_provider(requested: str | None, settings: LLMSettings) -> str:
    """Pick the planner: ``deterministic`` or ``llm``.

    ``auto`` (the default) uses the hosted planner when a key is configured and
    falls back to the deterministic planner so CI and offline demos keep working.
    """
    choice = (requested or os.getenv("AGENT_LLM_PROVIDER") or "auto").strip().lower()
    if choice in {"deterministic", "demo"}:
        return "deterministic"
    if choice == "auto":
        return "llm" if settings.configured else "deterministic"
    if choice not in {"deepseek", "openai", "compatible"}:
        raise SystemExit(f"Unknown AGENT_LLM_PROVIDER: {choice!r}")
    return "llm"


def build_agent(
    provider: str | None = None,
    recorder: TraceRecorder | None = None,
) -> tuple[ResearchAgent, dict[str, int]]:
    """Assemble the streaming Agent and the shared iteration context.

    With a configured key the Agent is driven by a hosted model; otherwise the
    deterministic planner keeps the demo, the tests and the evaluation
    reproducible without network access.
    """
    context: dict[str, int] = {"iteration": 0}
    tools = demo_tools()
    registry = ToolRegistry()
    registry.register_many([StreamingTool(tool, context) for tool in tools])

    settings = read_llm_settings()
    mode = resolve_provider(provider, settings)
    if mode == "llm":
        if not settings.configured:
            raise SystemExit(
                "AGENT_LLM_PROVIDER asks for a hosted planner but no API key is set. "
                "Put AGENT_LLM_API_KEY (or DEEPSEEK_API_KEY) in the environment or .env, "
                "or run with --provider deterministic."
            )
        planner: Any = LLMPlanner(ChatCompletionClient(settings), tools)
        print(
            f"[cli] provider={settings.provider} model={settings.model}",
            file=sys.stderr,
        )
    else:
        planner = OutlinePlanner()

    agent = ResearchAgent(
        StreamingPlanner(planner, context),
        registry,
        max_steps=6,
        tracer=recorder or TraceRecorder(),
    )
    return agent, context


def planner_info() -> int:
    """Report which planner build_agent() would pick, without calling a provider."""
    settings = read_llm_settings()
    try:
        mode = resolve_provider(None, settings)
    except SystemExit as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 2
    print(
        json.dumps(
            {
                "ok": True,
                "mode": mode,
                "provider": settings.provider,
                "model": settings.model,
                "baseUrl": settings.base_url,
                "configured": settings.configured,
            },
            ensure_ascii=False,
        )
    )
    return 0


def check_llm() -> int:
    """Probe the configured provider once and report the result without secrets."""
    settings = read_llm_settings()
    if not settings.configured:
        print(
            json.dumps(
                {
                    "ok": False,
                    "provider": settings.provider,
                    "model": settings.model,
                    "error": "no API key configured (AGENT_LLM_API_KEY / DEEPSEEK_API_KEY)",
                }
            )
        )
        return 2
    client = ChatCompletionClient(settings)
    started = time.perf_counter()
    try:
        reply = client.complete(
            [
                {"role": "system", "content": "Reply with the single word OK."},
                {"role": "user", "content": "health check"},
            ],
            temperature=0.0,
        )
    except LLMError as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "provider": settings.provider,
                    "model": settings.model,
                    "baseUrl": settings.base_url,
                    "error": str(error),
                }
            )
        )
        return 1
    print(
        json.dumps(
            {
                "ok": True,
                "provider": settings.provider,
                "model": settings.model,
                "baseUrl": settings.base_url,
                "latencyMs": round((time.perf_counter() - started) * 1000, 1),
                "reply": reply.strip()[:40],
            }
        )
    )
    return 0


def run_stream(task: str, max_steps: int, provider: str | None = None) -> int:
    """Drive the Agent step by step so every event is emitted while it happens."""
    agent, _ = build_agent(provider)
    state = AgentState(task=task, max_iterations=max_steps)
    emit({"type": "run.started", "task": task})

    try:
        while (
            not state.finished
            and state.status != "awaiting_approval"
            and state.iteration < max_steps
        ):
            agent.run_once(state)
    except Exception as error:  # defensive: report instead of a bare traceback
        emit({"type": "run.failed", "iterations": state.iteration, "error": str(error)})
        return 1

    if state.status in {"completed", "stopped"}:
        emit(
            {
                "type": "run.completed",
                "iterations": state.iteration,
                "answer": state.final_answer or "",
            }
        )
    elif state.status == "failed":
        detail = state.errors[-1] if state.errors else "Agent run failed"
        emit({"type": "run.failed", "iterations": state.iteration, "error": detail})
    elif state.status == "awaiting_approval":
        pending = state.pending_approval or {}
        emit(
            {
                "type": "run.failed",
                "iterations": state.iteration,
                "error": f"Human approval required for tool: {pending.get('tool_name')}",
            }
        )
    else:
        emit(
            {
                "type": "run.max_steps",
                "iterations": state.iteration,
                "answer": state.final_answer or "",
            }
        )
    return 0


def describe() -> int:
    """Print the tool catalogue as one JSON object for runtime discovery."""
    registry = ToolRegistry()
    registry.register_many(demo_tools())
    print(json.dumps({"tools": registry.describe()}, ensure_ascii=False))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m agent_researcher.cli",
        description="Run the Agent once and stream its events as JSON Lines.",
    )
    parser.add_argument("--task", help="research topic for this run")
    parser.add_argument("--max-steps", type=int, default=6, help="iteration limit (default: 6)")
    parser.add_argument(
        "--provider",
        choices=["auto", "deterministic", "deepseek", "openai", "compatible"],
        help="planner choice (default: AGENT_LLM_PROVIDER or auto)",
    )
    parser.add_argument(
        "--check-llm",
        action="store_true",
        help="probe the configured provider once and exit",
    )
    parser.add_argument(
        "--planner-info",
        action="store_true",
        help="report the resolved planner without calling a provider",
    )
    parser.add_argument(
        "--describe",
        action="store_true",
        help="print the tool catalogue instead of running the Agent",
    )
    args = parser.parse_args(argv)

    if args.describe:
        return describe()
    if args.planner_info:
        return planner_info()
    if args.check_llm:
        return check_llm()
    if not args.task or not args.task.strip():
        parser.error("--task is required unless --describe, --planner-info or --check-llm is used")
    if args.max_steps < 1:
        parser.error("--max-steps must be at least 1")

    return run_stream(args.task.strip(), args.max_steps, args.provider)


if __name__ == "__main__":
    raise SystemExit(main())
