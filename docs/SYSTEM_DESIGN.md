# System Design

## Architecture

```mermaid
flowchart LR
    Browser[React + Vite UI] -->|SSE /api/research| API[Fastify API]
    API --> Agent[TypeScript Agent runtime]
    Agent --> Planner[Planner]
    Agent --> Registry[Tool registry]
    Registry --> Tools[Research tools]
    Tools --> Security[SSRF and policy checks]
    Agent -. optional .-> Graph[LangGraph StateGraph adapter]
    Python[Python research runtime] --> RAG[RAG pipeline]
    RAG --> Memory[(SQLite memory)]
    Agent --> Trace[Trace recorder]
    Trace --> Eval[Evaluation runner]
```

## Request flow

1. The browser sends a research task to Fastify and reads Server-Sent Events.
2. The agent asks its planner for an action.
3. The registry validates and executes a named tool.
4. Tool results return to the planner until a final answer or step limit.
5. The API emits completion or failure events and the UI renders the trace.

## Runtime decision

The custom Python runtime remains the default because it has no new dependency,
already owns security and approval behavior, and is easy to debug locally. The
optional `agent_researcher.langgraph_runtime` module wraps that loop in one
`StateGraph` node. This creates a migration boundary for persistence,
interrupts, and resumable runs without duplicating current behavior. LangGraph
is designed as a low-level orchestration/runtime for stateful agents; see the
[official overview](https://docs.langchain.com/oss/python/langgraph/overview)
and [quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart).

## Reliability and security

- `/health` is used by Compose and the Render blueprint.
- Agent loops have a maximum step count and explicit terminal statuses.
- Tool names are checked by the registry and protected by `SecurityPolicy`.
- Web fetching rejects unsafe targets before making a request.
- SSE failures are sent as a terminal `run.failed` event.
- SQLite is suitable for local single-process memory; production replicas need
  a shared durable store.

## Trade-offs

The current API and UI are intentionally provider-independent and deterministic.
That makes local verification reproducible, but it does not represent the
latency, cost, or answer quality of a hosted model. Those measurements belong
in a second benchmark using a fixed provider, prompt, and dataset.
