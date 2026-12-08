from agent_researcher.planner import Planner


def test_create_plan():

    planner = Planner()


    tasks = planner.create_plan(
        "RAG"
    )


    assert len(tasks)==2

    assert tasks[1].dependencies==["1"]