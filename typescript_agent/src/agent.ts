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
  run: (args: Record<string, unknown>) => Promise<unknown>;
};

export type AgentState = {
  task: string;
  messages: Array<{ role: string; content: unknown }>;
  toolResults: unknown[];
  finished: boolean;
  answer?: string;
};

export interface Planner {
  decide(state: AgentState): Promise<AgentAction>;
}

export class TypeScriptAgent {
  private readonly tools = new Map<string, Tool>();

  constructor(private readonly planner: Planner, tools: Tool[] = []) {
    for (const tool of tools) this.tools.set(tool.name, tool);
  }

  async run(task: string, maxSteps = 8): Promise<AgentState> {
    const state: AgentState = {
      task,
      messages: [],
      toolResults: [],
      finished: false,
    };

    for (let step = 0; step < maxSteps && !state.finished; step += 1) {
      const action = await this.planner.decide(state);
      state.messages.push({ role: "assistant", content: action });

      if (action.type === "final") {
        state.answer = action.content;
        state.finished = true;
        break;
      }

      const tool = this.tools.get(action.name);
      if (!tool) throw new Error(`Unknown tool: ${action.name}`);
      const result = await tool.run(action.arguments);
      state.toolResults.push(result);
      state.messages.push({ role: "tool", content: result });
    }

    if (!state.finished) {
      state.answer = "Agent stopped after reaching the step limit.";
      state.finished = true;
    }
    return state;
  }
}
