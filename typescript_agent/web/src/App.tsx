import { useEffect, useRef, useState, type FormEvent } from "react";
import type { AgentEvent } from "../../src/agent.js";

type ToolInfo = { name: string; description: string };

type Runtime = "python" | "typescript";

const runtimes: Array<{ id: Runtime; label: string; detail: string }> = [
  { id: "python", label: "Python Agent", detail: "ResearchAgent runtime, streamed over JSON Lines" },
  { id: "typescript", label: "TypeScript demo", detail: "In-process demo planner" },
];

const eventLabel: Record<AgentEvent["type"], string> = {
  "run.started": "Preparation started",
  token: "Model token",
  "token.reset": "Model output reset",
  decision: "Agent decision",
  "tool.started": "Tool started",
  "tool.completed": "Tool completed",
  "approval.required": "Approval required",
  "approval.resolved": "Approval resolved",
  "run.completed": "Preparation complete",
  "run.rejected": "Run rejected",
  "run.cancelled": "Run cancelled",
  "run.failed": "Preparation failed",
  "run.max_steps": "Step limit reached",
};

function eventDetail(event: AgentEvent): string {
  switch (event.type) {
    case "run.started":
      return event.task;
    case "token":
      return event.delta;
    case "token.reset":
      return `iteration ${event.iteration}`;
    case "decision":
      return event.action.type === "tool_call"
        ? `Call ${event.action.name}`
        : "Prepare final answer";
    case "tool.started":
      return event.name;
    case "tool.completed":
      return `${event.name} in ${Math.round(event.durationMs)} ms`;
    case "approval.required":
      return `${event.tool} (iteration ${event.iteration})`;
    case "approval.resolved":
      return `${event.tool}: ${event.approved ? "approved" : "rejected"}`;
    case "run.completed":
    case "run.max_steps":
      return event.answer;
    case "run.rejected":
    case "run.cancelled":
      return event.reason;
    case "run.failed":
      return event.error;
  }
}

type PendingApproval = {
  runId: string;
  tool: string;
  iteration: number;
  arguments: Record<string, unknown>;
};

type Outcome = "completed" | "failed" | "rejected" | "cancelled" | null;

