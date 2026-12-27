# Cloud Deployment

The deployable unit is the container image built from
`typescript_agent/Dockerfile`. It contains the Fastify API, the built React
workspace and the Python Agent runtime. It listens on `HOST` and `PORT` and
exposes:

| Route | Purpose |
| --- | --- |
| `GET /` | Built React workspace (single-page app) |
| `GET /health` | Readiness probe |
| `GET /api/tools` | Tool catalogue (Python runtime when available, otherwise the in-process demo) |
| `GET /api/agent/runtime` | Whether a Python interpreter was found, and which planner it resolved |
| `POST /api/research` | TypeScript demo runtime, streamed over Server-Sent Events |
| `POST /api/agent/run` | Python `ResearchAgent` runtime, numbered SSE events with a replay buffer |
| `GET /api/agent/run/:runId/events?after=<seq>` | Reconnect: replay missed events (or `Last-Event-ID`) then follow the run |
| `POST /api/agent/cancel` | Stop a running Python child and emit `run.cancelled` |
| `POST /api/agent/approve` | Approve or reject the pending tool call of a paused run |

The image is packaged by `typescript_agent/Dockerfile` with the repository root
as build context:

```powershell
docker build -f typescript_agent/Dockerfile -t agent-researcher-api .
docker run --rm -p 3000:3000 agent-researcher-api
```

## Render

`deploy/render.yaml` describes one web service. Connect the repository, select
the blueprint, and let Render build the Docker image (context: repository root,
Dockerfile: `typescript_agent/Dockerfile`). The service must bind to the
platform-provided `PORT`; the blueprint sets `HOST=0.0.0.0` and health checks
`/health`.

`docker compose up --build` runs the same image locally on port 3000.

## Runtime inside the image

The runtime stage installs Python 3, builds a virtualenv from `requirements.txt`
and sets `AGENT_RESEARCHER_ROOT=/app` and
`AGENT_RESEARCHER_PYTHON=/opt/venv/bin/python`, so `GET /api/agent/runtime`
reports the Python runtime as available and the workspace runs the same Python
Agent, approval gate and SQLite knowledge base as local development. The
container serves the built workspace at `/`; a static host is not required.

## Hosted planner

The Agent runs deterministically until a model key is configured. Set
`AGENT_LLM_API_KEY` as a platform secret (plus `AGENT_LLM_PROVIDER`,
`AGENT_LLM_MODEL` when they differ from the DeepSeek defaults) and the same
`POST /api/agent/run` stream is driven by the hosted model. Keep the key in the
platform secret store, never in `deploy/render.yaml`.

## Data and agent boundaries

Run records and the reconnect buffer live in Fastify memory, and a paused
approval lives in the Python child process. A restart ends running runs; there
is no checkpointed durable execution. The SQLite knowledge base is local to the
container, so mount a volume and point `AGENT_KNOWLEDGE_DB` at it to keep
approved notes. A production deployment should move embeddings and run state to
a managed database/object store before using multiple replicas. The agent layer
remains stateless at the HTTP boundary; durable state belongs in the storage
layer and can later be supplied to the optional LangGraph adapter.

No cloud account or credentials are stored in this repository. A deployment is
ready to perform after the service variables and external data store are set.
