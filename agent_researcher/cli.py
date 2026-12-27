"""Stream one Agent run as JSON Lines so the Web runtime can relay it over SSE.

The Fastify API starts this module as a child process. Every line written to
stdout is one event, and the event shapes match the TypeScript ``AgentEvent``
union used by the browser workspace:

    {"type": "run.started",   "runId": "...", "task": "..."}
    {"type": "decision",      "iteration": 1, "action": {...}}
    {"type": "tool.started",  "iteration": 1, "name": "..."}
    {"type": "tool.completed","iteration": 1, "name": "...", "durationMs": 0.4, "result": {...}}
    {"type": "approval.required", "runId": "...", "iteration": 2, "tool": "...", "arguments": {...}}
    {"type": "approval.resolved", "runId": "...", "tool": "...", "approved": true}
    {"type": "run.completed", "iterations": 5, "answer": "..."}
    {"type": "run.rejected",  "iterations": 2, "reason": "Human rejected tool call: ..."}
    {"type": "run.failed",    "iterations": 1, "error": "..."}
    {"type": "run.max_steps", "iterations": 4, "answer": "..."}

With ``--interactive`` the process reads one decision line (``approve`` or
``reject``) from stdin whenever a tool requires approval, so the Fastify API
can pause a run, ask the browser, and resume the same process.

The demo planner is deterministic on purpose: the integration, the event
contract, the security policy and the trace can be exercised without provider
credentials. A hosted planner only has to replace ``build_agent``'s LLM.

Usage:
    python -m agent_researcher.cli --task "Declutter clothes, books and small appliances before moving"
    python -m agent_researcher.cli --task "..." --max-steps 4
    python -m agent_researcher.cli --describe
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from agent_researcher.agent import ResearchAgent
from agent_researcher.knowledge_tools import KnowledgeSearchTool, KnowledgeStoreTool
from agent_researcher.llm import (
    ChatCompletionClient,
    LLMError,
    LLMPlanner,
    LLMSettings,
    read_llm_settings,
)
from agent_researcher.observability import TraceRecorder
from agent_researcher.rag import (
    AdvancedRAGPipeline,
    KnowledgeDocument,
    KnowledgeMemory,
)
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.security import redact_sensitive
from agent_researcher.state import AgentState
from agent_researcher.tools import CallableTool, Tool

KNOWLEDGE_NAMESPACE = "default"

SEED_DOCUMENTS = (
    KnowledgeDocument(
        text=(
            "If an item has not been used in the last 12 months and is easy to replace, "
            "move it out of the keep pile. Keep only what you used recently or truly "
            "need."
        ),
        source="guide/keep-or-go",
    ),
    KnowledgeDocument(
        text=(
            "Give every item one outcome: keep, sell, donate or recycle. Sell usable "
            "items, donate clean clothes and books, and send broken electronics or "
            "batteries to a certified recycler."
        ),
        source="guide/outcomes",
    ),
    KnowledgeDocument(
        text=(
            "Before donating or selling a phone or laptop, sign out of accounts, remove "
            "SIM and memory cards, and reset the device to factory settings."
        ),
        source="guide/data-safety",
    ),
    KnowledgeDocument(
        text=(
            "Pack by room and label each box with the destination room and a short "
            "contents list; keep one open box for things you need on the first night."
        ),
        source="guide/moving-boxes",
    ),
)

FINDINGS = (
    "Check when each item was last used.",
    "Choose keep, sell, donate or recycle for each item.",
    "Keep the source note beside the declutter list.",
)

CHECKLIST = (
    "Sort each item into keep, sell, donate or recycle.",
    "Wipe data from phones and laptops before they leave.",
    "Keep the source document ID with the list.",
)


def emit(event: dict[str, Any]) -> None:
    """Write one protocol event to stdout and flush it immediately."""
    sys.stdout.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")
    sys.stdout.flush()


def research_preview(topic: str) -> dict[str, Any]:
    """Deterministic first tool: build a starter declutter outline for the task."""
    return {
        "summary": f"A starter declutter outline for {topic}.",
        "findings": list(FINDINGS),
    }


def readiness_check(topic: str, findings: list[str] | None = None) -> dict[str, Any]:
    """Deterministic second tool: turn the declutter outline into a checklist."""
    evidence = list(findings or [])
    return {
        "topic": topic,
        "evidence_items": len(evidence),
        "checklist": list(CHECKLIST),
        "ready": len(evidence) >= len(FINDINGS),
    }


def knowledge_store_path() -> Path:
    """SQLite file shared by the Web demo's search and store tools."""
    configured = os.getenv("AGENT_KNOWLEDGE_DB")
    if configured:
        return Path(configured)
    return Path(__file__).resolve().parents[1] / ".agent-knowledge" / "demo.sqlite3"


