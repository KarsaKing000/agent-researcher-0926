import asyncio
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable


@dataclass
class AsyncJob:
    job_id: str
    status: str = "pending"
    result: Any = None
    error: str | None = None
    task: asyncio.Task | None = field(default=None, repr=False)


class AsyncAgentRunner:
    """Submit Agent work in the background and inspect its current status."""

    def __init__(self):
        self.jobs: dict[str, AsyncJob] = {}

    def submit(
        self,
        job_id: str,
        operation: Callable[[], Awaitable[Any]],
    ) -> AsyncJob:
        if job_id in self.jobs:
            raise ValueError(f"Job already exists: {job_id}")
        job = AsyncJob(job_id=job_id)
        job.task = asyncio.create_task(self._run(job, operation))
        self.jobs[job_id] = job
        return job

    async def _run(self, job: AsyncJob, operation) -> None:
        job.status = "running"
        try:
            job.result = await operation()
            job.status = "completed"
        except asyncio.CancelledError:
            job.status = "cancelled"
            raise
        except Exception as error:
            job.error = str(error)
            job.status = "failed"

    def status(self, job_id: str) -> AsyncJob:
        try:
            return self.jobs[job_id]
        except KeyError as error:
            raise KeyError(f"Unknown job: {job_id}") from error

    async def wait(self, job_id: str) -> AsyncJob:
        job = self.status(job_id)
        if job.task is not None:
            await job.task
        return job

    async def cancel(self, job_id: str) -> AsyncJob:
        job = self.status(job_id)
        if job.task is not None and not job.task.done():
            job.task.cancel()
            try:
                await job.task
            except asyncio.CancelledError:
                pass
        return job
