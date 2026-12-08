# T63 Evaluation Report

This report is generated from `evaluation/cases.json` and a deterministic local planner.

- Cases: 3
- Passed: 3
- Pass rate: 100.0%

| Case | Status | Quality | Answer coverage | Fact coverage | Faithfulness |
| --- | --- | ---: | ---: | ---: | ---: |
| rag-grounding | completed | 100.0% | 100.0% | 100.0% | 100.0% |
| tool-safety | completed | 100.0% | 100.0% | 100.0% | 100.0% |
| workflow-state | completed | 100.0% | 100.0% | 100.0% | 100.0% |

## Interpretation

The benchmark verifies tool execution, answer coverage, fact recall, and evidence support.
It does not measure the quality or latency of an external model because the planner is local and deterministic.
