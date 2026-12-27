"""Tests for the hosted planner that drives build_agent() when a key exists."""

from __future__ import annotations

import json
import json as json_lib

import pytest

from agent_researcher.cli import build_agent, check_llm, resolve_provider
from agent_researcher.llm import (
    ChatCompletionClient,
    LLMError,
    LLMPlanner,
    LLMSettings,
    PlannerError,
    read_llm_settings,
)
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.tools import CallableTool


class FakeResponse:
    def __init__(
        self, status_code: int, payload=None, text: str = "", stream_lines=None
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self._stream_lines = stream_lines or []

    def json(self):
        if self._payload is None:
            raise ValueError("response has no JSON body")
        return self._payload

    def iter_lines(self, decode_unicode=True):
        yield from self._stream_lines


class FakeTransport:
    """Return queued replies and record every request that was shaped."""

    def __init__(self, *contents: str, status: int = 200, payload=None, text: str = "") -> None:
        self.contents = list(contents)
        self.status = status
        self.payload = payload
        self.text = text
        self.requests: list[dict] = []

    def __call__(self, url, headers=None, json=None, timeout=None, stream=False):
        self.requests.append(
            {
                "url": url,
                "headers": headers,
                "json": json,
                "timeout": timeout,
                "stream": stream,
            }
        )
        if self.status >= 400:
            return FakeResponse(self.status, None, self.text)
        content = self.contents.pop(0)
        if stream:
            lines: list[str] = []
            for index in range(0, len(content), 8):
                chunk = content[index : index + 8]
                lines.append(
                    "data: " + json_lib.dumps({"choices": [{"delta": {"content": chunk}}]})
                )
                lines.append("")
            lines.append("data: [DONE]")
            return FakeResponse(200, None, "", stream_lines=lines)
        return FakeResponse(200, {"choices": [{"message": {"content": content}}]})


def make_tools() -> list:
    registry = ToolRegistry()
    registry.register(
        CallableTool(
            "research_preview",
            "Build a starter outline.",
            {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
                "additionalProperties": False,
            },
            lambda topic: {"summary": f"outline for {topic}"},
        )
    )
    return registry.list_tools()


def make_client(transport: FakeTransport) -> ChatCompletionClient:
    settings = LLMSettings(
        provider="deepseek",
        api_key="sk-test-key-value-123456",
        base_url="https://api.deepseek.com",
        model="deepseek-chat",
        timeout=5.0,
    )
    return ChatCompletionClient(settings, transport=transport)


class FakeState:
    task = "Declutter clothes, books and small appliances before moving"
    iteration = 0
    max_iterations = 6
    tool_results: list = []


def test_read_llm_settings_defaults_to_deepseek(monkeypatch) -> None:
    for name in ("AGENT_LLM_PROVIDER", "AGENT_LLM_API_KEY", "DEEPSEEK_API_KEY", "AGENT_LLM_BASE_URL", "AGENT_LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)

    settings = read_llm_settings({})

    assert settings.provider == "deepseek"
    assert settings.base_url == "https://api.deepseek.com"
    assert settings.model == "deepseek-chat"
    assert settings.configured is False


def test_read_llm_settings_honours_env(monkeypatch) -> None:
    settings = read_llm_settings(
        {
            "AGENT_LLM_PROVIDER": "openai",
            "AGENT_LLM_API_KEY": "sk-abc",
            "AGENT_LLM_MODEL": "gpt-4o-mini",
        }
    )

    assert settings.provider == "openai"
    assert settings.api_key == "sk-abc"
    assert settings.base_url == "https://api.openai.com/v1"
    assert settings.configured is True


def test_resolve_provider_auto_falls_back_without_a_key() -> None:
    unconfigured = LLMSettings("deepseek", "", "https://api.deepseek.com", "deepseek-chat")
    configured = LLMSettings("deepseek", "sk-key", "https://api.deepseek.com", "deepseek-chat")

    assert resolve_provider(None, unconfigured) == "deterministic"
    assert resolve_provider("auto", configured) == "llm"
    assert resolve_provider("deterministic", configured) == "deterministic"
    assert resolve_provider("deepseek", configured) == "llm"


def test_build_agent_rejects_a_hosted_choice_without_a_key(monkeypatch) -> None:
    for name in ("AGENT_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv("AGENT_LLM_PROVIDER", raising=False)

    with pytest.raises(SystemExit):
        build_agent("deepseek")


def test_client_requires_a_key() -> None:
    settings = LLMSettings("deepseek", "", "https://api.deepseek.com", "deepseek-chat")

    with pytest.raises(LLMError):
        ChatCompletionClient(settings)


def test_client_reports_http_errors_without_leaking_the_key() -> None:
    transport = FakeTransport(status=401, text="unauthorized")
    client = make_client(transport)

    with pytest.raises(LLMError) as error:
        client.complete([{"role": "user", "content": "hi"}])

    assert "401" in str(error.value)
    assert "sk-test-key-value-123456" not in str(error.value)
    assert transport.requests[0]["url"] == "https://api.deepseek.com/chat/completions"
    assert transport.requests[0]["headers"]["Authorization"].startswith("Bearer sk-")


def test_planner_turns_model_json_into_a_tool_call() -> None:
    transport = FakeTransport(
        json.dumps(
            {
                "type": "tool_call",
                "name": "research_preview",
                "arguments": {"topic": "declutter clothes"},
            }
        )
    )
    planner = LLMPlanner(make_client(transport), make_tools())

    action = planner.decide(FakeState())

    assert isinstance(action, AgentAction)
    assert action.action_type == "tool_call"
    assert action.tool_name == "research_preview"
    assert action.arguments == {"topic": "declutter clothes"}
    assert planner.calls == 1


def test_planner_accepts_a_fenced_json_reply_and_a_final_action() -> None:
    reply = '```json\n{"type": "final", "content": "All set."}\n```'
    planner = LLMPlanner(make_client(FakeTransport(reply)), make_tools())

    action = planner.decide(FakeState())

    assert action.action_type == "final"
    assert action.content == "All set."


def test_planner_repairs_one_malformed_reply() -> None:
    transport = FakeTransport("not json at all", json.dumps({"type": "final", "content": "fixed"}))
    planner = LLMPlanner(make_client(transport), make_tools())

    action = planner.decide(FakeState())

    assert action.content == "fixed"
    assert len(transport.requests) == 2
    repair_messages = transport.requests[1]["json"]["messages"]
    assert "could not be parsed" in repair_messages[-1]["content"]


def test_planner_rejects_an_unknown_tool() -> None:
    transport = FakeTransport(
        json.dumps({"type": "tool_call", "name": "rm_rf", "arguments": {}}),
        json.dumps({"type": "tool_call", "name": "rm_rf", "arguments": {}}),
    )
    planner = LLMPlanner(make_client(transport), make_tools())

    with pytest.raises(PlannerError):
        planner.decide(FakeState())


def test_planner_rejects_non_object_arguments() -> None:
    transport = FakeTransport(
        json.dumps({"type": "tool_call", "name": "research_preview", "arguments": ["topic"]}),
        json.dumps({"type": "tool_call", "name": "research_preview", "arguments": ["topic"]}),
    )
    planner = LLMPlanner(make_client(transport), make_tools())

    with pytest.raises(PlannerError):
        planner.decide(FakeState())


def test_planner_sends_the_tool_catalogue_and_trims_tool_results() -> None:
    transport = FakeTransport(json.dumps({"type": "final", "content": "done"}))
    planner = LLMPlanner(make_client(transport), make_tools(), max_result_chars=20)

    class StateWithResults(FakeState):
        tool_results = [{"summary": "x" * 200}]

    planner.decide(StateWithResults())

    user_message = transport.requests[0]["json"]["messages"][1]["content"]
    assert "research_preview" in user_message
    assert "…" in user_message
    assert transport.requests[0]["json"]["response_format"] == {"type": "json_object"}


def test_check_llm_without_a_key_reports_unconfigured(monkeypatch, capsys) -> None:
    for name in ("AGENT_LLM_API_KEY", "DEEPSEEK_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(name, raising=False)

    code = check_llm()

    payload = json.loads(capsys.readouterr().out.strip())
    assert code == 2
    assert payload["ok"] is False
    assert "no API key" in payload["error"]

def test_streaming_planner_emits_token_deltas() -> None:
    reply = json.dumps(
        {"type": "tool_call", "name": "research_preview", "arguments": {"topic": "RAG"}}
    )
    transport = FakeTransport(reply)
    tokens: list[str] = []
    resets: list[bool] = []
    planner = LLMPlanner(
        make_client(transport),
        make_tools(),
        on_token=tokens.append,
        on_reset=lambda: resets.append(True),
    )

    action = planner.decide(FakeState())

    assert action.action_type == "tool_call"
    assert "".join(tokens) == reply
    assert resets == []
    assert transport.requests[0]["stream"] is True
    assert transport.requests[0]["json"]["stream"] is True


def test_streaming_planner_resets_tokens_before_a_repair() -> None:
    transport = FakeTransport("not json", json.dumps({"type": "final", "content": "fixed"}))
    tokens: list[str] = []
    resets: list[bool] = []
    planner = LLMPlanner(
        make_client(transport),
        make_tools(),
        on_token=tokens.append,
        on_reset=lambda: resets.append(True),
    )

    action = planner.decide(FakeState())

    assert action.content == "fixed"
    assert resets == [True]
    assert "not json" in "".join(tokens)
    assert "fixed" in "".join(tokens)


def test_tool_calling_planner_accepts_an_openai_tool_call() -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {
                                "name": "research_preview",
                                "arguments": json.dumps({"topic": "RAG"}),
                            },
                        }
                    ],
                }
            }
        ]
    }

    class ToolCallTransport:
        def __init__(self) -> None:
            self.requests: list[dict] = []

        def __call__(self, url, headers=None, json=None, timeout=None, stream=False):
            self.requests.append({"json": json})
            return FakeResponse(200, payload=payload)

    transport = ToolCallTransport()
    planner = LLMPlanner(make_client(transport), make_tools(), use_tool_calling=True)

    action = planner.decide(FakeState())

    assert action.action_type == "tool_call"
    assert action.tool_name == "research_preview"
    assert action.arguments == {"topic": "RAG"}
    sent = transport.requests[0]["json"]
    assert sent["tool_choice"] == "auto"
    assert sent["tools"][0]["function"]["name"] == "research_preview"


def test_tool_calling_planner_rejects_an_unknown_tool() -> None:
    payload = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_2",
                            "type": "function",
                            "function": {
                                "name": "delete_everything",
                                "arguments": "{}",
                            },
                        }
                    ],
                }
            }
        ]
    }

    def transport(url, headers=None, json=None, timeout=None, stream=False):
        return FakeResponse(200, payload=payload)

    planner = LLMPlanner(make_client(transport), make_tools(), use_tool_calling=True)

    with pytest.raises(PlannerError):
        planner.decide(FakeState())
