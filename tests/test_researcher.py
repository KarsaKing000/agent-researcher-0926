from agent_researcher.researcher import Researcher



class MockAgent:


    def run_task(self, task):

        return task



def test_execute_plan():

    researcher = Researcher(
        MockAgent()
    )


    tasks=[

    type(
        "Task",
        (),
        {
        "description":"test",
        "completed":False
        }
    )()

    ]


    result = researcher.execute_plan(tasks)


    assert result==["test"]

    assert tasks[0].completed