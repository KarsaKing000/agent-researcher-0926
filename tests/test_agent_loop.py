from agent_researcher.agent import ResearchAgent
from agent_researcher.registry import ToolRegistry
from agent_researcher.state import AgentState
from agent_researcher.llm import MockLLMClient


class TestTool:

    name="test_tool"


    def run(self,value):

        return value+1



def test_agent_loop():

    registry=ToolRegistry()

    registry.register(TestTool())


    agent=ResearchAgent(
        MockLLMClient(),
        registry
    )


    state=AgentState(
        task="test"
    )


    agent.run_once(state)


    assert state.tool_results == [2]