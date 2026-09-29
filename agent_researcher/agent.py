from agent_researcher.schemas import AgentAction


class ResearchAgent:

    def __init__(
            self,
            llm,
            registry,
            critic=None,
            fact_checker=None
    ):

        self.llm = llm
        self.registry = registry
        self.critic = critic
        self.fact_checker = fact_checker


    def execute_action(self, action: AgentAction):

        if action.action_type != "tool_call":
            return None


        tool = self.registry.get(
            action.tool_name
        )


        if tool is None:
            raise ValueError(
                f"Unknown tool: {action.tool_name}"
            )


        return tool.run(
            **action.arguments
        )

    def run_once(self, state):

        action = self.llm.decide(
            state
        )

        if action.action_type == "tool_call":

            result = self.execute_action(action)

            state.tool_results.append(result)

        else:

            state.finished = True


def run_task(self, task):

    from agent_researcher.state import AgentState


    state = AgentState(
        task=task
    )


    self.run_once(state)


    return state.tool_results


def review_result(self, result):

    critique = None

    facts = None


    if self.critic:

        critique = self.critic.review(result)


    if self.fact_checker:

        facts = self.fact_checker.check(result)


    return {
        "critique": critique,
        "facts": facts
    }