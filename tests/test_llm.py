from agent_researcher.llm import MockLLMClient

def test_mock_llm():

    client = MockLLMClient()

    result = client.chat(
        [
            {
                "role": "user",
                "content": "hello"
            }
        ]
    )

    assert result == "mock response"