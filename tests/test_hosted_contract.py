"""Contract test: a fake OpenAI-compatible server drives the real CLI.

This is the interface guarantee that does not need a real key: the CLI is
started as a child process exactly as the Fastify API starts it, the provider
is a local HTTP server, and the emitted event stream must match the Web
contract step by step.
"""

from __future__ import annotations

import http.server
import json
import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REPLIES = [
    json.dumps(
        {
            "type": "tool_call",
            "name": "research_preview",
            "arguments": {"topic": "Declutter clothes, books and small appliances before moving"},
        }
    ),
    json.dumps(
        {
            "type": "tool_call",
            "name": "readiness_check",
            "arguments": {
                "topic": "Declutter clothes, books and small appliances before moving",
                "findings": ["a", "b", "c"],
            },
        }
    ),
    json.dumps({"type": "final", "content": "Model answer: outline plus checklist."}),
]


class FakeProvider(http.server.BaseHTTPRequestHandler):
    replies: list[str] = []
    requests: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - http.server API
        length = int(self.headers.get("content-length", "0"))
        body = json.loads(self.rfile.read(length) or b"{}")
        self.__class__.requests.append(
            {"auth": self.headers.get("authorization", ""), "body": body}
        )
        reply = self.__class__.replies.pop(0) if self.__class__.replies else REPLIES[-1]
        if body.get("stream"):
            chunks = [reply[i : i + 16] for i in range(0, len(reply), 16)]
            frames = [
                "data: "
                + json.dumps({"choices": [{"delta": {"content": chunk}}]})
                + "\n\n"
                for chunk in chunks
            ]
            frames.append("data: [DONE]\n\n")
            payload = "".join(frames).encode("utf-8")
            self.send_response(200)
            self.send_header("content-type", "text/event-stream")
            self.send_header("content-length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        payload = json.dumps({"choices": [{"message": {"content": reply}}]}).encode("utf-8")
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args) -> None:  # keep pytest output clean
        return


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_cli_is_driven_by_an_openai_compatible_provider(tmp_path) -> None:
    FakeProvider.replies = list(REPLIES)
    FakeProvider.requests = []
    port = _free_port()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), FakeProvider)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    environment = {
        **os.environ,
        "AGENT_LLM_PROVIDER": "compatible",
        "AGENT_LLM_BASE_URL": f"http://127.0.0.1:{port}",
        "AGENT_LLM_API_KEY": "sk-contract-test",
        "AGENT_LLM_MODEL": "contract-model",
        "AGENT_LLM_TIMEOUT": "10",
        "AGENT_KNOWLEDGE_DB": str(tmp_path / "knowledge.sqlite3"),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONPATH": str(ROOT),
    }
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "agent_researcher.cli",
                "--task",
                "Declutter clothes, books and small appliances before moving",
                "--provider",
                "compatible",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=environment,
            timeout=120,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result.returncode == 0, result.stderr
    events = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    kinds = [event["type"] for event in events]
    non_token = [kind for kind in kinds if kind != "token"]

    assert non_token == [
        "run.started",
        "decision",
        "tool.started",
        "tool.completed",
        "decision",
        "tool.started",
        "tool.completed",
        "decision",
        "run.completed",
    ]
    # The provider is asked with stream=true and its deltas are emitted as token events.
    tokens = [event for event in events if event["type"] == "token"]
    assert tokens, "expected streamed token events"
    assert all(event["iteration"] >= 1 for event in tokens)
    rebuilt = "".join(event["delta"] for event in tokens)
    assert "research_preview" in rebuilt and "Model answer" in rebuilt

    non_token_events = [event for event in events if event["type"] != "token"]
    # Decisions come from the provider, not from the deterministic planner.
    assert non_token_events[1]["action"]["name"] == "research_preview"
    assert non_token_events[4]["action"]["name"] == "readiness_check"
    assert non_token_events[8]["answer"] == "Model answer: outline plus checklist."
    # And the provider really received three authenticated streaming chat requests.
    assert len(FakeProvider.requests) == 3
    assert FakeProvider.requests[0]["auth"] == "Bearer sk-contract-test"
    assert FakeProvider.requests[0]["body"]["model"] == "contract-model"
    assert FakeProvider.requests[0]["body"]["response_format"] == {"type": "json_object"}
    assert FakeProvider.requests[0]["body"]["stream"] is True
