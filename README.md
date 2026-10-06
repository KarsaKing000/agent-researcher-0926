# Agent Researcher

Agent Researcher is a provider-independent research agent with Python and
TypeScript runtimes. The Python side contains planning, tools, security, RAG
memory, tracing, and evaluation. The TypeScript side exposes a Fastify API and
React UI with Server-Sent Events.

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
