from dataclasses import dataclass, field
from typing import Any

from agent_researcher.memory import ResearchContextMemory


@dataclass
class AgentState:
    """
    Runtime state of an agent execution.
    """

    task: str

    messages: list[dict] = field(default_factory=list)

    tool_results: list[Any] = field(default_factory=list)

    finished: bool = False

    iteration: int = 0
    max_iterations: int = 8
    status: str = "pending"
    final_answer: str | None = None
    errors: list[str] = field(default_factory=list)
    reviews: list[Any] = field(default_factory=list)
    last_action: Any = None
    pending_approval: dict[str, Any] | None = None
    memory: ResearchContextMemory = field(default_factory=ResearchContextMemory)

    def add_message(self, role: str, content: Any) -> None:
        self.messages.append({"role": role, "content": content})

    def stop(self, status: str, answer: str | None = None) -> None:
        self.finished = True
        self.status = status
        self.pending_approval = None
        if answer is not None:
            self.final_answer = answer

