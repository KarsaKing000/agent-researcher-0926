from agent_researcher.critic import Critic


def test_critic_pass():

    critic = Critic()

    result = critic.review(
        "some answer"
    )

    assert result.passed is True