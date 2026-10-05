from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class WorkflowStep:
    name: str
    operation: Callable[[dict[str, Any]], Any]
    depends_on: list[str] = field(default_factory=list)


class Workflow:
    """Minimal dependency-aware workflow engine for Agent roles."""

    def __init__(self, steps: list[WorkflowStep] | None = None):
        self.steps = steps or []
        self.statuses: dict[str, str] = {}
        self.errors: dict[str, str] = {}

    def add_step(self, step: WorkflowStep) -> None:
        if any(existing.name == step.name for existing in self.steps):
            raise ValueError(f"Duplicate workflow step: {step.name}")
        self.steps.append(step)

    def run(self, context: dict[str, Any] | None = None) -> dict[str, Any]:
        values = dict(context or {})
        completed: set[str] = set()
        remaining = list(self.steps)
        names = {step.name for step in self.steps}
        missing = {
            dependency
            for step in self.steps
            for dependency in step.depends_on
            if dependency not in names
        }
        if missing:
            raise ValueError(f"Unknown workflow dependencies: {sorted(missing)}")
        self.statuses = {step.name: "pending" for step in self.steps}
        self.errors = {}
        while remaining:
            progress = False
            for step in remaining[:]:
                dependency_statuses = [self.statuses[name] for name in step.depends_on]
                if any(status in {"failed", "blocked"} for status in dependency_statuses):
                    self.statuses[step.name] = "blocked"
                    remaining.remove(step)
                    progress = True
                    continue
                if not set(step.depends_on).issubset(completed):
                    continue
                self.statuses[step.name] = "running"
                try:
                    values[step.name] = step.operation(values)
                except Exception as error:
                    self.statuses[step.name] = "failed"
                    self.errors[step.name] = str(error)
                else:
                    self.statuses[step.name] = "completed"
                    completed.add(step.name)
                remaining.remove(step)
                progress = True
            if not progress:
                names = [step.name for step in remaining]
                raise ValueError(f"Unresolvable workflow dependencies: {names}")
        return values
