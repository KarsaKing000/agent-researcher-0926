from agent_researcher.agent import ResearchAgent
from agent_researcher.schemas import AgentAction
from agent_researcher.registry import ToolRegistry


class MockTool:

    name = "test_tool"

    def run(self, value):

        return value + 1


def test_agent_execute_tool():

    registry = ToolRegistry()

    tool = MockTool()

    registry.register(tool)


    agent = ResearchAgent(
        None,
        registry
    )


    action = AgentAction(
        action_type="tool_call",
        tool_name="test_tool",
        arguments={
            "value":1
        }
    )


    result = agent.execute_action(action)


    assert result == 2