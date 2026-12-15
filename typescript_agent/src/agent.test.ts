import assert from "node:assert/strict";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { test } from "node:test";
import { TypeScriptAgent, type AgentEvent, type Planner, type Tool } from "./agent.js";
import { buildServer } from "./server.js";

test("Agent SDK runs tools, emits events, and returns a final answer", async () => {
  const tool: Tool = {
    name: "echo",
    description: "Return text",
    inputSchema: { type: "object" },
    async run({ value }) {
      return { value };
    },
  };
  const planner: Planner = {
    async decide(state) {
      if (state.toolResults.length === 0) {
        return { type: "tool_call", name: "echo", arguments: { value: "result" } };
      }
      return { type: "final", content: "complete" };
    },
  };
  const events: AgentEvent[] = [];
  const state = await new TypeScriptAgent(planner, [tool]).run("test", {
    onEvent: (event) => events.push(event),
  });

  assert.equal(state.status, "completed");
  assert.equal(state.answer, "complete");
  assert.deepEqual(events.map(({ type }) => type), [
    "run.started",
    "decision",
    "tool.started",
    "tool.completed",
    "decision",
    "run.completed",
  ]);
});

test("Fastify exposes the Python runtime probe", async () => {
  const app = buildServer();
  try {
    const response = await app.inject({ method: "GET", url: "/api/agent/runtime" });
    assert.equal(response.statusCode, 200);
    const payload = response.json() as {
      python: { available: boolean; executable: string };
      planner: { mode: string } | null;
    };
    assert.equal(typeof payload.python.available, "boolean");
    assert.equal(typeof payload.python.executable, "string");
    assert.ok("planner" in payload);
  } finally {
    await app.close();
  }
});

test("Fastify rejects unknown runs for reconnect and cancel", async () => {
  const app = buildServer();
  try {
    const events = await app.inject({ method: "GET", url: "/api/agent/run/nope/events" });
    assert.equal(events.statusCode, 404);

    const cancelled = await app.inject({
      method: "POST",
      url: "/api/agent/cancel",
      payload: { runId: "nope" },
    });
    assert.equal(cancelled.statusCode, 404);
  } finally {
    await app.close();
  }
});

test("Fastify rejects approval for an unknown run", async () => {
  const app = buildServer();
  try {
    const missing = await app.inject({
      method: "POST",
      url: "/api/agent/approve",
      payload: { runId: "no-such-run", approved: true },
    });
    assert.equal(missing.statusCode, 404);

    const invalid = await app.inject({
      method: "POST",
      url: "/api/agent/approve",
      payload: { runId: "x" },
    });
    assert.equal(invalid.statusCode, 400);
  } finally {
    await app.close();
  }
});

test("Fastify streams Agent events and validates research input", async () => {
  const app = buildServer();
  try {
    const invalid = await app.inject({ method: "POST", url: "/api/research", payload: { task: "  " } });
    assert.equal(invalid.statusCode, 400);

    const response = await app.inject({ method: "POST", url: "/api/research", payload: { task: "RAG" } });
    assert.equal(response.statusCode, 200);
    assert.match(response.headers["content-type"] ?? "", /text\/event-stream/);
    assert.match(response.body, /run\.started/);
    assert.match(response.body, /tool\.completed/);
    assert.match(response.body, /run\.completed/);
  } finally {
    await app.close();
  }
});
test("Fastify serves the built workspace without swallowing API 404s", async () => {
  const dir = await mkdtemp(join(tmpdir(), "agent-web-"));
  await writeFile(join(dir, "index.html"), "<!doctype html><title>Workspace</title>");
  const previous = process.env.AGENT_WEB_ROOT;
  process.env.AGENT_WEB_ROOT = dir;
  const app = buildServer();
  try {
    const page = await app.inject({ method: "GET", url: "/" });
    assert.equal(page.statusCode, 200);
    assert.match(String(page.headers["content-type"]), /text\/html/);
    assert.match(page.body, /<title>Workspace<\/title>/);

    const missing = await app.inject({ method: "GET", url: "/api/nope" });
    assert.equal(missing.statusCode, 404);
    const missingAsset = await app.inject({ method: "GET", url: "/assets/nope.js" });
    assert.equal(missingAsset.statusCode, 404);
  } finally {
    if (previous === undefined) delete process.env.AGENT_WEB_ROOT;
    else process.env.AGENT_WEB_ROOT = previous;
    await app.close();
    await rm(dir, { recursive: true, force: true });
  }
});