# Agent Runtime: bounded loop, tool approval, event replay

[![CI](https://github.com/KarsaKing000/agent-researcher-0926/actions/workflows/ci.yml/badge.svg)](https://github.com/KarsaKing000/agent-researcher-0926/actions/workflows/ci.yml)

A small, self-built Agent runtime with a browser console. The Python runtime
owns the bounded loop, tool policy, approval state and a numbered event
protocol; the console starts it as a child process, renders every step and
sends the human's approve/reject decision back to the paused process. A
declutter assistant ships as the built-in example task: a mover lists clothes,
books and small appliances and receives a declutter outline, a readiness
checklist and local source identifiers; a note is written only after approval.

Two runtimes ship in one repository and are wired together:

- **Python `ResearchAgent`** — bounded decision loop, tool governance,
  approval gate for sensitive tools, trace recorder, evaluation harness.
- **Fastify API + React workspace** — the API starts the Python runtime as a
  child process, relays every event to the browser over Server-Sent Events, and
  forwards the browser's approve/reject decision back to the paused process.

The example task exercises all of it: a deterministic planner asks for an answer
outline, searches the local SQLite-backed knowledge base (overlapping chunks,
BM25 + hashing-vector hybrid retrieval) **before** writing anything, then stores
a note through a tool that **requires human approval**, builds a readiness
checklist and answers with local source identifiers. The search-before-write
order matters: the chunks shown in the answer already existed (seeded guides or
notes approved in earlier runs), so the run does not retrieve its own write.

## What is custom here

The project is about the runtime, not the prompt; the declutter assistant is only
the sample task. It implements a small Agent
loop with explicit state and step limits, a tool registry with policy and
argument validation, an approval gate that pauses the live process across three
layers (React, Fastify, Python), a local retrieval pipeline, and a numbered
event protocol with replay and cancellation; the same tool registry is exposed
over MCP. The default planner is a
deterministic five-step workflow rather than an autonomous researcher; the
boundaries below say what that does and does not mean.

## Architecture

```mermaid
flowchart LR
  UI["React workspace<br/>event timeline + approval card"] -->|"POST /api/agent/run"| API["Fastify API"]
  UI -->|"POST /api/agent/approve"| API
  API -->|"spawn: python -m agent_researcher.cli --interactive"| AGENT["Python ResearchAgent"]
  AGENT -->|"JSON Lines: one event per step"| API
  API -->|"text/event-stream"| UI
  API -->|"GET /api/agent/runtime"| UI
  API -->|"stdin: approve / reject"| AGENT
```

Inside the Agent the loop is bounded and every tool call passes the security
policy before it runs:

```mermaid
flowchart TD
  START([run.started]) --> DECIDE["LLM decide<br/>(planner)"]
  DECIDE -->|"tool_call"| GUARD{"SecurityPolicy<br/>allow / deny / approve"}
  GUARD -->|denied| FAIL([run.failed])
  GUARD -->|"approval required"| HITL["awaiting_approval<br/>(human gate)"]
  GUARD -->|allowed| TOOL["Tool registry<br/>JSON-Schema checked"]
  TOOL --> RESULT["result marked untrusted"]
  RESULT --> TRACE["TraceRecorder<br/>duration + token estimate"]
  TRACE -->|"iteration < max_steps"| DECIDE
  HITL -->|"approved"| TOOL
  DECIDE -->|"final"| WRITER["Writer"] --> DONE([run.completed])
  DECIDE -->|"step limit"| LIMIT([run.max_steps])
```

## Run event contract

Both runtimes share the planning/tool events; the approval events are emitted
by the Python runtime and rendered by the same workspace:

| Event | Payload | Meaning |
| --- | --- | --- |
| `run.started` | `runId`, `task` | Run accepted, loop begins |
| `token` | `iteration`, `delta` | A streamed model delta (hosted planner, `stream: true`) |
| `token.reset` | `iteration` | Discard the previous partial reply before a retry |
| `decision` | `iteration`, `action` (`tool_call` / `final`) | The planner's next move |
| `tool.started` | `iteration`, `name` | A tool passed the policy and started |
| `tool.completed` | `iteration`, `name`, `durationMs`, `result` | Tool output, already redacted |
| `approval.required` | `runId`, `iteration`, `tool`, `arguments` | A sensitive tool is paused; the browser must decide |
| `approval.resolved` | `runId`, `tool`, `approved` | The browser's decision reached the runtime |
| `run.completed` | `iterations`, `answer` | Terminal: final answer |
| `run.rejected` | `iterations`, `reason` | Terminal: the human rejected the pending tool call |
| `run.cancelled` | `iterations`, `reason` | Terminal: the client cancelled or disconnected too long |
| `run.failed` | `iterations`, `error` | Terminal: policy, tool or runtime error |
| `run.max_steps` | `iterations`, `answer` | Terminal: bounded loop hit its limit |

`token` events appear only when a hosted model is used: the provider is called
with `stream: true`, the CLI relays deltas while they arrive, and the
deterministic planner emits no tokens. The other events are step-level.

### Reconnect, replay and cancel

Every SSE frame carries an `id:`; the API keeps an in-memory buffer per run
(`seq`, event) and the workspace remembers the last id it processed. If the
connection drops, the page reconnects with
`GET /api/agent/run/:runId/events?after=<lastSeq>` (or `Last-Event-ID`), the API
replays only the missed events and then follows the live run. A finished run
can be replayed the same way for a while (`AGENT_RUN_RETENTION_MS`, default 10
minutes).

A run survives a client disconnect for `AGENT_RUN_IDLE_MS` (default 2 minutes,
then it is cancelled); `POST /api/agent/cancel` stops the Python child process
explicitly and emits `run.cancelled`. The workspace exposes a **Cancel run**
button while a run is active.

The Web flow for approval: the child process pauses on stdin and emits
`approval.required`; the Fastify route `POST /api/agent/approve` writes
`approve` or `reject` back to that same process; the SSE stream continues with
`approval.resolved` and the rest of the run. Rejecting stops before the tool
executes and ends with `run.rejected`.

## MCP server

The same four demo tools are exposed over the Model Context Protocol (MCP)
through a stdio JSON-RPC server, with no extra dependency:

```powershell
.\.venv\Scripts\python.exe -m agent_researcher.mcp_server
```

It answers `initialize`, `tools/list` and `tools/call`; point an MCP host at
the command to call `knowledge_search` or `knowledge_store` from another
assistant. The transport is newline-delimited JSON and writes nothing else to
stdout. `tests/test_mcp_demo.py` covers the registry behind the server.

## LangGraph workflow (optional)

`requirements-langgraph.txt` installs LangGraph for an optional StateGraph
runtime. It uses the same planner and tool registry and adds a checkpointer and
an approval interrupt:

```powershell
.\.venv\Scripts\python.exe -m agent_researcher.langgraph_runtime --task "Declutter clothes, books and small appliances before moving"
```

The graph has a `plan` node and a `tool` node with a conditional loop. A tool
that needs approval pauses the graph with `interrupt()`; the caller resumes with
`Command(resume=approve/reject)`, and an in-memory checkpointer keeps the thread
state. The default CLI/Web runtime stays the zero-dependency loop, so LangGraph
is an opt-in adapter.

## What a run looks like

The Python runtime prints one JSON object per line; the API forwards each line
as an SSE `data:` frame. A real run is reproduced below with the long tool
payloads trimmed (the approval line is answered with `approve` on stdin):

```text
$ python -m agent_researcher.cli --task "Declutter clothes, books and small appliances before moving" --interactive
{"type":"run.started","runId":"…","task":"Declutter clothes, books and small appliances before moving"}
{"type":"decision","iteration":1,"action":{"type":"tool_call","name":"research_preview","arguments":{"topic":"Declutter clothes, books and small appliances before moving"}}}
{"type":"tool.started","iteration":1,"name":"research_preview"}
{"type":"tool.completed","iteration":1,"name":"research_preview","durationMs":0.005,"result":{"summary":"…","findings":["…"]}}
{"type":"decision","iteration":2,"action":{"type":"tool_call","name":"knowledge_search","arguments":{"query":"Declutter clothes, books and small appliances before moving","top_k":3}}}
{"type":"tool.started","iteration":2,"name":"knowledge_search"}
{"type":"tool.completed","iteration":2,"name":"knowledge_search","durationMs":1.0,"result":{"results":[{"source":"guide/keep-or-go","lexical_score":2.19,"vector_score":0.19,…}]}}
{"type":"decision","iteration":3,"action":{"type":"tool_call","name":"knowledge_store","arguments":{"text":"…","source":"agent-researcher"}}}
{"type":"approval.required","runId":"…","iteration":3,"tool":"knowledge_store","arguments":{"text":"…"}}
approve
{"type":"approval.resolved","runId":"…","tool":"knowledge_store","approved":true}
{"type":"tool.started","iteration":3,"name":"knowledge_store"}
{"type":"tool.completed","iteration":3,"name":"knowledge_store","durationMs":4.5,"result":{"stored":true,"document_id":"…"}}
{"type":"decision","iteration":4,"action":{"type":"tool_call","name":"readiness_check","arguments":{…}}}
{"type":"tool.started","iteration":4,"name":"readiness_check"}
{"type":"tool.completed","iteration":4,"name":"readiness_check","durationMs":0.004,"result":{"evidence_items":3,"ready":true,…}}
{"type":"decision","iteration":5,"action":{"type":"final","content":"…Retrieved from the local knowledge base (local IDs, not web links):\n- guide/keep-or-go: …"}}
{"type":"run.completed","iterations":5,"answer":"…"}
```

## Quick start

Python side (a virtualenv with `requirements.txt` is enough):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m agent_researcher.cli --task "Declutter clothes, books and small appliances before moving" --interactive
```

The CLI asks for approval on stdin when it reaches `knowledge_store`; type
`approve` or `reject`. Run it in a terminal and the prompt is automatic.

Web side, from `typescript_agent/`:

```powershell
npm install
npm run dev:api   # Fastify on http://127.0.0.1:3000
npm run dev:web   # Vite dev server, proxies /api to the API
npm run build     # then `npm start` serves the built workspace on port 3000
```

The Web run registers four tools: `research_preview`, `readiness_check`,
`knowledge_search` (SQLite knowledge base, overlapping chunks, BM25 + hashing
vector hybrid) and `knowledge_store` (durable write behind the approval gate).
`AGENT_KNOWLEDGE_DB` overrides the database file (default
`.agent-knowledge/demo.sqlite3`, created and seeded on first use). `GET /api/tools`
returns the tools the Python Agent actually registers.

The API resolves the interpreter in this order: `AGENT_RESEARCHER_PYTHON`,
then `.venv`/`venv` in the repository, then `python`/`python3` on `PATH`.
`GET /api/agent/runtime` reports the interpreter **and** the planner it
resolved (`mode`, `provider`, `model`, `configured`) without calling the
provider, so the workspace can label the run as a deterministic demo or as a
hosted model before the first request. The Python runtime is disabled when the
probe fails.

## Verification

```powershell
Set-Location typescript_agent
npm run typecheck
npm test          # 12 tests: Agent SDK, SSE routes, replay/cancel, approval, JSONL bridge, probes, static workspace
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -m pytest -q   # 90 passed, 1 skipped (live provider check)
.\.venv\Scripts\python.exe scripts\run_evaluation.py
```

`tests/test_cli.py` starts the CLI as a child process and asserts the full
event sequence, including the approval pause, the approval grant and the
approval rejection, so the Web integration and the Python runtime are covered
by the same contract. The evaluation command writes `evaluation/report.json`
and `docs/EVALUATION_REPORT.md` using a deterministic local planner.

## Connecting a hosted planner

`build_agent()` uses the deterministic planner until a key is configured; then
the same Agent loop is driven by an OpenAI-compatible chat model (DeepSeek by
default). No code change is required:

| Variable | Default | Meaning |
| --- | --- | --- |
| `AGENT_LLM_PROVIDER` | `deepseek` | `deepseek`, `openai` or `compatible` |
| `AGENT_LLM_API_KEY` | — | provider key (`DEEPSEEK_API_KEY` also accepted) |
| `AGENT_LLM_BASE_URL` | `https://api.deepseek.com` | any OpenAI-compatible base URL |
| `AGENT_LLM_MODEL` | `deepseek-chat` | model id |
| `AGENT_LLM_TIMEOUT` | `30` | request timeout in seconds |
| `AGENT_LLM_TOOL_CALLING` | off | `1` enables native OpenAI-compatible `tool_calls` |

```powershell
Copy-Item .env.example .env      # then fill AGENT_LLM_API_KEY
.\.venv\Scripts\python.exe -m agent_researcher.cli --check-llm
.\.venv\Scripts\python.exe -m agent_researcher.cli --task "Declutter clothes, books and small appliances before moving"
```

`--check-llm` reports provider, model and latency without printing the key,
while `--planner-info` reports the resolved planner without any network call
(this is what the Web runtime probe uses). `--provider auto` (the default)
means: hosted planner when a key exists, deterministic planner otherwise, so CI
stays offline and reproducible. Force the demo with
`--provider deterministic`.

Set `AGENT_LLM_TOOL_CALLING=1` to let the hosted planner use OpenAI-compatible
native tool calling: the client sends the registry as `tools` and accepts one
`tool_calls` entry per iteration, validated against the catalogue like a JSON
decision. That path is non-streaming and emits no `token` events; JSON mode
remains the default so streaming and offline replay behaviour are unchanged.

The contract does not change: the model returns one JSON decision
(`{"type":"tool_call",...}` or `{"type":"final",...}`), the runtime validates it
against the tool catalogue and reports it as the same `decision` event. Provider
calls use `stream: true`; deltas are emitted as `token` events while the reply
arrives (and `token.reset` before a parse-retry), then the parsed action is
reported as `decision`. A tool the catalogue does not contain, or arguments
that fail the JSON Schema check, end the run with `run.failed` instead of
executing anything. Provider errors are redacted before they reach the trace,
the CLI or the SSE stream.

## Scope and honest boundaries

The default planner is deterministic on purpose: the integration, the event
contract, the tool policy, RAG retrieval and the approval gate can be exercised
without provider credentials. A hosted planner ships behind the configuration
above, but it is not configured by default.

- **No live web search.** The run does not search the internet or fetch moving or
  donation pages; the page-fetching module stays available as a separate runtime
  component. Answers are a structured outline from local notes, not verified
  donation or recycling policy.
- **Deterministic workflow by default.** The built-in planner calls a fixed
  sequence of five tools; it is not an autonomous researcher. The hosted
  planner picks between the same tools and validates its choice, but the
  project does not claim open-ended research capability.
- **No durable execution.** Reconnect replay (Fastify) and a paused approval
  (Python) live in memory; a server or container restart ends running runs
  and does not resume them from a checkpoint.
- **Small local knowledge base.** Retrieval reads a local SQLite store seeded
  with a few decluttering notes, plus notes a human approved in earlier runs.
- **Sources are local identifiers.** `guide/keep-or-go` and similar values are
  document IDs in that store, not URLs.
- **Search before write.** The default flow queries the store before writing,
  so the answer does not cite the note the same run just stored. Retrieval
  matching the seeded guides proves the store/retrieval wiring and provenance;
  it is not independent verification of the advice.

## Deployment

The image built from `typescript_agent/Dockerfile` ships the Fastify API, the
React workspace and the Python Agent runtime (Python 3 with a virtualenv built
from `requirements.txt`). The API serves the built workspace at `/`, and
`GET /api/agent/runtime` reports the Python runtime as available, so the
deployed demo runs the same Python Agent, approval gate and SQLite knowledge
base as local development.

```powershell
docker build -f typescript_agent/Dockerfile -t agent-researcher-api .
docker run --rm -p 3000:3000 agent-researcher-api
```

The knowledge database defaults to `/app/.agent-knowledge/demo.sqlite3` inside
the container. Set `AGENT_KNOWLEDGE_DB` to a mounted path to keep approved
notes across container replacements, and set `AGENT_LLM_API_KEY` as a secret to
use the hosted planner. `deploy/render.yaml` and `deploy/README.md` cover the
Render blueprint; `docker compose up --build` runs the same image locally.

## Project documents

- [System design](docs/SYSTEM_DESIGN.md)
- [Evaluation report](docs/EVALUATION_REPORT.md)
- [Cloud deployment](deploy/README.md)
- [LangGraph adapter](agent_researcher/langgraph_runtime.py)
- [Final release checklist](docs/RELEASE_CHECKLIST.md)

LangGraph is optional. Install `requirements-langgraph.txt` when a deployment
needs a graph runtime with persistence or resumable execution; the local
runtime remains the fallback when it is absent.

For a complete local release verification, run
`powershell -ExecutionPolicy Bypass -File scripts/verify_release.ps1`.
