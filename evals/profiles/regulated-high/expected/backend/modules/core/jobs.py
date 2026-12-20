"""Background jobs, declared through one helper (Procrastinate keeps them in Postgres).

    from modules.core.api import job

    @job()
    def send_reminders(order_id: int) -> None: ...

    send_reminders.defer(order_id=7)    # queue it; the worker (`make worker`) runs it

Every module declares its jobs in its own `tasks.py`; the worker finds them there. Only this
file imports Procrastinate, so moving to Django's own task system later changes one file.
The rest is what core's later actions (`later.py`, `tasks.py`) need from the queue.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any

from django.db import transaction
from procrastinate.contrib.django import app
from procrastinate.contrib.django.django_connector import DjangoConnector
from procrastinate.exceptions import AlreadyEnqueued, UniqueViolation
from procrastinate.jobs import Status
from procrastinate.manager import QUEUEING_LOCK_CONSTRAINT, JobManager
from procrastinate.tasks import configure_task


def job(*, queue: str = "default") -> Callable[..., Any]:
    """Declare a function as a background job on `queue`."""
    return app.task(queue=queue)


def periodic(cron: str, *, lock: str) -> Callable[..., Any]:
    """Declare a function as a job the worker queues on `cron` (UTC), with at most one waiting at a time
    (the queueing lock `lock`). It takes the moment it was queued for: `timestamp: int`."""

    def declare(function: Callable[..., Any]) -> Any:
        return app.periodic(cron=cron)(app.task(queueing_lock=lock)(function))

    return declare


def defer_once(task: Any, *, lock: str, at: datetime | None = None, **arguments: Any) -> bool:
    """Queue `task` to run at `at` (now when None), unless a job with the queueing lock `lock` is already
    waiting: then nothing is queued and False comes back. The job is written through Django's own
    connection, so it is part of the caller's transaction in every process; the worker's app has a
    connection pool of its own, and a job written there would commit on its own. "Already queued" is
    caught inside a savepoint, so the caller's transaction goes on."""
    deferrer = configure_task(
        name=task.name,
        job_manager=JobManager(DjangoConnector()),
        queueing_lock=lock,
        schedule_at=at,
        queue=task.queue,
        priority=task.priority,
        lock=task.lock,
        lock_mode=task.lock_mode,
    )
    try:
        with transaction.atomic():
            deferrer.defer(**arguments)
    except AlreadyEnqueued:
        return False
    return True


async def stalled_jobs() -> list[Any]:
    """The jobs left running by a worker that stopped sending its heartbeat (Procrastinate's own test)."""
    return list(await app.job_manager.get_stalled_jobs())


async def retry(stalled: Any) -> None:
    """Queue a stalled job again. When another job with its queueing lock is already waiting, that one does
    the same work: the stalled one is closed as failed, so it isn't found stalled every time."""
    try:
        await app.job_manager.retry_job(stalled)
    except UniqueViolation as error:
        if error.constraint_name != QUEUEING_LOCK_CONSTRAINT:
            raise
        await app.job_manager.finish_job(stalled, status=Status.FAILED, delete_job=False)
