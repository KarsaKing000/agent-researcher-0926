import { spawn, type ChildProcessWithoutNullStreams } from "node:child_process";
import { existsSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { createInterface } from "node:readline";
import { fileURLToPath } from "node:url";
import type { AgentEvent } from "./agent.js";

export type PythonAgentOptions = {
  task: string;
  maxSteps?: number;
  runId?: string;
  interactive?: boolean;
  onChild?: (child: ChildProcessWithoutNullStreams) => void;
  pythonExecutable?: string;
  rootDir?: string;
  timeoutMs?: number;
  onEvent: (event: AgentEvent) => void;
};

export type PythonAgentResult = {
  exitCode: number | null;
  failed: boolean;
};

export type PythonRuntimeInfo = {
  available: boolean;
  executable: string;
  version?: string;
  error?: string;
};

const EVENT_TYPES = new Set<AgentEvent["type"]>([
  "run.started",
  "token",
  "token.reset",
  "decision",
  "tool.started",
  "tool.completed",
  "approval.required",
  "approval.resolved",
  "run.completed",
  "run.rejected",
  "run.cancelled",
  "run.failed",
  "run.max_steps",
]);

const TERMINAL_TYPES = new Set<AgentEvent["type"]>([
  "run.completed",
  "run.rejected",
  "run.cancelled",
  "run.failed",
  "run.max_steps",
]);

/** Parse one JSON Lines record from the Python runtime, ignoring noise. */
export function parseAgentEventLine(line: string): AgentEvent | undefined {
  const trimmed = line.trim();
  if (!trimmed.startsWith("{")) return undefined;
  let value: unknown;
  try {
    value = JSON.parse(trimmed);
  } catch {
    return undefined;
  }
  if (typeof value !== "object" || value === null) return undefined;
  const type = (value as { type?: unknown }).type;
  if (typeof type !== "string" || !EVENT_TYPES.has(type as AgentEvent["type"])) {
    return undefined;
  }
  return value as AgentEvent;
}

/** Repository root that contains both `agent_researcher/` and `typescript_agent/`. */
export function resolveAgentRoot(moduleUrl: string = import.meta.url): string {
  const configured = process.env.AGENT_RESEARCHER_ROOT;
  if (configured && configured.trim()) return resolve(configured.trim());
  // <root>/typescript_agent/dist/src/python-agent.js -> <root>
  return resolve(dirname(fileURLToPath(moduleUrl)), "../../..");
}

/** Prefer the repository virtualenv, then a Python executable on PATH. */
export function resolvePythonExecutable(rootDir: string = resolveAgentRoot()): string {
  const configured = process.env.AGENT_RESEARCHER_PYTHON;
  if (configured && configured.trim()) return configured.trim();
  const candidates =
    process.platform === "win32"
      ? [
          join(rootDir, ".venv", "Scripts", "python.exe"),
          join(rootDir, "venv", "Scripts", "python.exe"),
        ]
      : [
          join(rootDir, ".venv", "bin", "python"),
          join(rootDir, "venv", "bin", "python"),
        ];
  for (const candidate of candidates) {
    if (existsSync(candidate)) return candidate;
  }
  return process.platform === "win32" ? "python" : "python3";
}

/** Check once whether the configured interpreter can be started. */
export function probePython(
  executable: string = resolvePythonExecutable(),
  timeoutMs = 5_000,
): Promise<PythonRuntimeInfo> {
  return new Promise<PythonRuntimeInfo>((resolveProbe) => {
    let settled = false;
    const finish = (info: PythonRuntimeInfo): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolveProbe(info);
    };

    const child = spawn(executable, ["--version"], { windowsHide: true });
    let output = "";
    const timer = setTimeout(() => {
      child.kill();
      finish({ available: false, executable, error: "timed out probing the interpreter" });
    }, timeoutMs);

    child.on("error", (error: Error) => {
      finish({ available: false, executable, error: error.message });
    });
    child.stdout?.on("data", (chunk: Buffer) => {
      output += chunk.toString("utf8");
    });
    child.stderr?.on("data", (chunk: Buffer) => {
      output += chunk.toString("utf8");
    });
    child.on("close", (exitCode: number | null) => {
      const version = output.trim();
      finish(
        exitCode === 0
          ? { available: true, executable, version: version || undefined }
          : {
              available: false,
              executable,
              error: version || `exited with code ${exitCode}`,
            },
      );
    });
  });
}

export type PlannerInfo = {
  ok: boolean;
  mode: "deterministic" | "llm";
  provider: string;
  model: string;
  baseUrl: string;
  configured: boolean;
};

