from dataclasses import dataclass, field
from typing import Any


@dataclass
class AgentState:
    """
    Runtime state of an agent execution.
    """

    task: str

    messages: list[dict] = field(default_factory=list)

    tool_results: list[Any] = field(default_factory=list)

    finished: bool = False

