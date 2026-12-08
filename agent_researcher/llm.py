from abc import ABC, abstractmethod


class LLMClient(ABC):
    """
    Abstract interface for LLM providers.
    """

    @abstractmethod
    def chat(self, messages):
        pass

    @abstractmethod
    def decide(self,state):
        pass


class MockLLMClient(LLMClient):

    def chat(self, messages):

        return "mock response"

    def decide(self,state):

        from agent_researcher.schemas import AgentAction

        return AgentAction(
            action_type="tool_call",
            tool_name="test_tool",
            arguments={
                "value":1
            }
        )