"""Integration tests for the JSON Lines CLI that the Web runtime consumes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_cli(
    *arguments: str,
    extra_env: dict[str, str] | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    environment = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONPATH": str(ROOT)}
    if extra_env:
        environment.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "agent_researcher.cli", *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        input=input_text if input_text is not None else "",
        env=environment,
        check=False,
    )


def parse_events(stdout: str) -> list[dict]:
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def knowledge_env(tmp_path: Path) -> dict[str, str]:
    return {"AGENT_KNOWLEDGE_DB": str(tmp_path / "knowledge.sqlite3")}


def test_cli_streams_events_and_pauses_for_approval(tmp_path: Path) -> None:
    result = run_cli(
        "--task",
        "Declutter clothes, books and small appliances before moving",
        "--provider",
        "deterministic",
        "--interactive",
        "--run-id",
        "test-run-1",
        extra_env=knowledge_env(tmp_path),
        input_text="approve\n",
    )

    assert result.returncode == 0, result.stderr
    events = parse_events(result.stdout)
    types = [event["type"] for event in events]

    assert types == [
        "run.started",
        "decision",
        "tool.started",
        "tool.completed",
        "decision",
        "tool.started",
        "tool.completed",
        "decision",
        "approval.required",
        "approval.resolved",
        "tool.started",
        "tool.completed",
        "decision",
        "tool.started",
        "tool.completed",
        "decision",
        "run.completed",
    ]
    assert events[0]["runId"] == "test-run-1"
    assert events[1]["action"]["name"] == "research_preview"
    # Search happens before the note is stored, so the retrieved chunks are
    # pre-existing knowledge rather than this run's own write.
    assert events[4]["action"]["name"] == "knowledge_search"
    assert events[7]["action"]["name"] == "knowledge_store"
    assert events[8]["tool"] == "knowledge_store"
    assert events[8]["runId"] == "test-run-1"
    assert events[9]["approved"] is True
    assert events[12]["action"]["name"] == "readiness_check"
    assert events[-1]["iterations"] == 5
    assert "- [ ]" in events[-1]["answer"]
    assert "local knowledge base" in events[-1]["answer"]
    assert "not web links" in events[-1]["answer"]


def test_cli_rejection_ends_the_run_without_storing(tmp_path: Path) -> None:
    result = run_cli(
        "--task",
        "Declutter clothes, books and small appliances before moving",
        "--provider",
        "deterministic",
        "--interactive",
        extra_env=knowledge_env(tmp_path),
        input_text="reject\n",
    )

    assert result.returncode == 0, result.stderr
    events = parse_events(result.stdout)
    types = [event["type"] for event in events]

    assert "approval.required" in types
    assert "approval.resolved" in types
    assert types[-1] == "run.rejected"
    assert "run.completed" not in types
    resolved = next(event for event in events if event["type"] == "approval.resolved")
    assert resolved["approved"] is False
    assert not any(
        event["type"] == "tool.started" and event["name"] == "knowledge_store"
        for event in events
    )


def test_cli_without_interactive_reports_pending_approval(tmp_path: Path) -> None:
    result = run_cli(
        "--task",
        "Declutter clothes, books and small appliances before moving",
        "--provider",
        "deterministic",
        extra_env=knowledge_env(tmp_path),
    )

    assert result.returncode == 0, result.stderr
    events = parse_events(result.stdout)
    types = [event["type"] for event in events]

    assert types[-2:] == ["approval.required", "run.failed"]
    assert "--interactive" in events[-1]["error"]


def test_cli_describes_the_tool_catalogue() -> None:
    result = run_cli("--describe")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    names = [tool["name"] for tool in payload["tools"]]
    assert names == [
        "research_preview",
        "readiness_check",
        "knowledge_search",
        "knowledge_store",
    ]
    assert payload["tools"][0]["inputSchema"]["required"] == ["topic"]


def test_cli_requires_a_task() -> None:
    result = run_cli()

    assert result.returncode != 0
    assert "--task is required" in result.stderr


def test_cli_reports_the_deterministic_planner_without_a_key() -> None:
    result = run_cli(
        "--planner-info",
        extra_env={"AGENT_LLM_API_KEY": "", "DEEPSEEK_API_KEY": "", "OPENAI_API_KEY": ""},
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["ok"] is True
    assert payload["mode"] == "deterministic"
    assert payload["configured"] is False
    assert payload["provider"] == "deepseek"


def test_cli_reports_the_hosted_planner_when_a_key_exists() -> None:
    result = run_cli(
        "--planner-info",
        extra_env={"AGENT_LLM_API_KEY": "sk-test-only", "AGENT_LLM_MODEL": "deepseek-chat"},
    )

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["mode"] == "llm"
    assert payload["configured"] is True
    assert payload["model"] == "deepseek-chat"


def test_cli_rejects_invalid_max_steps() -> None:
    result = run_cli("--task", "RAG", "--max-steps", "0")

    assert result.returncode != 0
    assert "--max-steps must be at least 1" in result.stderr
