"""Background jobs, declared through one helper (Procrastinate keeps them in Postgres).

    from modules.core.api import job

    @job()
    def send_reminders(order_id: int) -> None: ...

    send_reminders.defer(order_id=7)    # queue it; the worker (`make worker`) runs it

    @job(cron="0 6 * * *", tries=3)    # the worker queues it itself, every morning at 6
    def make_summaries(timestamp: int) -> None: ...

Every module declares its jobs in its own `tasks.py`; the worker finds them there. Only this
file imports Procrastinate, so moving to Django's own task system later changes one file.
The rest is what core's later actions (`later.py`, `tasks.py`) need from the queue.
"""

import asyncio
import signal
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from django.conf import settings
from django.db import DatabaseError, transaction
from django.db.models import Q
from procrastinate import RetryStrategy
from procrastinate.contrib.django import app
from procrastinate.contrib.django.django_connector import DjangoConnector
from procrastinate.contrib.django.models import ProcrastinateJob, ProcrastinateWorker
from procrastinate.exceptions import AlreadyEnqueued, UniqueViolation
from procrastinate.jobs import Status
from procrastinate.manager import QUEUEING_LOCK_CONSTRAINT, JobManager
from procrastinate.tasks import configure_task

from modules.core.clock import now
from modules.core.read_only import refuse_if_read_only

LATE_AFTER = timedelta(minutes=15)  # a job that should have started this long ago says the worker can't keep up


def _not_while_looking(task: Any) -> Any:
    """The task, refusing to be queued inside `read_only()`. The worker queues over a connection of its own,
    so the database wouldn't refuse it there. Every way to queue a task goes through its `configure`."""
    configure = task.configure

    def checked(**options: Any) -> Any:
        refuse_if_read_only(f"The job {task.name} was queued")
        return configure(**options)

    task.configure = checked
    return task


def job(*, queue: str = "default", tries: int = 1, cron: str | None = None) -> Callable[..., Any]:
    """Declare a function as a background job on `queue`. One that fails runs again until it has had `tries`
    runs, a minute later, then two, then three.

    With `cron` the worker queues it itself at those times, read in the product's time zone (`TIME_ZONE`), never
    two of it at once. It takes the moment it was queued for, `timestamp: int` (seconds since 1970), so a run that
    starts late still knows its day. A worker that is down for more than 10 minutes at that time skips it: a job
    that may not miss a day names later times too ("0 6-9 * * *") and does nothing when its work is done. It must
    know its work by the day, not by `timestamp`: when the clocks go back, a time in that hour comes twice. Runs
    that wait for a slow one all run after it."""
    retry_when = RetryStrategy(max_attempts=tries - 1, wait=60, linear_wait=60) if tries > 1 else False

    def declare(function: Callable[..., Any]) -> Any:
        if cron is None:
            return _not_while_looking(app.task(queue=queue, retry=retry_when)(function))
        one_at_a_time = f"{function.__module__}.{function.__qualname__}"
        task: Any = _not_while_looking(app.task(queue=queue, retry=retry_when, lock=one_at_a_time)(function))
        task.cron = cron  # for the module's own test
        app.periodic(cron=cron, tzinfo=settings.TIME_ZONE)(task)
        [scheduled] = [p for p in app.periodic_registry.periodic_tasks.values() if p.task is task]
        try:  # here, where every test comes by: in the worker it would stop every other job too
            scheduled.croniter.get_next()
        except ValueError as error:
            raise ValueError(
                f'`{function.__name__}` has cron="{cron}", which names no time ({error}). Fix: write minute, hour, '
                'day, month and weekday, like "0 6 * * *" for every day at 6:00.'
            ) from None
        return task

    return declare


def periodic(cron: str, *, lock: str) -> Callable[..., Any]:
    """core's own, for its jobs in `tasks.py`; a module's scheduled job is `@job(cron=...)`.

    Declare a function as a job the worker queues on `cron` (UTC), with at most one waiting at a time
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


def trouble_with_jobs() -> str:
    """Why background jobs aren't being done, in a word or two; empty when they are. `/api/health/jobs` says it."""
    try:
        if not ProcrastinateWorker.objects.filter(last_heartbeat__gte=now() - timedelta(minutes=2)).exists():
            return "no worker"
        before = now() - LATE_AFTER
        due = Q(scheduled_at__isnull=True) | Q(scheduled_at__lt=before)
        queued = Q(procrastinateevent__type="deferred", procrastinateevent__at__lt=before)
        return "late" if ProcrastinateJob.objects.filter(due, queued, status="todo").exists() else ""
    except DatabaseError:
        return "no database"


async def delete_finished() -> None:
    """Delete the queue's old rows, which otherwise slow it down as they pile up: finished jobs after 10 days,
    failed ones, which somebody may still look into, after 90."""
    await app.job_manager.delete_old_jobs(nb_hours=10 * 24, include_cancelled=True, include_aborted=True)
    await app.job_manager.delete_old_jobs(nb_hours=90 * 24, include_failed=True)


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


async def work() -> bool:
    """Run the jobs until this process is told to stop. Then it takes no new one and gives those under way 30 seconds.
    False: the worker ended by itself, because the database went away."""
    told = False

    def stop() -> None:
        nonlocal told
        told = True
        worker.cancel()

    async with app.open_async():
        worker = asyncio.ensure_future(
            app.run_worker_async(install_signal_handlers=False, shutdown_graceful_timeout=30)
        )
        for each in (signal.SIGTERM, signal.SIGINT):
            asyncio.get_running_loop().add_signal_handler(each, stop)
        try:
            await worker
        except asyncio.CancelledError:
            if not told:
                raise
    return told


def run_worker() -> bool:
    """`work`, over the connections a worker needs (`manage.py run_worker`)."""
    connector: Any = app.connector
    with app.replace_connector(connector.get_worker_connector()):
        return asyncio.run(work())
