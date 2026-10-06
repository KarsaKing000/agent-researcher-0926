# Cloud Deployment

The deployable unit is the TypeScript Fastify API in `typescript_agent/`. It
listens on `HOST` and `PORT`, exposes `/health`, `/api/tools`, and the streamed
`/api/research` endpoint, and is packaged by `typescript_agent/Dockerfile`.

## Render

`render.yaml` describes one web service. Connect the repository, select the
blueprint, and let Render build the Docker image. The service must bind to the
platform-provided `PORT`; the blueprint sets `HOST=0.0.0.0` and health checks
`/health`.

The React UI remains a static Vite artifact (`npm run build`). It can be served
by a static host with `/api` configured to the API service URL. For a single
machine, `docker compose up --build` runs the API locally on port 3000.

## Data and agent boundaries

The demo API keeps the planner and tool registry in process memory. The Python
RAG memory is SQLite-backed for local work, so a production deployment should
move embeddings and run state to a managed database/object store before using
multiple replicas. The agent layer remains stateless at the HTTP boundary;
durable state belongs in the storage layer and can later be supplied to the
optional LangGraph adapter.

No cloud account or credentials are stored in this repository. A deployment is
ready to perform after the service variables and external data store are set.
