from dataclasses import dataclass


@dataclass
class CritiqueResult:

    passed: bool

    feedback: str



class Critic:


    def review(self, result):

        if not result:

            return CritiqueResult(
                passed=False,
                feedback="No result provided"
            )


        return CritiqueResult(
            passed=True,
            feedback="Result looks acceptable"
        )