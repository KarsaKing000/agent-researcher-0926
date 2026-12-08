"""Agent tools backed by the persistent knowledge store."""

from dataclasses import asdict
from typing import Any

from agent_researcher.rag import AdvancedRAGPipeline, KnowledgeDocument, KnowledgeMemory
from agent_researcher.security import redact_sensitive
from agent_researcher.tools import Tool


class KnowledgeSearchTool(Tool):
    name = "knowledge_search"
    description = "Search previously approved knowledge in the configured namespace."
    input_schema = {
        "type": "object",
        "properties": {
            "query": {"type": "string", "minLength": 1},
            "top_k": {"type": "integer", "minimum": 1, "maximum": 20},
        },
        "required": ["query"],
        "additionalProperties": False,
    }

    def __init__(self, pipeline: AdvancedRAGPipeline, *, namespace: str = "default"):
        if not namespace.strip():
            raise ValueError("namespace must not be blank")
        self.pipeline = pipeline
        self.namespace = namespace

    def run(self, query: str, top_k: int = 5) -> dict[str, Any]:
        results = self.pipeline.retrieve(
            query, top_k=top_k, namespace=self.namespace
        )
        return {"query": query, "results": [asdict(result) for result in results]}


class KnowledgeStoreTool(Tool):
    name = "knowledge_store"
    description = "Save a durable note to the configured knowledge namespace."
    requires_approval = True
    input_schema = {
        "type": "object",
        "properties": {
            "text": {"type": "string", "minLength": 1},
            "source": {"type": "string", "minLength": 1},
            "metadata": {"type": "object"},
        },
        "required": ["text"],
        "additionalProperties": False,
    }

    def __init__(self, memory: KnowledgeMemory, *, namespace: str = "default"):
        if not namespace.strip():
            raise ValueError("namespace must not be blank")
        self.memory = memory
        self.namespace = namespace

    def run(
        self,
        text: str,
        source: str = "agent_memory",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        safe_text = redact_sensitive(text)
        safe_metadata = redact_sensitive(metadata or {})
        document_id = self.memory.add_document(
            KnowledgeDocument(text=safe_text, source=source, metadata=safe_metadata),
            namespace=self.namespace,
        )
        return {"stored": True, "document_id": document_id}
