# Agent Runtime Console: TypeScript Demo

This folder contains the Node.js API, a provider-independent Agent SDK, and a
React console for the Agent runtime. The console accepts a task topic, displays
run events over Server-Sent Events (SSE) and ships an interview-preparation
example task.

The default planner and preview tool are deterministic local stubs. They
return a generic preparation outline without searching the web, calling a
hosted model, or reading the separate Python knowledge store. See the root
README for the full prototype scope.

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

After `npm run build`, `npm start` serves both the API and the built workspace
(from `dist/web`) on `http://127.0.0.1:3000`.

## Verify and build

```powershell
npm run typecheck
npm test
npm run build
```

The demo Agent uses a deterministic local research tool. Replace its `Planner`
and tools with provider-backed implementations when connecting a real model.
