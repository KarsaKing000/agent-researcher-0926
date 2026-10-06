# T66 Final Release

## Release contents

- Previous implementation baseline: `f914cb1 feat: complete T59-T63 runtime deployment and evaluation`
- T64-T66 release commit: the commit created with this release checklist; verify it with `git log -1`
- API image: `agent-researcher-agent-api:latest`
- Local API: `http://localhost:3000`
- Health endpoint: `GET /health`
- Compose definition: `docker-compose.yml`
- Cloud blueprint: `deploy/render.yaml`
- Architecture: `docs/SYSTEM_DESIGN.md`
- Evaluation: `docs/EVALUATION_REPORT.md`

## Reproduce locally

```powershell
git clone <repository-url>
Set-Location agent-researcher
docker compose build agent-api
docker compose up -d agent-api
Invoke-WebRequest http://localhost:3000/health
```

Expected health response:

```json
{"status":"ok"}
```

## Verification record

- Python: `60 passed`.
- TypeScript: `npm run typecheck`, `npm test`, and `npm run build` passed.
- Evaluation: `3/3`, 100% pass rate.
- Docker: image built successfully with Node 24 Alpine, then container health
  check passed and `/health` returned HTTP 200.

## Release notes

This release is a reproducible local/API demo. Cloud deployment still requires
the user's cloud account, service variables, and an external durable data store
for multi-replica RAG workloads. No credentials are committed.
