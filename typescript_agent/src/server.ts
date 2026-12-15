import Fastify, { type FastifyInstance, type FastifyReply } from "fastify";
import { randomUUID } from "node:crypto";
import { PassThrough } from "node:stream";
import type { ChildProcessWithoutNullStreams } from "node:child_process";
import { TypeScriptAgent, type Planner, type Tool } from "./agent.js";
import {
  listPythonTools,
  probePlanner,
  probePython,
  runPythonAgent,
} from "./python-agent.js";

export type AgentFactory = () => TypeScriptAgent;

const researchTool: Tool = {
  name: "research_preview",
  description: "Create a deterministic starter outline for an interview research topic.",
  inputSchema: {
    type: "object",
    properties: { topic: { type: "string", description: "Company, role, or interview topic" } },
    required: ["topic"],
    additionalProperties: false,
  },
  async run({ topic }) {
    const value = String(topic);
    return {
      summary: `A starter preparation outline for ${value}.`,
      findings: [
        "Clarify the target company, role, and interview focus.",
        "Check company and role claims against current independent sources.",
        "Keep source links beside notes for later review.",
      ],
    };
  },
};

class DemoPlanner implements Planner {
  async decide(state: Parameters<Planner["decide"]>[0]) {
    if (state.toolResults.length === 0) {
      return {
        type: "tool_call" as const,
        name: researchTool.name,
        arguments: { topic: state.task },
      };
    }
    const result = state.toolResults.at(-1) as { summary: string; findings: string[] };
    return {
      type: "final" as const,
      content: `${result.summary}\n\n${result.findings.map((item) => `- ${item}`).join("\n")}`,
    };
  }
}

export function createDemoAgent(): TypeScriptAgent {
  return new TypeScriptAgent(new DemoPlanner(), [researchTool]);
}

type StreamBridge = {
  stream: PassThrough;
  send: (event: unknown) => void;
  close: () => void;
};

function openEventStream(reply: FastifyReply): StreamBridge {
  const stream = new PassThrough();
  let connected = true;
  stream.on("close", () => {
    connected = false;
  });
  reply
    .header("Content-Type", "text/event-stream; charset=utf-8")
    .header("Cache-Control", "no-cache, no-transform")
    .header("Connection", "keep-alive")
    .header("X-Accel-Buffering", "no");
  return {
    stream,
    send: (event) => {
      if (connected) stream.write(`data: ${JSON.stringify(event)}\n\n`);
    },
    close: () => {
      if (connected) stream.end();
    },
  };
}

const runBodySchema = {
  type: "object",
  required: ["task"],
  additionalProperties: false,
  properties: {
    task: { type: "string", minLength: 1, maxLength: 500 },
    maxSteps: { type: "integer", minimum: 1, maximum: 12 },
  },
} as const;

export function buildServer(agentFactory: AgentFactory = createDemoAgent): FastifyInstance {
  const app = Fastify({ logger: true });
  const activeRuns = new Map<string, ChildProcessWithoutNullStreams>();

  app.get("/health", async () => ({ status: "ok" }));

  // Prefer the tools the Python Agent actually registers; fall back to the
  // in-process demo registry when the interpreter is missing.
  app.get("/api/tools", async () => {
    const python = await probePython();
    if (python.available) {
      const tools = await listPythonTools();
      if (tools && tools.length > 0) return tools;
    }
    return agentFactory().registry.list();
  });

  // The workspace asks once whether the Python runtime is usable before
  // offering it, so a container without python3 degrades to the TypeScript demo.
  // The planner probe reports which planner the runtime resolved (deterministic
  // demo or a hosted model) without calling the provider.
  app.get("/api/agent/runtime", async () => {
    const python = await probePython();
    const planner = python.available ? await probePlanner() : null;
    return { python, planner };
  });

  app.post<{ Body: { task: string } }>(
    "/api/research",
    { schema: { body: runBodySchema } },
    async (request, reply) => {
      const task = request.body.task.trim();
      if (!task) return reply.code(400).send({ error: "task must not be blank" });

      const bridge = openEventStream(reply);
      void agentFactory()
        .run(task, { onEvent: bridge.send })
        .then((state) => {
          bridge.close();
          app.log.info({ status: state.status, iterations: state.iteration }, "research run ended");
        })
        .catch((error: unknown) => {
          bridge.send({
            type: "run.failed",
            iterations: 0,
            error: error instanceof Error ? error.message : String(error),
          });
          bridge.close();
        });

      return reply.send(bridge.stream);
    },
  );

  // The Python runtime owns the Agent loop; this route relays its events over SSE.
  // A tool that needs approval pauses the child process on stdin until
  // POST /api/agent/approve sends "approve" or "reject".
  app.post<{ Body: { task: string; maxSteps?: number } }>(
    "/api/agent/run",
    { schema: { body: runBodySchema } },
    async (request, reply) => {
      const task = request.body.task.trim();
      if (!task) return reply.code(400).send({ error: "task must not be blank" });

      const runId = randomUUID();
      const bridge = openEventStream(reply);
      bridge.stream.once("close", () => {
        const child = activeRuns.get(runId);
        if (child) {
          activeRuns.delete(runId);
          child.kill();
        }
      });

      void runPythonAgent({
        task,
        maxSteps: request.body.maxSteps,
        runId,
        interactive: true,
        onEvent: bridge.send,
        onChild: (child) => {
          activeRuns.set(runId, child);
          child.once("close", () => {
            if (activeRuns.get(runId) === child) activeRuns.delete(runId);
          });
        },
      })
        .then((result) => {
          app.log.info(
            { exitCode: result.exitCode, failed: result.failed },
            "python agent run ended",
          );
          bridge.close();
        })
        .catch((error: unknown) => {
          bridge.send({
            type: "run.failed",
            iterations: 0,
            error: error instanceof Error ? error.message : String(error),
          });
          bridge.close();
        });

      return reply.send(bridge.stream);
    },
  );

  app.post<{ Body: { runId: string; approved: boolean } }>(
    "/api/agent/approve",
    {
      schema: {
        body: {
          type: "object",
          required: ["runId", "approved"],
          additionalProperties: false,
          properties: {
            runId: { type: "string", minLength: 1, maxLength: 80 },
            approved: { type: "boolean" },
          },
        },
      },
    },
    async (request, reply) => {
      const child = activeRuns.get(request.body.runId);
      if (!child || child.exitCode !== null) {
        return reply.code(404).send({ error: "unknown or already finished run" });
      }
      child.stdin?.write(`${request.body.approved ? "approve" : "reject"}\n`);
      return { ok: true };
    },
  );

  return app;
}
