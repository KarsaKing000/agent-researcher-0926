from agent_researcher.schemas import AgentAction


def test_agent_action():

    action = AgentAction(
        action_type="tool_call",
        tool_name="search",
        arguments={
            "query":"AI Agent"
        }
    )


    assert action.tool_name == "search"
    assert action.arguments["query"] == "AI Agent"