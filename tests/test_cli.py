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
        env=environment,
        check=False,
    )


def parse_events(stdout: str) -> list[dict]:
    return [json.loads(line) for line in stdout.splitlines() if line.strip()]


def test_cli_streams_the_event_contract() -> None:
    result = run_cli("--task", "prepare for a backend engineer interview")

    assert result.returncode == 0, result.stderr
    events = parse_events(result.stdout)
    types = [event["type"] for event in events]

    assert types[0] == "run.started"
    assert types[-1] == "run.completed"
    assert types.count("decision") == 3
    assert types.count("tool.started") == 2
    assert types.count("tool.completed") == 2

    assert events[0]["task"] == "prepare for a backend engineer interview"
    assert events[1]["action"]["name"] == "research_preview"
    assert events[3]["name"] == "research_preview"
    assert isinstance(events[3]["durationMs"], (int, float))
    assert events[-1]["iterations"] == 3
    assert "readiness" not in events[-1]["answer"].lower()
    assert "- [ ]" in events[-1]["answer"]


def test_cli_describes_the_tool_catalogue() -> None:
    result = run_cli("--describe")

    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    names = [tool["name"] for tool in payload["tools"]]
    assert names == ["research_preview", "readiness_check"]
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
