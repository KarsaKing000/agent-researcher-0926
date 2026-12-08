from agent_researcher.tasks import ResearchTask


class Planner:


    def create_plan(self, goal):

        return [

            ResearchTask(
                task_id="1",
                description=
                f"Collect information about {goal}"
            ),

            ResearchTask(
                task_id="2",
                description=
                f"Analyze key findings of {goal}",
                dependencies=["1"]
            )
        ]