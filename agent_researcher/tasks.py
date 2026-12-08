from dataclasses import dataclass, field


@dataclass
class ResearchTask:

    task_id: str

    description: str

    dependencies: list[str] = field(
        default_factory=list
    )

    completed: bool = False

    status: str = "pending"

    error: str | None = None
