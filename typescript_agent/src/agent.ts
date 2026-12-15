export type ToolCall = {
  type: "tool_call";
  name: string;
  arguments: Record<string, unknown>;
};

export type FinalAnswer = {
  type: "final";
  content: string;
};

export type AgentAction = ToolCall | FinalAnswer;

export type Tool = {
  name: string;
  description: string;
  inputSchema: Record<string, unknown>;
  run: (args: Record<string, unknown>) => Promise<unknown>;
};

export type AgentStatus = "running" | "completed" | "failed" | "max_steps";

export type AgentState = {
  task: string;
  messages: Array<{ role: string; content: unknown }>;
  toolResults: unknown[];
  finished: boolean;
  status: AgentStatus;
  iteration: number;
  answer?: string;
  error?: string;
};

export type AgentEvent =
  | { type: "run.started"; task: string; runId?: string }
  | { type: "token"; iteration: number; delta: string }
  | { type: "token.reset"; iteration: number }
  | { type: "decision"; iteration: number; action: AgentAction }
  | { type: "tool.started"; iteration: number; name: string }
  | { type: "tool.completed"; iteration: number; name: string; durationMs: number; result: unknown }
  | {
      type: "approval.required";
      runId: string;
      iteration: number;
      tool: string;
      arguments: Record<string, unknown>;
    }
  | { type: "approval.resolved"; runId: string; tool: string; approved: boolean }
  | { type: "run.completed"; iterations: number; answer: string }
  | { type: "run.rejected"; iterations: number; reason: string }
  | { type: "run.cancelled"; iterations: number; reason: string }
  | { type: "run.failed"; iterations: number; error: string }
  | { type: "run.max_steps"; iterations: number; answer: string };

export type AgentRunOptions = {
  maxSteps?: number;
  onEvent?: (event: AgentEvent) => void;
};

export interface Planner {
  decide(state: AgentState): Promise<AgentAction>;
}

export class ToolRegistry {
  private readonly tools = new Map<string, Tool>();

  register(tool: Tool): void {
    if (!tool.name.trim()) throw new Error("Tool name cannot be empty");
    if (this.tools.has(tool.name)) throw new Error(`Tool already registered: ${tool.name}`);
    this.tools.set(tool.name, tool);
  }

  get(name: string): Tool | undefined {
    return this.tools.get(name);
  }

  list(): Array<Pick<Tool, "name" | "description" | "inputSchema">> {
    return [...this.tools.values()].map(({ name, description, inputSchema }) => ({
      name,
      description,
      inputSchema,
    }));
  }

  async call(name: string, arguments_: Record<string, unknown>): Promise<unknown> {
    const tool = this.get(name);
    if (!tool) throw new Error(`Unknown tool: ${name}`);
    return tool.run(arguments_);
  }
}

export class TypeScriptAgent {
  readonly registry = new ToolRegistry();

  constructor(private readonly planner: Planner, tools: Tool[] = []) {
    for (const tool of tools) this.registry.register(tool);
  }

  async run(task: string, options: AgentRunOptions = {}): Promise<AgentState> {
    const maxSteps = options.maxSteps ?? 8;
    if (!Number.isInteger(maxSteps) || maxSteps < 1) {
      throw new RangeError("maxSteps must be a positive integer");
    }

    const state: AgentState = {
      task,
      messages: [],
      toolResults: [],
      finished: false,
      status: "running",
      iteration: 0,
    };
    const emit = options.onEvent ?? (() => undefined);
    emit({ type: "run.started", task });

    while (!state.finished && state.iteration < maxSteps) {
      state.iteration += 1;
      let action: AgentAction;
      try {
        action = await this.planner.decide(state);
      } catch (error) {
        return this.fail(state, error, emit);
      }
      state.messages.push({ role: "assistant", content: action });
      emit({ type: "decision", iteration: state.iteration, action });

      if (action.type === "final") {
        state.answer = action.content;
        state.status = "completed";
        state.finished = true;
        emit({ type: "run.completed", iterations: state.iteration, answer: action.content });
        return state;
      }

      emit({ type: "tool.started", iteration: state.iteration, name: action.name });
      const startedAt = performance.now();
      try {
        const result = await this.registry.call(action.name, action.arguments);
        state.toolResults.push(result);
        state.messages.push({ role: "tool", content: result });
        emit({
          type: "tool.completed",
          iteration: state.iteration,
          name: action.name,
          durationMs: performance.now() - startedAt,
          result,
        });
      } catch (error) {
        return this.fail(state, error, emit);
      }
    }

    state.status = "max_steps";
    state.finished = true;
    state.answer = "Agent stopped after reaching the step limit.";
    emit({ type: "run.max_steps", iterations: state.iteration, answer: state.answer });
    return state;
  }

  private fail(state: AgentState, error: unknown, emit: (event: AgentEvent) => void): AgentState {
    const message = error instanceof Error ? error.message : String(error);
    state.status = "failed";
    state.finished = true;
    state.error = message;
    emit({ type: "run.failed", iterations: state.iteration, error: message });
    return state;
  }
}