def open_knowledge() -> tuple[KnowledgeMemory, AdvancedRAGPipeline]:
    """Open the demo knowledge base and seed it once so retrieval is non-empty."""
    memory = KnowledgeMemory(knowledge_store_path())
    pipeline = AdvancedRAGPipeline(memory)
    if memory.count_documents(namespace=KNOWLEDGE_NAMESPACE) == 0:
        pipeline.ingest(SEED_DOCUMENTS, namespace=KNOWLEDGE_NAMESPACE)
    return memory, pipeline


class OutlinePlanner:
    """Deterministic planner used when no provider is configured.

    The order matters: the knowledge search runs *before* this run stores its
    own note, so retrieved chunks come from material that already existed
    (seeded guides and notes approved in earlier runs), not from the write
    this run is about to make.

    1. outline the topic, 2. search the local knowledge base,
    3. store a note (needs human approval), 4. build the checklist,
    5. answer with local source identifiers.
    """

    def decide(self, state: AgentState) -> AgentAction:
        results = state.tool_results
        if not results:
            return AgentAction("tool_call", "research_preview", {"topic": state.task})

        if len(results) == 1:
            return AgentAction(
                "tool_call", "knowledge_search", {"query": state.task, "top_k": 3}
            )

        if len(results) == 2:
            findings = results[0].get("findings", []) if isinstance(results[0], dict) else []
            note = f"Declutter note for {state.task}: " + " ".join(findings)
            return AgentAction(
                "tool_call",
                "knowledge_store",
                {"text": note, "source": "declutter-assistant"},
            )

        if len(results) == 3:
            findings = results[0].get("findings", []) if isinstance(results[0], dict) else []
            return AgentAction(
                "tool_call",
                "readiness_check",
                {"topic": state.task, "findings": list(findings)},
            )

        findings = results[0].get("findings", []) if isinstance(results[0], dict) else []
        checklist = results[3].get("checklist", []) if len(results) > 3 and isinstance(results[3], dict) else []
        search = results[1].get("results", []) if len(results) > 1 and isinstance(results[1], dict) else []
        summary = results[0].get("summary", "") if isinstance(results[0], dict) else ""
        lines = [f"- {item}" for item in findings]
        lines.append("")
        lines.extend(f"- [ ] {item}" for item in checklist)
        if search:
            lines.append("")
            lines.append("Retrieved from the local knowledge base (local IDs, not web links):")
            for item in search[:3]:
                source = item.get("source", "knowledge")
                text = str(item.get("text", ""))[:120]
                lines.append(f"- {source}: {text}")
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
        self.requires_approval = bool(getattr(inner, "requires_approval", False))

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


