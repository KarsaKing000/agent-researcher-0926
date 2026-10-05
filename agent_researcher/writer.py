from typing import Any


class Writer:
    """Turn runtime evidence into a readable, deterministic draft."""

    def write(self, state_or_results: Any) -> str:
        if hasattr(state_or_results, "tool_results"):
            results = state_or_results.tool_results
            task = state_or_results.task
        else:
            results = state_or_results if isinstance(state_or_results, list) else [state_or_results]
            task = "research task"
        if not results:
            return f"No evidence was collected for {task}."
        lines = [f"Research results for {task}:"]
        for index, result in enumerate(results, start=1):
            lines.append(f"{index}. {self._format(result)}")
        return "\n".join(lines)

    @staticmethod
    def _format(value: Any) -> str:
        if isinstance(value, dict):
            return "; ".join(f"{key}={item}" for key, item in value.items())
        return str(value)
