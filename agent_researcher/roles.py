from typing import Any


class ResearchTeam:
    """Coordinate role-specific callables while sharing one research context."""

    def __init__(self, planner, researcher, critic=None, writer=None):
        self.planner = planner
        self.researcher = researcher
        self.critic = critic
        self.writer = writer

    def run(self, goal: str) -> dict[str, Any]:
        plan = self.planner.create_plan(goal)
        research = self.researcher.execute_plan(plan)
        critique = self.critic.review(research) if self.critic else None
        answer = self.writer.write(research) if self.writer else research
        return {
            "goal": goal,
            "plan": plan,
            "research": research,
            "critique": critique,
            "answer": answer,
            "memory": getattr(self.researcher, "memory", None),
        }
