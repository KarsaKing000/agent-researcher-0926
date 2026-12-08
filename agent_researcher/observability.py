import time
from dataclasses import asdict, dataclass, field
from typing import Any


def estimate_tokens(value: Any) -> int:
    """Estimate tokens for accounting when a provider tokenizer is unavailable."""
    text = value if isinstance(value, str) else repr(value)
    return max(1, (len(text) + 3) // 4) if text else 0


@dataclass
class TraceEvent:
    kind: str
    name: str
    started_at: float
    duration_ms: float
    attributes: dict[str, Any] = field(default_factory=dict)
    input_tokens: int = 0
    output_tokens: int = 0


class TraceRecorder:
    """In-memory trace collector suitable for tests and local debugging."""

    def __init__(self):
        self.events: list[TraceEvent] = []

    def record(
        self,
        kind: str,
        name: str,
        *,
        started_at: float | None = None,
        duration_ms: float = 0.0,
        attributes: dict[str, Any] | None = None,
        input_value: Any = None,
        output_value: Any = None,
    ) -> TraceEvent:
        event = TraceEvent(
            kind=kind,
            name=name,
            started_at=started_at if started_at is not None else time.time(),
            duration_ms=duration_ms,
            attributes=attributes or {},
            input_tokens=estimate_tokens(input_value),
            output_tokens=estimate_tokens(output_value),
        )
        self.events.append(event)
        return event

    @property
    def total_input_tokens(self) -> int:
        return sum(event.input_tokens for event in self.events)

    @property
    def total_output_tokens(self) -> int:
        return sum(event.output_tokens for event in self.events)

    def snapshot(self) -> list[dict[str, Any]]:
        return [asdict(event) for event in self.events]
