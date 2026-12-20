import ast
from pathlib import Path

import pytest
from django.db import connection, transaction

from modules.core import jobs, tasks
from modules.core.api import job
from modules.core.jobs import defer_once

BACKEND = Path(__file__).resolve().parents[3]


def test_job_declares_a_task_on_the_default_queue():
    @job()
    def add(a: int, b: int) -> int:
        return a + b

    assert add.queue == "default"
    assert add.name.endswith("add")
    assert add(2, 3) == 5  # calling it directly just runs it; `.defer` queues it


def test_job_takes_a_queue():
    @job(queue="mail")
    def send() -> None: ...

    assert send.queue == "mail"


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


def test_only_core_jobs_imports_procrastinate():
    """R017: moving to Django's own task system later changes one file. The later actions and core's tasks
    use what jobs.py gives them."""
    found = sorted(p.relative_to(BACKEND).as_posix() for p in BACKEND.rglob("*.py") if imports_procrastinate(p))
    assert found == ["modules/core/jobs.py"]
