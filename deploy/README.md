# Cloud Deployment

The deployable unit is the TypeScript Fastify API in `typescript_agent/`. It
listens on `HOST` and `PORT` and exposes:

| Route | Purpose |
| --- | --- |
| `GET /health` | Readiness probe |
| `GET /api/tools` | Tool catalogue (Python runtime when available, otherwise the in-process demo) |
| `GET /api/agent/runtime` | Whether a Python interpreter was found, and which planner it resolved |
| `POST /api/research` | TypeScript demo runtime, streamed over Server-Sent Events |
| `POST /api/agent/run` | Python `ResearchAgent` runtime, numbered SSE events with a replay buffer |
| `GET /api/agent/run/:runId/events?after=<seq>` | Reconnect: replay missed events (or `Last-Event-ID`) then follow the run |
| `POST /api/agent/cancel` | Stop a running Python child and emit `run.cancelled` |
| `POST /api/agent/approve` | Approve or reject the pending tool call of a paused run |

The image is packaged by `typescript_agent/Dockerfile`.

## Render

`deploy/render.yaml` describes one web service. Connect the repository, select
the blueprint, and let Render build the Docker image. The service must bind to
the platform-provided `PORT`; the blueprint sets `HOST=0.0.0.0` and health checks
`/health`.

The React UI remains a static Vite artifact (`npm run build`). It can be served
by a static host with `/api` configured to the API service URL. For a single
machine, `docker compose up --build` runs the API locally on port 3000.

## Python runtime inside a container

The API image contains Node.js only, so `GET /api/agent/runtime` reports
`available: false` there and the workspace falls back to the TypeScript demo.
To run the Python Agent in a container, extend the image:

```dockerfile
FROM node:24-alpine
RUN apk add --no-cache python3 py3-pip
WORKDIR /app
COPY requirements.txt ./
RUN python3 -m pip install --no-cache-dir --break-system-packages -r requirements.txt
COPY agent_researcher ./agent_researcher
COPY typescript_agent/package*.json ./typescript_agent/
RUN npm ci --omit=dev --prefix typescript_agent
COPY --from=build /app/dist ./typescript_agent/dist
ENV AGENT_RESEARCHER_PYTHON=python3
CMD ["node", "typescript_agent/dist/src/main.js"]
```

`AGENT_RESEARCHER_PYTHON` takes precedence over the repository virtualenv when
the API resolves the interpreter, so no code change is required.

## Hosted planner

The Agent runs deterministically until a model key is configured. Set
`AGENT_LLM_API_KEY` as a platform secret (plus `AGENT_LLM_PROVIDER`,
`AGENT_LLM_MODEL` when they differ from the DeepSeek defaults) and the same
`POST /api/agent/run` stream is driven by the hosted model. Keep the key in the
platform secret store, never in `deploy/render.yaml`.

## Data and agent boundaries

The demo API keeps the planner and tool registry in process memory. The Python
RAG memory is SQLite-backed for local work, so a production deployment should
move embeddings and run state to a managed database/object store before using
multiple replicas. The agent layer remains stateless at the HTTP boundary;
durable state belongs in the storage layer and can later be supplied to the
optional LangGraph adapter.

No cloud account or credentials are stored in this repository. A deployment is
ready to perform after the service variables and external data store are set.