export function App() {
  const [task, setTask] = useState("");
  const [events, setEvents] = useState<AgentEvent[]>([]);
  const [tools, setTools] = useState<ToolInfo[]>([]);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [answer, setAnswer] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const [apiOnline, setApiOnline] = useState(false);
  const [runtime, setRuntime] = useState<Runtime>("python");
  const [pendingApproval, setPendingApproval] = useState<PendingApproval | null>(null);
  const [deciding, setDeciding] = useState(false);
  const [streamText, setStreamText] = useState("");
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [reconnecting, setReconnecting] = useState(false);
  const runIdRef = useRef<string | null>(null);
  const lastSeqRef = useRef(0);
  const finishedRef = useRef(false);
  const [pythonRuntime, setPythonRuntime] = useState<{
    available: boolean;
    executable: string;
    version?: string;
    error?: string;
  } | null>(null);
  const [planner, setPlanner] = useState<{
    mode: "deterministic" | "llm";
    provider: string;
    model: string;
    configured: boolean;
  } | null>(null);

  useEffect(() => {
    void fetch("/api/agent/runtime")
      .then(async (response) => {
        if (!response.ok) throw new Error("runtime probe failed");
        const payload = (await response.json()) as {
          python: typeof pythonRuntime;
          planner: typeof planner;
        };
        setPythonRuntime(payload.python ?? null);
        setPlanner(payload.planner ?? null);
        if (payload.python && !payload.python.available) setRuntime("typescript");
      })
      .catch(() => setPythonRuntime(null));
  }, []);

  useEffect(() => {
    void fetch("/api/tools")
      .then(async (response) => {
        if (!response.ok) throw new Error("API unavailable");
        setTools((await response.json()) as ToolInfo[]);
        setApiOnline(true);
      })
      .catch(() => setApiOnline(false));
  }, []);

  function handleEvent(agentEvent: AgentEvent): void {
    if (agentEvent.type === "token") {
      setStreamText((current) => current + agentEvent.delta);
      return;
    }
    if (agentEvent.type === "token.reset") {
      setStreamText("");
      return;
    }
    setEvents((current) => [...current, agentEvent]);

    if (agentEvent.type === "decision") setStreamText("");
    if (agentEvent.type === "run.completed" || agentEvent.type === "run.max_steps") {
      setAnswer(agentEvent.answer);
      setOutcome("completed");
      setPendingApproval(null);
      finishedRef.current = true;
    }
    if (agentEvent.type === "run.failed") {
      setError(agentEvent.error);
      setOutcome("failed");
      setPendingApproval(null);
      finishedRef.current = true;
    }
    if (agentEvent.type === "run.rejected") {
      setError(agentEvent.reason);
      setOutcome("rejected");
      setPendingApproval(null);
      finishedRef.current = true;
    }
    if (agentEvent.type === "run.cancelled") {
      setError(agentEvent.reason);
      setOutcome("cancelled");
      setPendingApproval(null);
      finishedRef.current = true;
    }
    if (agentEvent.type === "approval.required") {
      setPendingApproval({
        runId: agentEvent.runId,
        tool: agentEvent.tool,
        iteration: agentEvent.iteration,
        arguments: agentEvent.arguments,
      });
    }
    if (agentEvent.type === "approval.resolved") setPendingApproval(null);
  }

  async function readSse(
    response: Response,
    onEvent: (event: AgentEvent) => void,
  ): Promise<void> {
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
        let id: string | undefined;
        let data: string | undefined;
        for (const line of frame.split("\n")) {
          if (line.startsWith("id:")) id = line.slice(3).trim();
          else if (line.startsWith("data:")) data = line.slice(5).trim();
        }
        if (id !== undefined && Number.isFinite(Number(id))) {
          lastSeqRef.current = Math.max(lastSeqRef.current, Number(id));
        }
        if (data) onEvent(JSON.parse(data) as AgentEvent);
      }
      if (done) break;
    }
  }

  async function startResearch(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!task.trim() || running) return;
    setEvents([]);
    setAnswer(null);
    setError(null);
    setOutcome(null);
    setPendingApproval(null);
    setStreamText("");
    setActiveRunId(null);
    setReconnecting(false);
    runIdRef.current = null;
    lastSeqRef.current = 0;
    finishedRef.current = false;
    setRunning(true);

    const isPython = runtime === "python";
    try {
      const endpoint = isPython ? "/api/agent/run" : "/api/research";
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ task: task.trim() }),
      });
      if (!response.ok) {
        const detail = (await response.json()) as { error?: string };
        throw new Error(detail.error ?? `Request failed (${response.status})`);
      }
      if (isPython) {
        const id = response.headers.get("x-run-id");
        if (id) {
          runIdRef.current = id;
          setActiveRunId(id);
        }
      }

      let streamError: unknown = null;
      try {
        await readSse(response, handleEvent);
      } catch (caught) {
        streamError = caught;
      }

      if (isPython && runIdRef.current) {
        // Reconnect with the last seen event id; the API replays anything missed.
        for (let attempt = 0; attempt < 6 && !finishedRef.current; attempt += 1) {
          setReconnecting(true);
          await new Promise((resolve) => setTimeout(resolve, 1000 * 2 ** Math.min(attempt, 4)));
          try {
            const resumed = await fetch(
              `/api/agent/run/${runIdRef.current}/events?after=${lastSeqRef.current}`,
            );
            if (!resumed.ok) continue;
            await readSse(resumed, handleEvent);
          } catch {
            // network still down: back off and try again
          }
        }
        setReconnecting(false);
        if (!finishedRef.current) {
          setError(
            streamError instanceof Error
              ? streamError.message
              : "Connection lost and the run could not be resumed.",
          );
        }
      } else if (streamError) {
        throw streamError;
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setRunning(false);
      setActiveRunId(null);
      setReconnecting(false);
    }
  }

  async function decideApproval(approved: boolean) {
    if (!pendingApproval || deciding) return;
    setDeciding(true);
    try {
      const response = await fetch("/api/agent/approve", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ runId: pendingApproval.runId, approved }),
      });
      if (!response.ok) {
        const detail = (await response.json().catch(() => ({}))) as { error?: string };
        throw new Error(detail.error ?? `Approval failed (${response.status})`);
      }
      setPendingApproval(null);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setDeciding(false);
    }
  }

  async function cancelRun() {
    const runId = runIdRef.current;
    if (!runId) return;
    try {
      await fetch("/api/agent/cancel", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ runId }),
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Interview Research Copilot home">
          <span className="brand-mark" aria-hidden="true">IR</span>
          <span>Interview Research Copilot</span>
        </a>
        <div className="service-state" aria-live="polite">
          <span className={`service-dot ${apiOnline ? "online" : "offline"}`} />
          {apiOnline ? "API connected" : "API unavailable"}
        </div>
      </header>

      <main>
        <section className="workspace-heading">
          <div>
            <p className="eyebrow">INTERVIEW PREPARATION</p>
            <h1>Interview Research Copilot</h1>
            <p className="subheading">Build a preparation outline and follow the Agent run.</p>
          </div>
          <div className="tool-count"><span>{tools.length}</span> tools available</div>
        </section>

        <section className="workspace-grid" aria-label="Research workspace">
          <form className="task-panel" onSubmit={startResearch}>
            <div className="runtime-switch" role="group" aria-label="Agent runtime">
              {runtimes.map((option) => {
                const unavailable = option.id === "python" && pythonRuntime?.available === false;
                return (
                  <button
                    key={option.id}
                    type="button"
                    className={`runtime-option ${runtime === option.id ? "selected" : ""}`}
                    aria-pressed={runtime === option.id}
                    title={unavailable ? "Python runtime is not available on this host" : option.detail}
                    onClick={() => setRuntime(option.id)}
                    disabled={running || unavailable}
                  >
                    {option.label}
                  </button>
                );
              })}
            </div>
            {pythonRuntime?.available === false && (
              <p className="runtime-hint">
                Python runtime unavailable ({pythonRuntime.executable}). Start the project virtualenv
                or set <code>AGENT_RESEARCHER_PYTHON</code> to use the Python Agent.
              </p>
            )}
            {pythonRuntime?.available && planner && (
              <p className="runtime-hint planner-hint">
                Planner:{" "}
                <code>
                  {planner.mode === "llm"
                    ? `${planner.provider} · ${planner.model}`
                    : "deterministic demo"}
                </code>
                {planner.mode === "llm"
                  ? ""
                  : " — set AGENT_LLM_API_KEY to drive the same loop with a hosted model"}
              </p>
            )}
            <label htmlFor="research-topic">Company, role, or interview topic</label>
            <textarea
              id="research-topic"
              rows={5}
              maxLength={500}
              placeholder="For example: prepare for a backend engineer interview at Example Co."
              value={task}
              onChange={(change) => setTask(change.target.value)}
              disabled={running}
            />
            <div className="form-footer">
              <span>{task.length}/500</span>
              <button className="run-button" type="submit" disabled={!task.trim() || running || !apiOnline}>
                {running ? "Preparing..." : "Build preparation outline"}
              </button>
            </div>
          </form>

          <section className="activity-panel" aria-labelledby="activity-title" aria-live="polite">
            <div className="section-title-row">
              <h2 id="activity-title">Agent activity</h2>
              <div className="activity-controls">
                {running && activeRunId && (
                  <button type="button" className="cancel-button" onClick={() => void cancelRun()}>
                    Cancel run
                  </button>
                )}
                <span className={`run-state ${running ? "active" : ""}`}>
                  {running
                    ? pendingApproval
                      ? "WAITING APPROVAL"
                      : reconnecting
                        ? "RECONNECTING"
                        : "RUNNING"
                    : events.length
                      ? "FINISHED"
                      : "IDLE"}
                </span>
              </div>
            </div>
            {pendingApproval && (
              <div className="approval-panel" role="alertdialog" aria-label="Tool approval">
                <p>
                  <strong>Approval required:</strong> <code>{pendingApproval.tool}</code>{" "}
                  (iteration {pendingApproval.iteration})
                </p>
                <pre>{JSON.stringify(pendingApproval.arguments, null, 2)}</pre>
                <div className="approval-actions">
                  <button
                    type="button"
                    className="approve-button"
                    onClick={() => void decideApproval(true)}
                    disabled={deciding}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="reject-button"
                    onClick={() => void decideApproval(false)}
                    disabled={deciding}
                  >
                    Reject
                  </button>
                </div>
              </div>
            )}
            {streamText && (
              <div className="stream-block" aria-live="polite">
                <span className="stream-label">Model output (streaming)</span>
                <pre>{streamText}</pre>
              </div>
            )}
            {events.length === 0 ? (
              <p className="empty-state">Run events will appear here when preparation starts.</p>
            ) : (
              <ol className="event-list">
                {events.map((item, index) => (
                  <li className="event-row" key={`${item.type}-${index}`}>
                    <span
                      className={`event-marker ${
                        item.type.includes("failed") ||
                        item.type === "run.rejected" ||
                        item.type === "run.cancelled"
                          ? "failed"
                          : item.type === "approval.required"
                            ? "pending"
                            : ""
                      }`}
                    />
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
          <section
            className={`result-section ${outcome === "failed" ? "has-error" : ""}`}
            aria-labelledby="result-title"
          >
            <div className="section-title-row">
              <h2 id="result-title">
                {outcome === "failed"
                  ? "Run error"
                  : outcome === "rejected"
                    ? "Run rejected"
                    : outcome === "cancelled"
                      ? "Run cancelled"
                      : "Preparation outline"}
              </h2>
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
          <p className="scope-hint">
            Local knowledge base only: seeded guides plus approved notes. Search results are local
            document IDs (e.g. <code>guide/backend</code>), not web links. This demo does not search
            the live web.
          </p>
        </section>
      </main>
    </div>
  );
}
