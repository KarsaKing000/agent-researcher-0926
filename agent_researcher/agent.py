from agent_researcher.schemas import AgentAction


class ResearchAgent:

    def __init__(self, llm, registry):

        self.llm = llm
        self.registry = registry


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