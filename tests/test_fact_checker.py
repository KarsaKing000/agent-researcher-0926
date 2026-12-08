from agent_researcher.fact_checker import FactChecker


def test_fact_check():

    checker = FactChecker()

    result = checker.check(
        ["fact1"]
    )

    assert result.verified is True