/** Ask the Python runtime which planner `build_agent()` would select. */
export function probePlanner(
  executable: string = resolvePythonExecutable(),
  rootDir: string = resolveAgentRoot(),
  timeoutMs = 8_000,
): Promise<PlannerInfo | null> {
  return new Promise<PlannerInfo | null>((resolveProbe) => {
    let settled = false;
    const finish = (info: PlannerInfo | null): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolveProbe(info);
    };

    const child = spawn(executable, ["-m", "agent_researcher.cli", "--planner-info"], {
      cwd: rootDir,
      windowsHide: true,
    });
    let output = "";
    const timer = setTimeout(() => {
      child.kill();
      finish(null);
    }, timeoutMs);

    child.on("error", () => finish(null));
    child.stdout?.on("data", (chunk: Buffer) => {
      output += chunk.toString("utf8");
    });
    child.on("close", (exitCode: number | null) => {
      if (exitCode !== 0) return finish(null);
      const line = output
        .split("\n")
        .map((entry) => entry.trim())
        .find((entry) => entry.startsWith("{"));
      if (!line) return finish(null);
      try {
        const parsed = JSON.parse(line) as PlannerInfo;
        finish(parsed && typeof parsed.mode === "string" ? parsed : null);
      } catch {
        finish(null);
      }
    });
  });
}

export type PythonToolInfo = {
  name: string;
  description: string;
};

/** Ask the Python runtime for the tools its Agent registers. */
export function listPythonTools(
  executable: string = resolvePythonExecutable(),
  rootDir: string = resolveAgentRoot(),
  timeoutMs = 8_000,
): Promise<PythonToolInfo[] | null> {
  return new Promise<PythonToolInfo[] | null>((resolveTools) => {
    let settled = false;
    const finish = (tools: PythonToolInfo[] | null): void => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolveTools(tools);
    };

    const child = spawn(executable, ["-m", "agent_researcher.cli", "--describe"], {
      cwd: rootDir,
      windowsHide: true,
    });
    let output = "";
    const timer = setTimeout(() => {
      child.kill();
      finish(null);
    }, timeoutMs);

    child.on("error", () => finish(null));
    child.stdout?.on("data", (chunk: Buffer) => {
      output += chunk.toString("utf8");
    });
    child.on("close", (exitCode: number | null) => {
      if (exitCode !== 0) return finish(null);
      try {
        const parsed = JSON.parse(output.trim()) as {
          tools?: Array<{ name?: unknown; description?: unknown }>;
        };
        const tools = (parsed.tools ?? [])
          .filter((tool) => typeof tool.name === "string")
          .map((tool) => ({
            name: String(tool.name),
            description: String(tool.description ?? ""),
          }));
        finish(tools);
      } catch {
        finish(null);
      }
    });
  });
}

/**
 * Run the Python Agent once and forward every protocol event to `onEvent`.
 *
 * The child process writes one JSON object per line; anything else on stdout is
 * ignored, and stderr is kept only to explain a non-zero exit.
 */
export function runPythonAgent(options: PythonAgentOptions): Promise<PythonAgentResult> {
  const root = options.rootDir ?? resolveAgentRoot();
  const python = options.pythonExecutable ?? resolvePythonExecutable(root);
  const args = ["-m", "agent_researcher.cli", "--task", options.task];
  if (options.maxSteps !== undefined) args.push("--max-steps", String(options.maxSteps));
  if (options.runId !== undefined) args.push("--run-id", options.runId);
  if (options.interactive) args.push("--interactive");
  const timeoutMs = options.timeoutMs ?? Number(process.env.AGENT_RUN_TIMEOUT_MS ?? 120_000);

  return new Promise<PythonAgentResult>((resolveResult) => {
    const child = spawn(python, args, {
      cwd: root,
      env: { ...process.env, PYTHONUNBUFFERED: "1", PYTHONIOENCODING: "utf-8" },
      windowsHide: true,
    });
    options.onChild?.(child);

    let stderr = "";
    let failed = false;
    let terminal = false;
    let settled = false;
    let timer: NodeJS.Timeout | undefined;

    const finish = (exitCode: number | null): void => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolveResult({ exitCode, failed });
    };

    const deliver = (event: AgentEvent): void => {
      if (event.type === "run.failed") failed = true;
      if (TERMINAL_TYPES.has(event.type)) terminal = true;
      options.onEvent(event);
    };

    timer = setTimeout(() => {
      stderr += `\nTimed out after ${timeoutMs} ms`;
      child.kill();
    }, timeoutMs);

    child.on("error", (error: Error) => {
      deliver({
        type: "run.failed",
        iterations: 0,
        error: `Failed to start ${python}: ${error.message}`,
      });
      finish(null);
    });

    child.stderr?.on("data", (chunk: Buffer) => {
      stderr += chunk.toString("utf8");
      if (stderr.length > 4000) stderr = stderr.slice(-4000);
    });

    if (child.stdout) {
      createInterface({ input: child.stdout }).on("line", (line) => {
        const event = parseAgentEventLine(line);
        if (event) deliver(event);
      });
    }

    child.on("close", (exitCode: number | null) => {
      if (!terminal) {
        const detail = stderr.trim().slice(-500) || "no stderr output";
        deliver({
          type: "run.failed",
          iterations: 0,
          error:
            exitCode === 0
              ? "Python agent finished without a terminal event"
              : `Python agent exited with code ${exitCode}: ${detail}`,
        });
      }
      finish(exitCode);
    });
  });
}