def demo_tools(
    pipeline: AdvancedRAGPipeline | None = None,
    memory: KnowledgeMemory | None = None,
) -> list[Tool]:
    tools: list[Tool] = [
        CallableTool(
            "research_preview",
            "Build a deterministic starter declutter outline for a moving clean-up.",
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
            "Turn a declutter outline into a checklist with evidence counts.",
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
    if pipeline is not None:
        tools.append(KnowledgeSearchTool(pipeline, namespace=KNOWLEDGE_NAMESPACE))
    if memory is not None:
        tools.append(KnowledgeStoreTool(memory, namespace=KNOWLEDGE_NAMESPACE))
    return tools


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


def tool_calling_enabled() -> bool:
    """Use OpenAI-compatible native tool calling for the hosted planner."""
    return os.getenv("AGENT_LLM_TOOL_CALLING", "").strip().lower() in {"1", "true", "yes", "on"}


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
    settings = read_llm_settings()
    mode = resolve_provider(provider, settings)
    if mode == "llm" and not settings.configured:
        raise SystemExit(
            "AGENT_LLM_PROVIDER asks for a hosted planner but no API key is set. "
            "Put AGENT_LLM_API_KEY (or DEEPSEEK_API_KEY) in the environment or .env, "
            "or run with --provider deterministic."
        )

    memory, pipeline = open_knowledge()
    tools = demo_tools(pipeline, memory)
    registry = ToolRegistry()
    registry.register_many([StreamingTool(tool, context) for tool in tools])

    if mode == "llm":

        def on_token(delta: str) -> None:
            emit(
                {
                    "type": "token",
                    "iteration": context.get("iteration", 0) + 1,
                    "delta": delta,
                }
            )

        def on_reset() -> None:
            emit(
                {
                    "type": "token.reset",
                    "iteration": context.get("iteration", 0) + 1,
                }
            )

        planner: Any = LLMPlanner(
            ChatCompletionClient(settings),
            tools,
            on_token=on_token,
            on_reset=on_reset,
            use_tool_calling=tool_calling_enabled(),
        )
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


def run_stream(
    task: str,
    max_steps: int,
    provider: str | None = None,
    *,
    run_id: str | None = None,
    interactive: bool = False,
) -> int:
    """Drive the Agent step by step so every event is emitted while it happens.

    When a tool needs approval and ``interactive`` is set, the process emits an
    ``approval.required`` event and waits for one stdin line (``approve`` or
    ``reject``) before calling ``ResearchAgent.approve_pending``.
    """
    run_id = run_id or uuid.uuid4().hex[:12]
    agent, _ = build_agent(provider)
    state = AgentState(task=task, max_iterations=max_steps)
    emit({"type": "run.started", "runId": run_id, "task": task})

    try:
        while not state.finished:
            if state.status == "awaiting_approval":
                pending = state.pending_approval or {}
                tool = str(pending.get("tool_name") or "unknown")
                emit(
                    {
                        "type": "approval.required",
                        "runId": run_id,
                        "iteration": state.iteration,
                        "tool": tool,
                        "arguments": pending.get("arguments", {}),
                    }
                )
                if not interactive:
                    emit(
                        {
                            "type": "run.failed",
                            "iterations": state.iteration,
                            "error": (
                                f"Human approval required for tool: {tool} "
                                "(rerun with --interactive to approve)"
                            ),
                        }
                    )
                    return 0
                decision = sys.stdin.readline().strip().lower()
                approved = decision in {"approve", "approved", "y", "yes"}
                emit(
                    {
                        "type": "approval.resolved",
                        "runId": run_id,
                        "tool": tool,
                        "approved": approved,
                    }
                )
                agent.approve_pending(state, approved=approved)
                continue
            if state.iteration >= max_steps:
                break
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
    elif state.status == "rejected":
        detail = state.errors[-1] if state.errors else "Human rejected the pending tool call"
        emit(
            {
                "type": "run.rejected",
                "iterations": state.iteration,
                "reason": detail,
            }
        )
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
    memory = KnowledgeMemory()
    registry = ToolRegistry()
    registry.register_many(demo_tools(AdvancedRAGPipeline(memory), memory))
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
    parser.add_argument(
        "--run-id",
        help="identifier echoed in approval events (default: a random id)",
    )
    parser.add_argument(
        "--interactive",
        action="store_true",
        help="read approve/reject decisions from stdin when a tool needs approval",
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

    interactive = args.interactive or sys.stdin.isatty()
    return run_stream(
        args.task.strip(),
        args.max_steps,
        args.provider,
        run_id=args.run_id,
        interactive=interactive,
    )


if __name__ == "__main__":
    raise SystemExit(main())
