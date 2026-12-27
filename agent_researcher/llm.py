"""Provider clients and the planner that turns model output into Agent actions.

The planner is provider-agnostic: anything exposing an OpenAI-compatible
``/chat/completions`` endpoint works (DeepSeek is the default). The API key is
read from the environment and never logged, traced or committed.
"""

from __future__ import annotations

import json
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Sequence

from agent_researcher.schemas import AgentAction
from agent_researcher.security import redact_sensitive


class LLMClient(ABC):
    """
    Abstract interface for LLM providers.
    """

    @abstractmethod
    def chat(self, messages):
        pass

    @abstractmethod
    def decide(self,state):
        pass


class MockLLMClient(LLMClient):

    def chat(self, messages):

        return "mock response"

    def decide(self,state):

        from agent_researcher.schemas import AgentAction

        return AgentAction(
            action_type="tool_call",
            tool_name="test_tool",
            arguments={
                "value":1
            }
        )


class LLMError(RuntimeError):
    """A provider call failed; the message never contains the API key."""


class PlannerError(RuntimeError):
    """The model answered with something the Agent cannot act on."""


_MASK = re.compile(r"(sk-[A-Za-z0-9_-]{6})[A-Za-z0-9_-]+")


def _safe(message: str) -> str:
    return _MASK.sub(r"\1…", str(message))[:500]


@dataclass(frozen=True)
class LLMSettings:
    provider: str
    api_key: str
    base_url: str
    model: str
    timeout: float = 30.0

    @property
    def configured(self) -> bool:
        return bool(self.api_key)


DEFAULT_MODELS = {
    "deepseek": ("https://api.deepseek.com", "deepseek-chat"),
    "openai": ("https://api.openai.com/v1", "gpt-4o-mini"),
    "compatible": ("", ""),
}


def read_llm_settings(environ: dict[str, str] | None = None) -> LLMSettings:
    """Resolve provider settings from the environment (``.env`` already loaded)."""
    import os

    if environ is None:
        from dotenv import load_dotenv

        load_dotenv()
        env = os.environ
    else:
        env = environ
    provider = (env.get("AGENT_LLM_PROVIDER") or "deepseek").strip().lower()
    default_base, default_model = DEFAULT_MODELS.get(provider, ("", ""))
    api_key = (
        env.get("AGENT_LLM_API_KEY")
        or env.get("DEEPSEEK_API_KEY")
        or env.get("OPENAI_API_KEY")
        or ""
    ).strip()
    base_url = (env.get("AGENT_LLM_BASE_URL") or default_base).strip().rstrip("/")
    model = (env.get("AGENT_LLM_MODEL") or default_model).strip()
    timeout = float(env.get("AGENT_LLM_TIMEOUT", "30") or 30)
    return LLMSettings(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        timeout=timeout,
    )


