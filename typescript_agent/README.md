# TypeScript Agent Researcher

This folder contains the Node.js API, a provider-independent Agent SDK, and a
React interface for viewing Agent events over Server-Sent Events (SSE).

## Run locally

Install dependencies once:

```powershell
npm install
```

Start the API and UI in separate terminals:

```powershell
npm run dev:api
npm run dev:web
```

Open the Vite URL printed by the second command. The UI proxies `/api` to the
Fastify server on port 3000.

## Verify and build

```powershell
npm run typecheck
npm test
npm run build
```

The demo Agent uses a deterministic local research tool. Replace its `Planner`
and tools with provider-backed implementations when connecting a real model.
