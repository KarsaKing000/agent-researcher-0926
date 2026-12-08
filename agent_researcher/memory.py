from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class ResearchContextMemory:
    """Working memory for one research run."""

    sources: list[dict[str, Any]] = field(default_factory=list)
    facts: list[dict[str, Any]] = field(default_factory=list)
    status: dict[str, Any] = field(default_factory=dict)

    def add_source(self, source: str | dict[str, Any]) -> None:
        item = source if isinstance(source, dict) else {"value": source}
        if item not in self.sources:
            self.sources.append(item)

    def add_fact(self, fact: str | dict[str, Any]) -> None:
        item = fact if isinstance(fact, dict) else {"value": fact}
        if item not in self.facts:
            self.facts.append(item)

    def update_status(self, **values: Any) -> None:
        self.status.update(values)

    def absorb(self, result: Any) -> None:
        """Extract common evidence fields without assuming a tool schema."""
        if not isinstance(result, dict):
            return
        if result.get("url"):
            self.add_source({"url": result["url"]})
        for key in ("source", "sources"):
            values = result.get(key, [])
            values = values if isinstance(values, list) else [values]
            for value in values:
                self.add_source(value)
        for key in ("fact", "facts"):
            values = result.get(key, [])
            values = values if isinstance(values, list) else [values]
            for value in values:
                self.add_fact(value)

    def snapshot(self) -> dict[str, Any]:
        return asdict(self)
