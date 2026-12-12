import Fastify, { type FastifyInstance, type FastifyReply } from "fastify";
import { PassThrough } from "node:stream";
import { TypeScriptAgent, type Planner, type Tool } from "./agent.js";
import { probePlanner, probePython, runPythonAgent } from "./python-agent.js";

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

  app.get("/health", async () => ({ status: "ok" }));

  app.get("/api/tools", async () => agentFactory().registry.list());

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
  app.post<{ Body: { task: string; maxSteps?: number } }>(
    "/api/agent/run",
    { schema: { body: runBodySchema } },
    async (request, reply) => {
      const task = request.body.task.trim();
      if (!task) return reply.code(400).send({ error: "task must not be blank" });

      const bridge = openEventStream(reply);
      void runPythonAgent({ task, maxSteps: request.body.maxSteps, onEvent: bridge.send })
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

  return app;
}
