# Interview Research Copilot

A prototype for helping job seekers organize company- and role-focused
interview preparation. A candidate can submit a research topic, follow the
Agent run, and review a starter outline in the web workspace.

The Python runtime contains reusable research components: bounded planning,
URL-validated page fetching, a local SQLite knowledge store with hybrid
retrieval, approval for durable writes, tracing, and evaluation. The
TypeScript runtime provides a Fastify API and React workspace that streams run
events over Server-Sent Events.

## Product scenario and current scope

The intended scenario is a candidate preparing for a specific role: organize
research questions, collect notes, and keep the work visible and repeatable.
The current TypeScript web demo uses a deterministic planner and one local
preview tool. It returns a generic preparation outline for the submitted topic;
it does not search the web, call a hosted model, or produce verified company-
specific findings. The Python fetching and knowledge-base components are
available as separate runtime modules and are not connected to that demo API.

This keeps the product framing concrete while making the prototype boundary
clear: the repository demonstrates an Agent workflow and its supporting
runtime, not a live job-market research service.

## Quick start

Run the Python checks:

```powershell
python -m pytest -q
```

Run the TypeScript API and UI from `typescript_agent/`:

```powershell
npm install
npm run dev:api
npm run dev:web
```

Run the production-shaped API container:

```powershell
docker compose up --build
```

The API listens on `http://localhost:3000`; `/health` is the readiness check.
The UI development server proxies `/api` to that address.

## Verification

```powershell
Set-Location typescript_agent
npm run typecheck
npm test
npm run build
Set-Location ..
python scripts\run_evaluation.py
```

The evaluation command writes `evaluation/report.json` and
`docs/EVALUATION_REPORT.md`. It uses a deterministic local planner so changes
to the evaluation pipeline can be checked without API keys.

## Project documents

- [System design](docs/SYSTEM_DESIGN.md)
- [Evaluation report](docs/EVALUATION_REPORT.md)
- [Cloud deployment](deploy/README.md)
- [LangGraph adapter](agent_researcher/langgraph_runtime.py)
- [Resume project description](docs/RESUME_PROJECT.md)
- [Interview preparation](docs/INTERVIEW_PREPARATION.md)
- [Final release checklist](docs/RELEASE_CHECKLIST.md)

LangGraph is optional. Install `requirements-langgraph.txt` when a deployment
needs a graph runtime with persistence or resumable execution; the local
runtime remains the fallback when it is absent.

For a complete local release verification, run
`powershell -ExecutionPolicy Bypass -File scripts/verify_release.ps1`.
