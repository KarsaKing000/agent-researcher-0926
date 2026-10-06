import { useEffect, useState, type FormEvent } from "react";
import type { AgentEvent } from "../../src/agent.js";

type ToolInfo = { name: string; description: string };

const eventLabel: Record<AgentEvent["type"], string> = {
  "run.started": "Research started",
  decision: "Agent decision",
  "tool.started": "Tool started",
  "tool.completed": "Tool completed",
  "run.completed": "Research complete",
  "run.failed": "Research failed",
  "run.max_steps": "Step limit reached",
};

function eventDetail(event: AgentEvent): string {
  switch (event.type) {
    case "run.started":
      return event.task;
    case "decision":
      return event.action.type === "tool_call"
        ? `Call ${event.action.name}`
        : "Prepare final answer";
    case "tool.started":
      return event.name;
    case "tool.completed":
      return `${event.name} in ${Math.round(event.durationMs)} ms`;
    case "run.completed":
    case "run.max_steps":
      return event.answer;
    case "run.failed":
      return event.error;
  }
}

export function App() {
  const [task, setTask] = useState("");
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState<string | null>(null);
  const [apiOnline, setApiOnline] = useState(false);

  useEffect(() => {
    void fetch("/api/tools")
      .then(async (response) => {
        if (!response.ok) throw new Error("API unavailable");
        setTools((await response.json()) as ToolInfo[]);
        setApiOnline(true);
      })
      .catch(() => setApiOnline(false));
  }, []);

  async function startResearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!task.trim() || running) return;
    setEvents([]);
    setAnswer(null);
    setError(null);
    setRunning(true);

    try {
      const response = await fetch("/api/research", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task: task.trim() }),
      });
      if (!response.ok) {
        const detail = (await response.json()) as { error?: string };
        throw new Error(detail.error ?? `Request failed (${response.status})`);
      }
      if (!response.body) throw new Error("Streaming response is unavailable");

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      while (true) {
        const { done, value } = await reader.read();
        buffer += decoder.decode(value, { stream: !done });
        const frames = buffer.split("\n\n");
        buffer = frames.pop() ?? "";
        for (const frame of frames) {
          const dataLine = frame.split("\n").find((line) => line.startsWith("data: "));
          if (!dataLine) continue;
          const agentEvent = JSON.parse(dataLine.slice(6)) as AgentEvent;
          setEvents((current) => [...current, agentEvent]);
          if (agentEvent.type === "run.completed" || agentEvent.type === "run.max_steps") {
            setAnswer(agentEvent.answer);
          }
          if (agentEvent.type === "run.failed") setError(agentEvent.error);
        }
        if (done) break;
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Agent Researcher home">
          <span className="brand-mark" aria-hidden="true">AR</span>
          <span>Agent Researcher</span>
        </a>
        <div className="service-state" aria-live="polite">
          <span className={`service-dot ${apiOnline ? "online" : "offline"}`} />
          {apiOnline ? "API connected" : "API unavailable"}
        </div>
      </header>

      <main>
        <section className="workspace-heading">
          <div>
            <p className="eyebrow">RESEARCH WORKSPACE</p>
            <h1>Agent Researcher</h1>
            <p className="subheading">Run a topic through the research agent and follow each step.</p>
          </div>
          <div className="tool-count"><span>{tools.length}</span> tools available</div>
        </section>

        <section className="workspace-grid" aria-label="Research workspace">
          <form className="task-panel" onSubmit={startResearch}>
            <label htmlFor="research-topic">Research topic</label>
            <textarea
              id="research-topic"
              rows={5}
              maxLength={500}
              placeholder="For example: how retrieval-augmented generation works"
              value={task}
              onChange={(change) => setTask(change.target.value)}
              disabled={running}
            />
            <div className="form-footer">
              <span>{task.length}/500</span>
              <button className="run-button" type="submit" disabled={!task.trim() || running || !apiOnline}>
                {running ? "Researching..." : "Start research"}
              </button>
            </div>
          </form>

          <section className="activity-panel" aria-labelledby="activity-title" aria-live="polite">
            <div className="section-title-row">
              <h2 id="activity-title">Agent activity</h2>
              <span className={`run-state ${running ? "active" : ""}`}>
                {running ? "RUNNING" : events.length ? "FINISHED" : "IDLE"}
              </span>
            </div>
            {events.length === 0 ? (
              <p className="empty-state">Steps will appear here when a run starts.</p>
            ) : (
              <ol className="event-list">
                {events.map((item, index) => (
                  <li className="event-row" key={`${item.type}-${index}`}>
                    <span className={`event-marker ${item.type.includes("failed") ? "failed" : ""}`} />
                    <div>
                      <strong>{eventLabel[item.type]}</strong>
                      <p>{eventDetail(item)}</p>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </section>
        </section>

        {(answer || error) && (
          <section className={`result-section ${error ? "has-error" : ""}`} aria-labelledby="result-title">
            <div className="section-title-row">
              <h2 id="result-title">{error ? "Run error" : "Research result"}</h2>
            </div>
            <pre>{error ?? answer}</pre>
          </section>
        )}

        <section className="available-tools" aria-labelledby="tools-title">
          <div className="section-title-row">
            <h2 id="tools-title">Available tools</h2>
            <span>{tools.length}</span>
          </div>
          {tools.length === 0 ? (
            <p className="empty-state">No tools are currently exposed by the API.</p>
          ) : (
            <ul>
              {tools.map((tool) => (
                <li key={tool.name}><code>{tool.name}</code><span>{tool.description}</span></li>
              ))}
            </ul>
          )}
        </section>
      </main>
    </div>
  );
}
