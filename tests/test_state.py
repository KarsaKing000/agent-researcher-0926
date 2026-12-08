from agent_researcher.state import AgentState


def test_state_create():

    state = AgentState(
        task="research AI"
    )

    assert state.task=="research AI"
    assert state.finished is False
    assert state.tool_results == []