"""Optional live check: one real provider round-trip.

Skipped unless ``AGENT_LIVE_LLM=1`` is set, so CI and offline runs never touch
the network. Run it manually after configuring a key:

    $env:AGENT_LIVE_LLM = "1"
    .\\.venv\\Scripts\\python.exe -m pytest tests/test_llm_live.py -q
"""

from __future__ import annotations

import os

import pytest

from agent_researcher.cli import demo_tools
from agent_researcher.llm import ChatCompletionClient, LLMPlanner, read_llm_settings
from agent_researcher.state import AgentState

pytestmark = pytest.mark.skipif(
    not os.getenv("AGENT_LIVE_LLM"),
    reason="set AGENT_LIVE_LLM=1 with a configured key to run the live provider check",
)


def test_live_provider_makes_a_decision() -> None:
    settings = read_llm_settings()
    if not settings.configured:
        pytest.skip("no AGENT_LLM_API_KEY / DEEPSEEK_API_KEY configured")

    planner = LLMPlanner(ChatCompletionClient(settings), demo_tools())
    state = AgentState(task="Declutter clothes, books and small appliances before moving", max_iterations=4)

    action = planner.decide(state)

    assert action.action_type in {"tool_call", "final"}
    if action.action_type == "tool_call":
        assert action.tool_name in {tool.name for tool in demo_tools()}
