# System Design

## Architecture

```mermaid
flowchart LR
    Browser[Operator: React + Vite UI] -->|SSE /api/research| API[Agent Runtime API]
    API --> Agent[TypeScript demo runtime]
    Agent --> Planner[Deterministic demo planner]
    Agent --> Registry[Demo tool registry]
    Registry --> Preview[Local outline preview]
    Python --> Security[URL and tool policy checks]
    Security --> Fetch
    Security --> KnowledgeTools[Knowledge search and store]
    KnowledgeTools --> RAG[Local knowledge retrieval]
    RAG --> Memory[(SQLite memory)]
    Python --> Trace[Trace recorder]
    Trace --> Eval[Evaluation runner]
    Python -. optional .-> Graph[LangGraph StateGraph adapter]
```

## Product scenario

The runtime is the reusable part; the built-in example task is a declutter
assistant. A mover reviews clothes, books and small appliances before a move,
follows the sorting run in the web workspace and reviews the source notes
before a note is saved. The Python runtime provides separate building blocks
for reading a supplied page and searching previously stored notes.

The TypeScript web demo currently uses a deterministic planner and a local
preview tool. Its outline is generic: the default API does not browse for
current donation or recycling policy, call a hosted model, or invoke the Python RAG runtime.

## Request flow

1. The browser sends the task topic to Fastify and reads Server-Sent Events.
2. The agent asks its planner for an action.
3. The demo registry resolves and executes the local preview tool.
4. The planner returns a declutter outline.
5. The API streams completion or failure events and the UI renders the run.

## Runtime decision

The custom Python runtime remains the reusable runtime core because it has no
new dependency, already owns security and approval behavior, and is easy to
debug locally. The optional `agent_researcher.langgraph_runtime` module also
provides a StateGraph workflow (plan/tool nodes with a conditional loop) that
pauses through `interrupt()` and keeps thread state in an in-memory checkpointer;
the old single-node wrapper stays available for compatibility. LangGraph is designed as a low-level orchestration/runtime for
stateful agents; see the
[official overview](https://docs.langchain.com/oss/python/langgraph/overview)
and [quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart).

## Reliability and security

- `/health` is used by Compose and the Render blueprint.
- Agent loops have a maximum step count and explicit terminal statuses.
- The Python registry validates tool contracts and applies approval/security
  policy; the TypeScript demo registry rejects unknown tool names.
- Python web fetching rejects unsafe targets before making a request.
- SSE failures are sent as a terminal `run.failed` event.
- SQLite is suitable for local single-process memory; production replicas need
  a shared durable store.

## Trade-offs

The current API and UI are intentionally provider-independent and deterministic.
That makes local verification reproducible, but it does not represent the
latency, cost, or answer quality of a hosted model. Those measurements belong
in a second benchmark using a fixed provider, prompt, and dataset.
