from abc import ABC, abstractmethod


class LLMClient(ABC):
    """
    Abstract interface for LLM providers.
    """

    @abstractmethod
    def chat(self, messages):
        pass


class MockLLMClient(LLMClient):

    def chat(self, messages):

        return "mock response"

