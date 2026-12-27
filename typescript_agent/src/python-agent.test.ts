import assert from "node:assert/strict";
import { test } from "node:test";
import type { AgentEvent } from "./agent.js";
import {
  parseAgentEventLine,
  probePlanner,
  resolveAgentRoot,
  resolvePythonExecutable,
  runPythonAgent,
} from "./python-agent.js";

test("parseAgentEventLine accepts protocol events and ignores noise", () => {
  const event = parseAgentEventLine(
    '{"type":"decision","iteration":1,"action":{"type":"tool_call","name":"research_preview","arguments":{"topic":"RAG"}}}',
  );
  assert.equal(event?.type, "decision");

  assert.equal(parseAgentEventLine(""), undefined);
  assert.equal(parseAgentEventLine("Starting the agent..."), undefined);
  const approval = parseAgentEventLine(
    '{"type":"approval.required","runId":"r1","iteration":2,"tool":"knowledge_store","arguments":{"text":"note"}}',
  );
  assert.equal(approval?.type, "approval.required");
  const rejected = parseAgentEventLine(
    '{"type":"run.rejected","iterations":2,"reason":"Human rejected tool call"}',
  );
  assert.equal(rejected?.type, "run.rejected");
  const token = parseAgentEventLine('{"type":"token","iteration":3,"delta":"{\\"type\\":"}');
  assert.equal(token?.type, "token");
  const cancelled = parseAgentEventLine(
    '{"type":"run.cancelled","iterations":2,"reason":"Cancelled by the client"}',
  );
  assert.equal(cancelled?.type, "run.cancelled");
  assert.equal(parseAgentEventLine('{"type":"unknown.event"}'), undefined);
  assert.equal(parseAgentEventLine('{"no":"type"}'), undefined);
  assert.equal(parseAgentEventLine("{not json"), undefined);
});

test("resolveAgentRoot honours the environment override", () => {
  process.env.AGENT_RESEARCHER_ROOT = process.cwd();
  try {
    assert.equal(resolveAgentRoot(), process.cwd());
  } finally {
    delete process.env.AGENT_RESEARCHER_ROOT;
  }
});

test("resolvePythonExecutable honours the environment override", () => {
  process.env.AGENT_RESEARCHER_PYTHON = "custom-python";
  try {
    assert.equal(resolvePythonExecutable(), "custom-python");
  } finally {
    delete process.env.AGENT_RESEARCHER_PYTHON;
  }
});

test("probePlanner returns null when the runtime is missing", async () => {
  const planner = await probePlanner("dsh-missing-python-for-test", process.cwd(), 5_000);
  assert.equal(planner, null);
});

test("runPythonAgent reports a clear failure when the runtime is missing", async () => {
  const events: AgentEvent[] = [];
  const result = await runPythonAgent({
    task: "RAG",
    pythonExecutable: "dsh-missing-python-for-test",
    onEvent: (event) => events.push(event),
  });

  assert.equal(result.failed, true);
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "run.failed");
  assert.match((events[0] as { error: string }).error, /Failed to start/);
});

test("runPythonAgent reports a non-zero exit with stderr context", async () => {
  const events: AgentEvent[] = [];
  const result = await runPythonAgent({
    task: "RAG",
    pythonExecutable: process.execPath,
    onEvent: (event) => events.push(event),
    timeoutMs: 20_000,
  });

  assert.equal(result.failed, true);
  const failure = events.at(-1);
  assert.equal(failure?.type, "run.failed");
  assert.match((failure as { error: string }).error, /exited with code/);
});
