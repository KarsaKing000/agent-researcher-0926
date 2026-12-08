from dataclasses import dataclass



@dataclass
class FactCheckResult:

    verified: bool

    issues: list[str]



class FactChecker:


    def check(self, facts):

        if not facts:

            return FactCheckResult(
                verified=False,
                issues=[
                    "No facts found"
                ]
            )


        return FactCheckResult(
            verified=True,
            issues=[]
        )