from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class EvaluationCase:
    """One reproducible Agent evaluation example."""

    case_id: str
    task: str
    expected_answer_contains: tuple[str, ...] = ()
    expected_facts: tuple[str, ...] = ()


@dataclass
class CaseResult:
    case_id: str
    passed: bool
    answer: str
    missing_answer_terms: list[str] = field(default_factory=list)
    missing_facts: list[str] = field(default_factory=list)
    status: str = "unknown"
    answer_coverage: float = 0.0
    fact_coverage: float = 0.0
    faithfulness: float = 0.0
    quality_score: float = 0.0


@dataclass
class EvaluationReport:
    results: list[CaseResult]

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(result.passed for result in self.results)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 0.0

    def as_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "passed": self.passed,
            "pass_rate": self.pass_rate,
            "results": [result.__dict__.copy() for result in self.results],
        }

    def assert_no_regression(self, baseline: "EvaluationReport", max_drop: float = 0.0) -> None:
        """Raise when pass rate drops beyond the allowed regression budget."""
        if self.pass_rate < baseline.pass_rate - max_drop:
            raise AssertionError(
                f"Evaluation pass rate regressed from {baseline.pass_rate:.3f} "
                f"to {self.pass_rate:.3f}"
            )


class AgentEvaluator:
    """Run a fixed dataset against an Agent factory and score observable output."""

    def __init__(self, agent_factory: Callable[[], Any]):
        self.agent_factory = agent_factory

    def evaluate(self, cases: list[EvaluationCase]) -> EvaluationReport:
        results = []
        for case in cases:
            state = self.agent_factory().run(case.task)
            answer = state.final_answer or ""
            missing_terms = [
                term for term in case.expected_answer_contains if term not in answer
            ]
            facts = {
                item.get("value")
                for item in getattr(state.memory, "facts", [])
                if isinstance(item, dict)
            }
            missing_facts = [fact for fact in case.expected_facts if fact not in facts]
            answer_coverage = _coverage(case.expected_answer_contains, answer)
            fact_coverage = _coverage(case.expected_facts, facts)
            evidence_text = " ".join(str(item) for item in state.tool_results)
            supported_facts = [
                fact for fact in case.expected_facts
                if fact in answer and fact in evidence_text
            ]
            faithfulness = _coverage(case.expected_facts, supported_facts)
            quality_score = (
                answer_coverage * 0.4
                + fact_coverage * 0.4
                + faithfulness * 0.2
            )
            passed = (
                state.status == "completed"
                and not missing_terms
                and not missing_facts
            )
            results.append(
                CaseResult(
                    case_id=case.case_id,
                    passed=passed,
                    answer=answer,
                    missing_answer_terms=missing_terms,
                    missing_facts=missing_facts,
                    status=state.status,
                    answer_coverage=answer_coverage,
                    fact_coverage=fact_coverage,
                    faithfulness=faithfulness,
                    quality_score=quality_score,
                )
            )
        return EvaluationReport(results)


def _coverage(expected, actual) -> float:
    expected = list(expected)
    if not expected:
        return 1.0
    actual_text = actual if isinstance(actual, str) else " ".join(map(str, actual))
    return sum(item in actual_text for item in expected) / len(expected)
