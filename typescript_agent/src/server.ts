import Fastify, { type FastifyInstance } from "fastify";
import { PassThrough } from "node:stream";
import { TypeScriptAgent, type Planner, type Tool } from "./agent.js";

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

export function buildServer(agentFactory: AgentFactory = createDemoAgent): FastifyInstance {
  const app = Fastify({ logger: true });

  app.get("/health", async () => ({ status: "ok" }));

  app.get("/api/tools", async () => agentFactory().registry.list());

  app.post<{ Body: { task: string } }>(
    "/api/research",
    {
      schema: {
        body: {
          type: "object",
          required: ["task"],
          additionalProperties: false,
          properties: { task: { type: "string", minLength: 1, maxLength: 500 } },
        },
      },
    },
    async (request, reply) => {
      const task = request.body.task.trim();
      if (!task) return reply.code(400).send({ error: "task must not be blank" });

      const stream = new PassThrough();
      let connected = true;
      stream.on("close", () => {
        connected = false;
      });
      const send = (event: unknown) => {
        if (connected) stream.write(`data: ${JSON.stringify(event)}\n\n`);
      };

      reply
        .header("Content-Type", "text/event-stream; charset=utf-8")
        .header("Cache-Control", "no-cache, no-transform")
        .header("Connection", "keep-alive")
        .header("X-Accel-Buffering", "no");

      void agentFactory()
        .run(task, { onEvent: send })
        .then((state) => {
          if (connected) stream.end();
          app.log.info({ status: state.status, iterations: state.iteration }, "research run ended");
        })
        .catch((error: unknown) => {
          send({
            type: "run.failed",
            iterations: 0,
            error: error instanceof Error ? error.message : String(error),
          });
          if (connected) stream.end();
        });

      return reply.send(stream);
    },
  );

  return app;
}
