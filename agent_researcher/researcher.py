from typing import Any

from agent_researcher.memory import ResearchContextMemory


class Researcher:
    """Execute planned tasks in dependency order through one Agent runtime."""

    def __init__(self, agent):
        self.agent = agent
        self.memory = ResearchContextMemory()

    def execute_plan(self, tasks):
        results = []
        completed_ids: set[str] = set()
        pending = list(tasks)
        task_ids = {id(task): str(getattr(task, "task_id", index)) for index, task in enumerate(pending)}
        memory = self.memory

        while pending:
            progress = False
            for task in pending[:]:
                task_id = task_ids[id(task)]
                dependencies = set(getattr(task, "dependencies", []))
                if not dependencies.issubset(completed_ids):
                    continue
                task.status = "running"
                try:
                    description = getattr(task, "description", task)
                    if hasattr(self.agent, "run"):
                        state_or_result = self.agent.run(description, memory=memory)
                    else:
                        state_or_result = self.agent.run_task(description)
                    if hasattr(state_or_result, "status") and state_or_result.status != "completed":
                        raise RuntimeError(
                            f"Agent did not complete task {task_id}: {state_or_result.status}"
                        )
                    result = getattr(state_or_result, "tool_results", state_or_result)
                    if hasattr(state_or_result, "memory"):
                        memory = state_or_result.memory
                    task.completed = True
                    task.status = "completed"
                    completed_ids.add(task_id)
                    results.append(result)
                except Exception as error:
                    task.status = "failed"
                    task.error = str(error)
                    raise
                pending.remove(task)
                progress = True
            if not progress:
                unresolved = [task_ids[id(task)] for task in pending]
                raise ValueError(f"Unresolvable task dependencies: {unresolved}")
        return results
