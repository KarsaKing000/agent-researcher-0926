import Fastify, { type FastifyInstance, type FastifyReply } from "fastify";
import { randomUUID } from "node:crypto";
import { existsSync, statSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { dirname, extname, join, resolve, sep } from "node:path";
import { PassThrough } from "node:stream";
import type { ChildProcessWithoutNullStreams } from "node:child_process";
import { fileURLToPath } from "node:url";
import { TypeScriptAgent, type AgentEvent, type Planner, type Tool } from "./agent.js";
import {
  listPythonTools,
  probePlanner,
  probePython,
  runPythonAgent,
} from "./python-agent.js";

const STATIC_TYPES: Record<string, string> = {
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json",
  ".svg": "image/svg+xml",
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".ico": "image/x-icon",
  ".woff2": "font/woff2",
};

export type AgentFactory = () => TypeScriptAgent;

const researchTool: Tool = {
  name: "research_preview",
  description: "Create a deterministic starter outline for the built-in interview-preparation example task.",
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

const TERMINAL_TYPES = new Set<AgentEvent["type"]>([
  "run.completed",
  "run.rejected",
  "run.cancelled",
  "run.failed",
  "run.max_steps",
]);

type RunEntry = { seq: number; event: AgentEvent };
type RunListener = (entry: RunEntry) => void;

type RunRecord = {
  id: string;
  seq: number;
  events: RunEntry[];
  listeners: Set<RunListener>;
  done: boolean;
  child?: ChildProcessWithoutNullStreams;
  lastIteration: number;
  idleTimer?: NodeJS.Timeout;
  cleanupTimer?: NodeJS.Timeout;
};

type StreamBridge = {
  stream: PassThrough;
  send: (seq: number, event: AgentEvent) => void;
  close: () => void;
};

function openSse(reply: FastifyReply): StreamBridge {
  const stream = new PassThrough();
  let connected = true;
  const heartbeat = setInterval(() => {
    if (connected) stream.write(": ping\n\n");
  }, 15_000);
  heartbeat.unref?.();
  stream.on("close", () => {
    connected = false;
    clearInterval(heartbeat);
  });
  reply
    .header("Content-Type", "text/event-stream; charset=utf-8")
    .header("Cache-Control", "no-cache, no-transform")
    .header("Connection", "keep-alive")
    .header("X-Accel-Buffering", "no");
  return {
    stream,
    send: (seq, event) => {
      if (connected) stream.write(`id: ${seq}\ndata: ${JSON.stringify(event)}\n\n`);
    },
    close: () => {
      if (connected) stream.end();
    },
  };
}

function openEventStream(reply: FastifyReply): {
  stream: PassThrough;
  send: (event: unknown) => void;
  close: () => void;
} {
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

const runIdSchema = {
  type: "object",
  required: ["runId"],
  additionalProperties: false,
  properties: { runId: { type: "string", minLength: 1, maxLength: 80 } },
} as const;

export function buildServer(agentFactory: AgentFactory = createDemoAgent): FastifyInstance {
  const app = Fastify({ logger: true });
  const runs = new Map<string, RunRecord>();
  // The image serves the built workspace; in development Vite does and proxies /api.
  const webRoot = process.env.AGENT_WEB_ROOT
    ? resolve(process.env.AGENT_WEB_ROOT)
    : resolve(dirname(fileURLToPath(import.meta.url)), "../web");
  const idleMs = Number(process.env.AGENT_RUN_IDLE_MS ?? 120_000);
  const retentionMs = Number(process.env.AGENT_RUN_RETENTION_MS ?? 600_000);

  const scheduleCleanup = (run: RunRecord): void => {
    if (run.cleanupTimer) clearTimeout(run.cleanupTimer);
    run.cleanupTimer = setTimeout(() => {
      if (run.done) runs.delete(run.id);
    }, retentionMs);
    run.cleanupTimer.unref?.();
  };

  const cancelRun = (run: RunRecord, reason: string): void => {
    if (run.done) return;
    run.done = true;
    if (run.idleTimer) clearTimeout(run.idleTimer);
    const entry: RunEntry = {
      seq: run.seq + 1,
      event: { type: "run.cancelled", iterations: run.lastIteration, reason },
    };
    run.seq = entry.seq;
    run.events.push(entry);
    for (const listener of run.listeners) listener(entry);
    run.child?.kill();
    scheduleCleanup(run);
  };

  const publish = (run: RunRecord, event: AgentEvent): void => {
    if (run.done) return;
    if ("iteration" in event && typeof event.iteration === "number") {
      run.lastIteration = event.iteration;
    }
    const entry: RunEntry = { seq: run.seq + 1, event };
    run.seq = entry.seq;
    run.events.push(entry);
    for (const listener of run.listeners) listener(entry);
    if (TERMINAL_TYPES.has(event.type)) {
      run.done = true;
      if (run.idleTimer) clearTimeout(run.idleTimer);
      scheduleCleanup(run);
    }
  };

  /** Replay buffered events after `afterSeq`, then follow live ones. */
  const attach = (run: RunRecord, reply: FastifyReply, afterSeq: number): StreamBridge => {
    const bridge = openSse(reply);
    let closed = false;
    const detach = (): void => {
      if (closed) return;
      closed = true;
      run.listeners.delete(listener);
      if (!run.done && run.listeners.size === 0) {
        if (run.idleTimer) clearTimeout(run.idleTimer);
        run.idleTimer = setTimeout(() => {
          if (run.listeners.size === 0 && !run.done) {
            cancelRun(run, "Client disconnected");
          }
        }, idleMs);
        run.idleTimer.unref?.();
      }
    };
    const listener: RunListener = (entry) => {
      bridge.send(entry.seq, entry.event);
      if (TERMINAL_TYPES.has(entry.event.type)) {
        bridge.close();
        detach();
      }
    };

    // Replay everything the client has not seen yet. This is what a reconnect
    // with Last-Event-ID / ?after= relies on.
    const replay = run.events.filter((entry) => entry.seq > afterSeq);
    for (const entry of replay) {
      bridge.send(entry.seq, entry.event);
      if (TERMINAL_TYPES.has(entry.event.type)) {
        bridge.close();
        detach();
        return bridge;
      }
    }
    if (run.done) {
      bridge.close();
      detach();
      return bridge;
    }
    if (run.idleTimer) clearTimeout(run.idleTimer);
    run.listeners.add(listener);
    bridge.stream.once("close", detach);
    return bridge;
  };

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

      // The in-process TypeScript demo keeps the original single-stream shape.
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

  // The Python runtime owns the Agent loop. This route starts a run, streams
  // numbered events (id:) and keeps a buffer so a reconnect can replay what was
  // missed. The run survives a client disconnect for `idleMs` and can be
  // cancelled explicitly.
  app.post<{ Body: { task: string; maxSteps?: number } }>(
    "/api/agent/run",
    { schema: { body: runBodySchema } },
    async (request, reply) => {
      const task = request.body.task.trim();
      if (!task) return reply.code(400).send({ error: "task must not be blank" });

      const runId = randomUUID();
      const run: RunRecord = {
        id: runId,
        seq: 0,
        events: [],
        listeners: new Set(),
        done: false,
        lastIteration: 0,
      };
      runs.set(runId, run);
      reply.header("X-Run-Id", runId);
      const bridge = attach(run, reply, 0);

      void runPythonAgent({
        task,
        maxSteps: request.body.maxSteps,
        runId,
        interactive: true,
        onEvent: (event) => publish(run, event),
        onChild: (child) => {
          run.child = child;
        },
      })
        .then((result) => {
          app.log.info(
            { exitCode: result.exitCode, failed: result.failed },
            "python agent run ended",
          );
          if (!run.done) {
            publish(run, {
              type: "run.failed",
              iterations: run.lastIteration,
              error: result.failed
                ? "Python agent failed"
                : "Python agent finished without a terminal event",
            });
          }
        })
        .catch((error: unknown) => {
          publish(run, {
            type: "run.failed",
            iterations: run.lastIteration,
            error: error instanceof Error ? error.message : String(error),
          });
        });

      return reply.send(bridge.stream);
    },
  );

  // Reconnect endpoint: replay buffered events after ?after= (or Last-Event-ID)
  // and continue with live events; works for a finished run too.
  app.get<{ Params: { runId: string }; Querystring: { after?: string } }>(
    "/api/agent/run/:runId/events",
    async (request, reply) => {
      const run = runs.get(request.params.runId);
      if (!run) return reply.code(404).send({ error: "unknown run" });
      const headerId = request.headers["last-event-id"];
      const raw = request.query.after ?? (typeof headerId === "string" ? headerId : "0");
      const afterSeq = Number.isFinite(Number(raw)) ? Math.max(0, Number(raw)) : 0;
      reply.header("X-Run-Id", run.id);
      const bridge = attach(run, reply, afterSeq);
      return reply.send(bridge.stream);
    },
  );

  app.post<{ Body: { runId: string } }>(
    "/api/agent/cancel",
    { schema: { body: runIdSchema } },
    async (request, reply) => {
      const run = runs.get(request.body.runId);
      if (!run) return reply.code(404).send({ error: "unknown run" });
      if (run.done) return { ok: true, alreadyFinished: true };
      cancelRun(run, "Cancelled by the client");
      return { ok: true };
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
      const run = runs.get(request.body.runId);
      const child = run?.child;
      if (!run || !child || run.done || child.exitCode !== null) {
        return reply.code(404).send({ error: "unknown or already finished run" });
      }
      child.stdin?.write(`${request.body.approved ? "approve" : "reject"}\n`);
      return { ok: true };
    },
  );

  app.setNotFoundHandler(async (request, reply) => {
    if (request.method === "GET") {
      const path = request.url.split("?")[0] ?? "/";
      const indexFile = join(webRoot, "index.html");
      if (!path.startsWith("/api/") && path !== "/health" && existsSync(indexFile)) {
        const candidate = resolve(webRoot, `.${path}`);
        const inside = candidate === webRoot || candidate.startsWith(webRoot + sep);
        if (inside && existsSync(candidate) && statSync(candidate).isFile()) {
          return reply
            .header("Content-Type", STATIC_TYPES[extname(candidate).toLowerCase()] ?? "application/octet-stream")
            .send(await readFile(candidate));
        }
        // Client-side routes fall back to the single-page app shell.
        if (extname(path) === "") {
          return reply.type("text/html; charset=utf-8").send(await readFile(indexFile));
        }
      }
    }
    return reply.code(404).send({ error: "not found" });
  });

  return app;
}
