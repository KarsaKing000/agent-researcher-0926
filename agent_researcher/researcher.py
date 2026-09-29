class Researcher:


    def __init__(self, agent):

        self.agent = agent



    def execute_plan(self, tasks):

        results=[]


        for task in tasks:

            result = self.agent.run_task(
                task.description
            )

            task.completed=True

            results.append(result)


        return results