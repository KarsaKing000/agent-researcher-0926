# Interview Research Copilot

[![CI](https://github.com/KarsaKing000/agent-researcher-0926/actions/workflows/ci.yml/badge.svg)](https://github.com/KarsaKing000/agent-researcher-0926/actions/workflows/ci.yml)

A prototype for helping job seekers organize company- and role-focused
interview preparation. A candidate submits a topic, follows the Agent run step
by step, and reviews a starter preparation outline with a readiness checklist.

Two runtimes ship in one repository and are wired together:

- **Python `ResearchAgent`** — bounded decision loop, tool governance,
  approval gate for sensitive tools, trace recorder, evaluation harness.
- **Fastify API + React workspace** — the API starts the Python runtime as a
  child process and relays every event to the browser over Server-Sent Events.

The Web workspace defaults to the Python runtime; the in-process TypeScript
demo planner stays available as a dependency-free fallback.

## Architecture

```mermaid
flowchart LR
  UI["React workspace<br/>event timeline + outline"] -->|"POST /api/agent/run"| API["Fastify API"]
  API -->|"spawn: python -m agent_researcher.cli"| AGENT["Python ResearchAgent"]
  AGENT -->|"JSON Lines: one event per step"| API
  API -->|"text/event-stream"| UI
  API -->|"GET /api/agent/runtime"| UI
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

Both runtimes emit the same union, so the workspace has one renderer:

| Event | Payload | Meaning |
| --- | --- | --- |
| `run.started` | `task` | Run accepted, loop begins |
| `decision` | `iteration`, `action` (`tool_call` / `final`) | The planner's next move |
| `tool.started` | `iteration`, `name` | A tool passed the policy and started |
| `tool.completed` | `iteration`, `name`, `durationMs`, `result` | Tool output, already redacted |
| `run.completed` | `iterations`, `answer` | Terminal: final answer |
| `run.failed` | `iterations`, `error` | Terminal: policy, tool or runtime error |
| `run.max_steps` | `iterations`, `answer` | Terminal: bounded loop hit its limit |

## What a run looks like

The Python runtime prints one JSON object per line; the API forwards each line
as an SSE `data:` frame. A real run is reproduced below with the long tool
payloads trimmed:

```text
$ python -m agent_researcher.cli --task "prepare for a platform engineer interview"
{"type":"run.started","task":"prepare for a platform engineer interview"}
{"type":"decision","iteration":1,"action":{"type":"tool_call","name":"research_preview","arguments":{"topic":"prepare for a platform engineer interview"}}}
{"type":"tool.started","iteration":1,"name":"research_preview"}
{"type":"tool.completed","iteration":1,"name":"research_preview","durationMs":0.003,"result":{"summary":"A starter preparation outline for ...","findings":["..."]}}
{"type":"decision","iteration":2,"action":{"type":"tool_call","name":"readiness_check","arguments":{...}}}
{"type":"tool.completed","iteration":2,"name":"readiness_check","durationMs":0.003,"result":{"evidence_items":3,"ready":true,...}}
{"type":"decision","iteration":3,"action":{"type":"final","content":"A starter preparation outline ..."}}
{"type":"run.completed","iterations":3,"answer":"A starter preparation outline ...\n\n- [ ] Confirm the role scope ..."}
```

## Quick start

Python side (a virtualenv with `requirements.txt` is enough):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m agent_researcher.cli --task "prepare for a backend interview"
```

Web side, from `typescript_agent/`:

```powershell
npm install
npm run dev:api   # Fastify on http://127.0.0.1:3000
npm run dev:web   # Vite dev server, proxies /api to the API
```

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
npm test          # 9 tests: Agent SDK, SSE routes, JSONL bridge, planner probe
npm run build
Set-Location ..
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts\run_evaluation.py
```

`tests/test_cli.py` starts the CLI as a child process and asserts the full
event sequence, so the Web integration and the Python runtime are covered by
the same contract. The evaluation command writes `evaluation/report.json` and
`docs/EVALUATION_REPORT.md` using a deterministic local planner.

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

```powershell
Copy-Item .env.example .env      # then fill AGENT_LLM_API_KEY
.\.venv\Scripts\python.exe -m agent_researcher.cli --check-llm
.\.venv\Scripts\python.exe -m agent_researcher.cli --task "prepare for a backend interview"
```

`--check-llm` reports provider, model and latency without printing the key,
while `--planner-info` reports the resolved planner without any network call
(this is what the Web runtime probe uses). `--provider auto` (the default)
means: hosted planner when a key exists, deterministic planner otherwise, so CI
stays offline and reproducible. Force the demo with
`--provider deterministic`.

The contract does not change: the model returns one JSON decision
(`{"type":"tool_call",...}` or `{"type":"final",...}`), the runtime validates it
against the tool catalogue and reports it as the same `decision` event. A tool
the catalogue does not contain, or arguments that fail the JSON Schema check,
end the run with `run.failed` instead of executing anything. Provider errors are
redacted before they reach the trace, the CLI or the SSE stream.

## Scope and honest boundaries

The default planner is deterministic on purpose: the integration, the event
contract, the tool policy and the trace can be exercised without provider
credentials. A hosted planner ships behind the configuration above, but the
tools themselves are still deliberately local — the run does not search the
web or read a production knowledge base, so the answer stays a structured
preparation outline rather than verified company-specific research. The
fetching and RAG modules stay available as separate runtime components; wiring
them into this catalogue is the next step, not a rewrite.

## Deployment

The container image in `typescript_agent/Dockerfile` packages the Fastify API;
`deploy/render.yaml` and `deploy/README.md` cover the Render blueprint. The
React workspace is a static Vite build (`npm run build`). The container does
not include a Python interpreter, so `GET /api/agent/runtime` reports the
Python runtime as unavailable there and the workspace falls back to the
TypeScript demo; adding `python3` plus `agent_researcher/` to the image enables
the Python path without any code change.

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
