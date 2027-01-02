import ast
import asyncio
import os
import signal
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.management import CommandError, call_command
from django.db import connection, transaction

from modules.core import jobs, tasks
from modules.core.api import job
from modules.core.jobs import defer_once
from modules.core.read_only import ReadOnly, read_only

BACKEND = Path(__file__).resolve().parents[3]


def test_job_declares_a_task_on_the_default_queue():
    @job()
    def add(a: int, b: int) -> int:
        return a + b

    assert add.queue == "default"
    assert add.name.endswith("add")
    assert add(2, 3) == 5  # calling it directly just runs it; `.defer` queues it


@pytest.mark.django_db
def test_nothing_that_only_looks_can_queue_a_job():
    @job()
    def tidy_up() -> None: ...

    @job(cron="0 6 * * *")
    def tidy_daily(timestamp: int) -> None: ...

    ways = [
        lambda: tidy_up.defer(),
        lambda: tidy_up.batch_defer({}),
        lambda: tidy_up.configure(lock="a").defer(),
        lambda: tidy_daily.defer(timestamp=0),
    ]
    for way in ways:
        with pytest.raises(ReadOnly, match="queued inside read_only"), read_only():
            way()
    assert tidy_up.defer() > 0  # afterwards it can


def test_job_takes_a_queue():
    @job(queue="mail")
    def send() -> None: ...

    assert send.queue == "mail"


def test_a_job_that_fails_runs_again_until_its_tries_are_used_up():
    @job(tries=3)
    def send_again() -> None: ...

    @job()
    def once() -> None: ...

    def wait_after(attempts: int) -> Any:  # Procrastinate counts the runs before the one that failed
        failed: Any = SimpleNamespace(attempts=attempts)
        decision = send_again.retry_strategy.get_retry_decision(exception=ValueError(), job=failed)
        return decision and round((decision.retry_at - datetime.now(UTC)).total_seconds())

    assert [wait_after(n) for n in range(3)] == [60, 120, None]
    assert once.retry_strategy is None


@pytest.fixture
def periodic_jobs() -> Iterator[dict[Any, Any]]:
    """The worker's list of scheduled jobs, without the ones the test adds once it is over."""
    registered = jobs.app.periodic_registry.periodic_tasks
    before = dict(registered)
    yield registered
    registered.clear()
    registered.update(before)


def test_a_job_with_a_cron_is_queued_in_the_products_time_zone(settings, periodic_jobs):
    settings.TIME_ZONE = "Asia/Kolkata"

    @job(cron="0 6 * * *")
    def wake(timestamp: int) -> None: ...

    [scheduled] = [p for p in periodic_jobs.values() if p.task is wake]
    noon = datetime(2030, 1, 2, 12, tzinfo=UTC).timestamp()
    assert (
        scheduled.croniter.get_next(ret_type=float, start_time=noon)
        == datetime(2030, 1, 3, 0, 30, tzinfo=UTC).timestamp()
    )
    assert wake.lock.endswith("wake") and wake.cron == "0 6 * * *"  # never two at once


@pytest.mark.parametrize("cron", ["0 25 * * *", "0 6 * * monday", "at six", "0 6 30 2 *", ""])
def test_a_cron_that_names_no_time_is_refused_where_it_is_written(cron, periodic_jobs):
    """Found by the worker, it would stop the worker, and every other job with it."""

    def never(timestamp: int) -> None: ...

    never.__name__ = f"never_{len(jobs.app.tasks)}"  # a name is registered once
    never.__qualname__ = never.__name__
    with pytest.raises(ValueError, match="names no time"):
        job(cron=cron)(never)


def waiting(lock: str) -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM procrastinate_jobs WHERE queueing_lock = %s AND status = 'todo'", [lock])
        return cursor.fetchall()[0][0]


@pytest.mark.django_db
def test_defer_once_queues_one_waiting_job_per_lock_and_leaves_the_transaction_usable():
    with transaction.atomic():
        assert defer_once(tasks.run_later_action, lock="later:probe", action_id=0) is True
        assert defer_once(tasks.run_later_action, lock="later:probe", action_id=0) is False  # already queued
        assert waiting("later:probe") == 1  # the caller's transaction goes on after the refusal


def test_the_periodic_tasks_run_every_ten_minutes_one_waiting_at_a_time():
    found = {p.task.name: (p.cron, p.task.queueing_lock) for p in jobs.app.periodic_registry.periodic_tasks.values()}
    assert found[tasks.retry_stalled_jobs.name] == ("*/10 * * * *", "retry_stalled_jobs")
    assert found[tasks.sweep_later_actions.name] == ("*/10 * * * *", "sweep_later_actions")


def imports_procrastinate(path: Path) -> bool:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            names = [node.module or ""]
        if any(name == "procrastinate" or name.startswith("procrastinate.") for name in names):
            return True
    return False


class AWorker:
    """Procrastinate's app, with a worker that ends when `ends` does."""

    def __init__(self, ends: Any):
        self.run_worker_async = lambda **_options: ends()

    @asynccontextmanager
    async def open_async(self) -> AsyncIterator[None]:
        yield


def test_the_worker_knows_whether_it_was_told_to_stop(monkeypatch: pytest.MonkeyPatch):
    async def told() -> None:
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.sleep(30)

    async def by_itself() -> None: ...

    monkeypatch.setattr(jobs, "app", AWorker(told))
    assert asyncio.run(jobs.work()) is True
    monkeypatch.setattr(jobs, "app", AWorker(by_itself))
    assert asyncio.run(jobs.work()) is False


def test_a_worker_that_ends_by_itself_ends_with_an_error(monkeypatch: pytest.MonkeyPatch):
    """Or a host that only starts again what failed leaves the jobs undone."""
    monkeypatch.setattr(jobs, "run_worker", lambda: True)
    call_command("run_worker")
    monkeypatch.setattr(jobs, "run_worker", lambda: False)
    with pytest.raises(CommandError, match="ended by itself"):
        call_command("run_worker")


def test_only_core_jobs_imports_procrastinate():
    """R017: moving to Django's own task system later changes one file. The later actions and core's tasks
    use what jobs.py gives them."""
    found = sorted(p.relative_to(BACKEND).as_posix() for p in BACKEND.rglob("*.py") if imports_procrastinate(p))
    assert found == ["modules/core/jobs.py"]