class ChatCompletionClient:
    """Minimal OpenAI-compatible chat client.

    ``transport`` exists so tests can exercise request shaping and error
    handling without network access; it defaults to ``requests.post``.
    """

    def __init__(
        self,
        settings: LLMSettings,
        *,
        transport: Callable[..., Any] | None = None,
    ) -> None:
        if not settings.api_key:
            raise LLMError(
                "No API key configured. Set AGENT_LLM_API_KEY (or DEEPSEEK_API_KEY) "
                "in the environment or in .env."
            )
        if not settings.base_url:
            raise LLMError("No base URL configured. Set AGENT_LLM_BASE_URL.")
        if not settings.model:
            raise LLMError("No model configured. Set AGENT_LLM_MODEL.")
        self.settings = settings
        self._transport = transport

    def complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        temperature: float = 0.0,
        response_format: dict[str, str] | None = None,
    ) -> str:
        import requests

        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": list(messages),
            "temperature": temperature,
            "stream": False,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        url = f"{self.settings.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        post = self._transport or requests.post

        try:
            response = post(
                url,
                headers=headers,
                json=payload,
                timeout=self.settings.timeout,
            )
        except Exception as error:  # requests.RequestException and transport fakes
            raise LLMError(f"Provider request failed: {_safe(str(error))}") from error

        status = getattr(response, "status_code", 0)
        if status >= 400:
            detail = _safe(getattr(response, "text", "") or "")
            raise LLMError(f"Provider returned HTTP {status}: {detail}")
        try:
            body = response.json()
        except Exception as error:
            raise LLMError(f"Provider returned non-JSON body: {_safe(str(error))}") from error

        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as error:
            raise LLMError(f"Unexpected provider payload: {_safe(json.dumps(body)[:400])}") from error
        if not isinstance(content, str) or not content.strip():
            raise LLMError("Provider returned an empty message")
        return content

    def complete_tool_call(
        self,
        messages: Sequence[dict[str, str]],
        *,
        tools: list[dict[str, Any]],
        temperature: float = 0.0,
    ) -> dict[str, Any]:
        """Request one message with OpenAI-style function tools enabled.

        The raw assistant message is returned so the planner can validate the
        chosen tool name and arguments before the runtime executes anything.
        """
        import requests

        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": list(messages),
            "temperature": temperature,
            "stream": False,
            "tools": tools,
            "tool_choice": "auto",
        }
        url = f"{self.settings.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        post = self._transport or requests.post

        try:
            response = post(
                url,
                headers=headers,
                json=payload,
                timeout=self.settings.timeout,
            )
        except Exception as error:
            raise LLMError(f"Provider request failed: {_safe(str(error))}") from error

        status = getattr(response, "status_code", 0)
        if status >= 400:
            detail = _safe(getattr(response, "text", "") or "")
            raise LLMError(f"Provider returned HTTP {status}: {detail}")
        try:
            body = response.json()
        except Exception as error:
            raise LLMError(f"Provider returned non-JSON body: {_safe(str(error))}") from error

        try:
            message = body["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as error:
            raise LLMError(f"Unexpected provider payload: {_safe(json.dumps(body)[:400])}") from error
        if not isinstance(message, dict):
            raise LLMError("Provider returned an unexpected assistant message")
        return message

    def stream_complete(
        self,
        messages: Sequence[dict[str, str]],
        *,
        temperature: float = 0.0,
        response_format: dict[str, str] | None = None,
    ) -> Any:
        """Yield content deltas from a streaming chat completion.

        The provider is asked with ``stream: true`` and SSE frames are parsed
        incrementally; ``[DONE]`` ends the stream. Errors raise ``LLMError``.
        """
        import requests

        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": list(messages),
            "temperature": temperature,
            "stream": True,
        }
        if response_format is not None:
            payload["response_format"] = response_format

        url = f"{self.settings.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        post = self._transport or requests.post

        try:
            response = post(
                url,
                headers=headers,
                json=payload,
                timeout=self.settings.timeout,
                stream=True,
            )
        except Exception as error:
            raise LLMError(f"Provider request failed: {_safe(str(error))}") from error

        status = getattr(response, "status_code", 0)
        if status >= 400:
            detail = _safe(getattr(response, "text", "") or "")
            raise LLMError(f"Provider returned HTTP {status}: {detail}")

        def deltas():
            try:
                lines = response.iter_lines(decode_unicode=True)
            except TypeError:
                lines = (line.decode("utf-8") if isinstance(line, bytes) else line
                         for line in response.iter_lines())
            for raw in lines:
                if not raw:
                    continue
                line = raw.strip() if isinstance(raw, str) else str(raw).strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    break
                try:
                    payload_chunk = json.loads(data)
                    delta = payload_chunk["choices"][0]["delta"]
                    content = delta.get("content")
                except (json.JSONDecodeError, KeyError, IndexError, TypeError) as error:
                    raise LLMError(f"Unexpected provider stream frame: {_safe(data[:200])}") from error
                if content:
                    yield content
            close = getattr(response, "close", None)
            if callable(close):
                close()

        return deltas()


SYSTEM_PROMPT = """You are the decision step of a bounded research Agent.

Rules:
- Reply with exactly one JSON object and nothing else.
- To call a tool: {"type": "tool_call", "name": "<tool>", "arguments": {...}}
- To answer: {"type": "final", "content": "<answer>"}
- Only call tools from the catalogue. Arguments must satisfy the tool schema.
- Use the tool results you already have. Do not repeat an identical tool call.
"""


