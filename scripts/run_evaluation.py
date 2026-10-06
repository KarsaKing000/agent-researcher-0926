"""Run the deterministic T63 benchmark and write JSON plus Markdown output."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent_researcher.agent import ResearchAgent
from agent_researcher.evaluation import AgentEvaluator, EvaluationCase
from agent_researcher.registry import ToolRegistry
from agent_researcher.schemas import AgentAction
from agent_researcher.tools import CallableTool


FACTS = {
    "RAG": "RAG retrieves evidence before generation.",
    "tool security": "Tool calls are validated before execution.",
    "workflow state": "Workflow state is persisted between steps.",
}


class BenchmarkLLM:
    """A deterministic planner used to measure the evaluation pipeline itself."""

    def decide(self, state):
        if not state.tool_results:
            return AgentAction("tool_call", "lookup_fact", {"topic": state.task})
        fact = state.tool_results[-1]["fact"]
        return AgentAction(
            "final",
            arguments={"content": f"{fact} The answer is grounded in the retrieved fact."},
        )


def make_agent() -> ResearchAgent:
    registry = ToolRegistry()
    registry.register(
        CallableTool(
            "lookup_fact",
            "Return the fixed fact for a benchmark topic.",
            {
                "type": "object",
                "properties": {"topic": {"type": "string"}},
                "required": ["topic"],
            },
            lambda topic: {"fact": FACTS[str(topic)]},
        )
    )
    return ResearchAgent(BenchmarkLLM(), registry)


def load_cases(path: Path) -> list[EvaluationCase]:
    values = json.loads(path.read_text(encoding="utf-8"))
    return [
        EvaluationCase(
            case_id=value["case_id"],
            task=value["task"],
            expected_answer_contains=tuple(value.get("expected_answer_contains", [])),
            expected_facts=tuple(value.get("expected_facts", [])),
        )
        for value in values
    ]


def render_markdown(report: dict) -> str:
    lines = [
        "# T63 Evaluation Report",
        "",
        "This report is generated from `evaluation/cases.json` and a deterministic local planner.",
        "",
        f"- Cases: {report['total']}",
        f"- Passed: {report['passed']}",
        f"- Pass rate: {report['pass_rate']:.1%}",
        "",
        "| Case | Status | Quality | Answer coverage | Fact coverage | Faithfulness |",
        "| --- | --- | ---: | ---: | ---: | ---: |",
    ]
    for result in report["results"]:
        lines.append(
            "| {case_id} | {status} | {quality_score:.1%} | {answer_coverage:.1%} | "
            "{fact_coverage:.1%} | {faithfulness:.1%} |".format(**result)
        )
    lines.extend(
        [
            "",
            "## Interpretation",
            "",
            "The benchmark verifies tool execution, answer coverage, fact recall, and evidence support.",
            "It does not measure the quality or latency of an external model because the planner is local and deterministic.",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    cases = load_cases(ROOT / "evaluation" / "cases.json")
    report = AgentEvaluator(make_agent).evaluate(cases)
    payload = report.as_dict()
    payload["runtime"] = "deterministic-local"
    payload["dataset"] = "evaluation/cases.json"
    (ROOT / "evaluation" / "report.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (ROOT / "docs" / "EVALUATION_REPORT.md").write_text(
        render_markdown(payload), encoding="utf-8"
    )
    print(json.dumps(payload, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