class LLMPlanner:
    """Ask a hosted model for the next Agent action and validate the answer."""

    def __init__(
        self,
        client: ChatCompletionClient,
        tools: Sequence[Any],
        *,
        max_result_chars: int = 1500,
        temperature: float = 0.0,
        on_token: Callable[[str], None] | None = None,
        on_reset: Callable[[], None] | None = None,
        use_tool_calling: bool = False,
    ) -> None:
        self.client = client
        self.tools = list(tools)
        self.max_result_chars = max_result_chars
        self.temperature = temperature
        self.on_token = on_token
        self.on_reset = on_reset
        self.use_tool_calling = use_tool_calling
        self.calls = 0
        self.last_latency_ms = 0.0

    def catalogue(self) -> list[dict[str, Any]]:
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            }
            for tool in self.tools
        ]

    def build_messages(self, state: Any) -> list[dict[str, str]]:
        last_result = state.tool_results[-1] if state.tool_results else None
        if last_result is not None:
            rendered = json.dumps(redact_sensitive(last_result), ensure_ascii=False, default=str)
            if len(rendered) > self.max_result_chars:
                rendered = rendered[: self.max_result_chars] + "…"
        else:
            rendered = "(no tool results yet)"
        user = (
            f"Task: {state.task}\n"
            f"Iteration: {state.iteration + 1} of {state.max_iterations}\n"
            f"Tool catalogue: {json.dumps(self.catalogue(), ensure_ascii=False)}\n"
            f"Previous tool result: {rendered}\n"
            "Decide the next action."
        )
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user},
        ]

    @staticmethod
    def parse_action(content: str) -> dict[str, Any]:
        text = content.strip()
        if text.startswith("```"):
            text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
            text = re.sub(r"\s*```$", "", text).strip()
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as error:
            raise PlannerError(f"Model reply is not JSON: {error}") from error
        if not isinstance(payload, dict):
            raise PlannerError("Model reply must be a JSON object")
        return payload

    def decide(self, state: Any) -> AgentAction:
        messages = self.build_messages(state)
        started = time.perf_counter()
        if self.use_tool_calling:
            action = self._decide_with_tool_calling(messages)
        else:
            content = self._complete_with_retry(messages)
            action = self._to_action(self.parse_action(content))
        self.last_latency_ms = (time.perf_counter() - started) * 1000
        self.calls += 1
        return action

    def tool_definitions(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.input_schema,
                },
            }
            for tool in self.tools
        ]

    def _decide_with_tool_calling(self, messages: list[dict[str, str]]) -> AgentAction:
        message = self.client.complete_tool_call(
            messages,
            tools=self.tool_definitions(),
            temperature=self.temperature,
        )
        tool_calls = message.get("tool_calls") or []
        if tool_calls:
            if len(tool_calls) != 1:
                raise PlannerError("Expected exactly one tool call per decision")
            call = tool_calls[0] if isinstance(tool_calls[0], dict) else {}
            function = call.get("function") or {}
            name = function.get("name")
            raw_arguments = function.get("arguments")
            if isinstance(raw_arguments, str):
                try:
                    arguments = json.loads(raw_arguments or "{}")
                except json.JSONDecodeError as error:
                    raise PlannerError(f"Tool call arguments are not JSON: {error}") from error
            else:
                arguments = raw_arguments or {}
            return self._to_action(
                {"type": "tool_call", "name": name, "arguments": arguments}
            )
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            raise PlannerError("Model reply had no tool call and no content")
        return self._to_action(self.parse_action(content))

    def _complete(self, messages: list[dict[str, str]]) -> str:
        """One provider call; streams token deltas when an ``on_token`` hook exists."""
        if self.on_token is None:
            return self.client.complete(
                messages,
                temperature=self.temperature,
                response_format={"type": "json_object"},
            )
        chunks: list[str] = []
        for delta in self.client.stream_complete(
            messages,
            temperature=self.temperature,
            response_format={"type": "json_object"},
        ):
            chunks.append(delta)
            self.on_token(delta)
        return "".join(chunks)

    def _complete_with_retry(self, messages: list[dict[str, str]]) -> str:
        content = self._complete(messages)
        try:
            self.parse_action(content)
            return content
        except PlannerError as first_error:
            if self.on_reset is not None:
                self.on_reset()
            repair = [
                *messages,
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": (
                        f"That reply could not be parsed ({first_error}). "
                        "Reply again with exactly one JSON object."
                    ),
                },
            ]
            return self._complete(repair)

    def _to_action(self, payload: dict[str, Any]) -> AgentAction:
        kind = payload.get("type") or payload.get("action_type")
        if kind in {"final", "stop"}:
            content = payload.get("content") or payload.get("answer") or ""
            if not isinstance(content, str):
                raise PlannerError("final action requires a string content")
            return AgentAction("final", arguments={"content": content})
        if kind != "tool_call":
            raise PlannerError(f"Unsupported action type from model: {kind!r}")
        name = payload.get("name") or payload.get("tool_name")
        known = {tool.name for tool in self.tools}
        if name not in known:
            raise PlannerError(f"Model called an unknown tool: {name!r}")
        arguments = payload.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise PlannerError("tool_call arguments must be an object")
        return AgentAction("tool_call", name, arguments)
