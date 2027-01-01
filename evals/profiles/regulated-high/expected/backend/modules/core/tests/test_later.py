"""Later actions (R044): recorded with the change they follow, run once, retried on a stated schedule, picked
up again after a killed worker, and never run twice where the provider can't tell two calls apart.

These run against the real Postgres. Two workers are two threads, each with its own database connection, so
the row locks and claims are the real ones; a worker that dies loses its connection for real
(`pg_terminate_backend`). Written by Rekha."""

from __future__ import annotations

import functools
import importlib
import json
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

import pytest
import time_machine
from asgiref.sync import async_to_sync
from django.apps import apps
from django.contrib.sessions.models import Session
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import DatabaseError, Error, IntegrityError, connection, connections, transaction
from django.db.models import ProtectedError

from modules.core import jobs as core_jobs
from modules.core import later as core_later
from modules.core import tasks
from modules.core.api import KeyConflict, NotSent, Permanent, later, now
from modules.core.files.models import StoredFile
from modules.core.models import ORGANISATIONS, LaterAction

pytestmark = pytest.mark.django_db
# Real commits: for transactions, row locks, other workers and other processes.
REAL = pytest.mark.django_db(transaction=True)
START = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
BACKEND = Path(__file__).resolve().parents[3]
RUNNER = tasks.run_later_action.name
CLAIM_LEFT = timedelta(seconds=1)  # how long ago a claim ran out, where a test lets one run out
scoping: Any = core_later.scoping  # the organisation scope, when the repo has organisations (E3)


class WorkerDied(BaseException):
    """The worker process ends here: nothing after this line runs, and no `except Exception` sees it."""


class Rollback(Exception):
    pass


class Provider:
    """The adapter's fake. With a key it acts once per key, however often it is called (`calls_by_key`);
    with no key (a provider that takes none) every call acts."""

    def __init__(self) -> None:
        self.calls_by_key: Counter[str] = Counter()
        self.effects: list[int] = []
        self.applied: set[str] = set()

    def refund(self, order_id: int, *, idempotency_key: str | None) -> None:
        if idempotency_key is not None:
            self.calls_by_key[idempotency_key] += 1
            if idempotency_key in self.applied:
                return
            self.applied.add(idempotency_key)
        self.effects.append(order_id)


@pytest.fixture(autouse=True)
def declared() -> Iterator[None]:
    """The later actions a test declares are forgotten after it."""
    with core_later.isolated():
        yield


@pytest.fixture(autouse=True)
def shop() -> Iterator[Any]:
    """With organisations (E3) an action is recorded inside `scoped(organisation)`: each test runs inside
    Shop A's scope, unless it leaves it (`outside_every_scope`). Without organisations: None."""
    if not ORGANISATIONS:
        yield None
        return
    organisation = apps.get_model(scoping.ORGANISATION_MODEL).objects.create(name="Shop A")
    with scoping.scoped(organisation):
        yield organisation


@pytest.fixture
def clock() -> Iterator[Any]:
    with time_machine.travel(START, tick=False) as traveller:
        yield traveller


def declare(name: str, fn: Callable[..., None], **options: Any) -> Any:
    """`@later(name, ...)` on a handler that calls `fn`, as if it were written in
    modules/<module>/<feature>/workflow.py under the name's last part."""
    module, feature, handler = name.split(".")

    def handle(**arguments: Any) -> None:
        fn(**arguments)

    handle.__module__ = f"modules.{module}.{feature}.workflow"
    handle.__name__ = handle.__qualname__ = handler
    return later(name, **options)(handle)


def record(handler: Any, **arguments: Any) -> LaterAction:
    """Record an action the way the product does: inside the transaction of the change it follows."""
    with transaction.atomic():
        return handler.record(**arguments)


def fresh(action: LaterAction) -> LaterAction:
    action.refresh_from_db()
    return action


def jobs(action: LaterAction | int, status: str | None = None) -> list[tuple[str, str, datetime | None]]:
    """The queue's jobs for one action: (status, queueing lock, when it may run), oldest first."""
    pk = action if isinstance(action, int) else action.pk
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT status::text, queueing_lock, scheduled_at FROM procrastinate_jobs "
            "WHERE task_name = %s AND args->>'action_id' = %s AND (%s::text IS NULL OR status::text = %s) "
            "ORDER BY id",
            [RUNNER, str(pk), status, status],
        )
        return [(row[0], row[1], row[2]) for row in cursor.fetchall()]


def waiting_jobs(action: LaterAction) -> list[datetime | None]:
    """When each of the action's waiting jobs may run."""
    return [when for _, _, when in jobs(action, "todo")]


def forget_the_jobs(action: LaterAction) -> None:
    """The worker has taken the action's jobs: none is waiting for it any more."""
    with connection.cursor() as cursor:
        cursor.execute(
            "DELETE FROM procrastinate_jobs WHERE task_name = %s AND args->>'action_id' = %s", [RUNNER, str(action.pk)]
        )


def stall(action: LaterAction) -> None:
    """The worker that took the action's job died: the job is `doing`, under a worker with no heartbeat."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO procrastinate_workers (last_heartbeat) VALUES (NOW() - interval '1 hour') RETURNING id"
        )
        worker = cursor.fetchall()[0][0]
        cursor.execute(
            "UPDATE procrastinate_jobs SET status = 'doing', worker_id = %s WHERE task_name = %s "
            "AND args->>'action_id' = %s AND status = 'todo'",
            [worker, RUNNER, str(action.pk)],
        )


def retry_stalled_jobs() -> None:
    """The periodic task, run once here (in the worker, Procrastinate runs it every 10 minutes)."""

    async def once() -> None:
        await tasks.retry_stalled_jobs(timestamp=0)

    async_to_sync(once)()


def in_thread(work: Callable[[], Any]) -> tuple[threading.Thread, dict[str, Any]]:
    """Another worker: `work` in its own thread, with its own database connection."""
    result: dict[str, Any] = {}

    def target() -> None:
        try:
            result["value"] = work()
        except BaseException as error:  # noqa: BLE001  (the test reads it)
            result["error"] = error
        finally:
            with suppress(Exception):
                connections.close_all()

    thread = threading.Thread(target=target)
    thread.start()
    return thread, result


def locked_elsewhere(action: LaterAction) -> bool:
    """Whether another connection finds the action's row locked."""

    def try_lock() -> bool:
        try:
            with transaction.atomic():
                LaterAction.objects.select_for_update(nowait=True).filter(pk=action.pk).first()
        except DatabaseError:
            return True
        return False

    thread, result = in_thread(try_lock)
    thread.join(10)
    return result["value"]


def backend_pid() -> int:
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_backend_pid()")
        return cursor.fetchall()[0][0]


def terminate(pid: int) -> None:
    """The worker's process dies: Postgres ends its connection, and rolls back what it hadn't committed."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_terminate_backend(%s)", [pid])


@contextmanager
def outside_every_scope() -> Iterator[None]:
    token = scoping._current.set(None)
    try:
        yield
    finally:
        scoping._current.reset(token)


def given(name: str, key: str) -> str:
    """The `key` a handler is given for the action `name` recorded with `key` in the scope in force: the
    action's whole address, so the provider never sees one key for two actions. With organisations (E3) it
    starts with the organisation."""
    return f"org{scoping.organisation_in_scope()}:{name}:{key}" if ORGANISATIONS else f"{name}:{key}"


def failing(*, key: str, order_id: int) -> None:
    raise ConnectionError("the provider is down")


def nothing(*, key: str, order_id: int) -> None:
    pass


# --- Recorded with the change ---------------------------------------------------------------------------


@REAL
def test_record_outside_a_transaction_raises():
    refund = declare("orders.cancel_order.refund", nothing)
    with pytest.raises(core_later.OutsideTransaction, match="Fix: "):
        refund.record(key="order:1", order_id=1)
    assert not LaterAction.objects.exists()


@REAL
def test_rollback_leaves_no_action_and_no_job():
    refund = declare("orders.cancel_order.refund", nothing)
    made: list[LaterAction] = []
    with suppress(Rollback), transaction.atomic():
        made.append(refund.record(key="order:1", order_id=1))
        assert len(jobs(made[0])) == 1  # the job is written in the caller's transaction...
        raise Rollback
    (action,) = made
    assert not LaterAction.objects.filter(pk=action.pk).exists()
    assert jobs(action) == []  # ...so the rollback takes it away with the action


@REAL
def test_commit_leaves_one_waiting_action_and_one_job():
    refund = declare("orders.cancel_order.refund", nothing)
    action = fresh(record(refund, key="order:1", order_id=1))
    assert (action.name, action.key, action.payload) == ("orders.cancel_order.refund", "order:1", {"order_id": 1})
    assert (action.status, action.tries, action.last_error, action.done_at) == ("waiting", 0, "", None)
    assert [(status, lock) for status, lock, _ in jobs(action)] == [("todo", f"later:{action.pk}")]


@REAL
def test_the_job_is_written_through_djangos_connection_in_the_worker_too():
    """In the worker, Procrastinate's app runs on a connection pool of its own. A job written through it
    would commit on its own, before the change (or without it): the job must go through Django's."""

    class Refuses:
        def __getattr__(self, name: str) -> Any:
            raise AssertionError(f"the job went through the app's own connector ({name})")

    refund = declare("orders.cancel_order.refund", nothing)
    with core_jobs.app.replace_connector(cast(Any, Refuses())):
        made: list[LaterAction] = []
        with suppress(Rollback), transaction.atomic():
            made.append(refund.record(key="order:1", order_id=1))
            raise Rollback
        action = record(refund, key="order:2", order_id=2)
    assert len(made) == 1 and jobs(made[0]) == []
    assert len(waiting_jobs(action)) == 1


def test_same_name_key_and_payload_twice_is_one_action():
    refund = declare("orders.cancel_order.refund", nothing)
    first = record(refund, key="order:1", order_id=1)
    second = record(refund, key="order:1", order_id=1)
    assert first.pk == second.pk
    assert LaterAction.objects.count() == 1 and len(jobs(first)) == 1


def test_same_key_with_another_payload_raises_and_rolls_back():
    refund = declare("orders.cancel_order.refund", nothing)
    note = declare("orders.cancel_order.note", nothing)
    first = record(refund, key="order:1", order_id=1)
    made: list[LaterAction] = []
    with pytest.raises(KeyConflict, match="order:1"), transaction.atomic():
        made.append(note.record(key="note:1", order_id=1))  # the caller's change...
        refund.record(key="order:1", order_id=2)
    assert not LaterAction.objects.filter(pk=made[0].pk).exists()  # ...is rolled back with it
    assert fresh(first).payload == {"order_id": 1}  # and the first payload is kept, not replaced


def test_payload_and_last_error_hold_no_personal_data(clock):
    refund = declare("orders.cancel_order.refund", nothing)
    for value in ("ana@example.test", "+1 415 555 0100", "Ana Lima", "a" * 65, None, [1], {"a": 1}, float("nan")):
        with pytest.raises(ValueError, match="`customer`") as refused, transaction.atomic():
            refund.record(key="order:1", customer=value)
        assert "ana@example.test" not in str(refused.value) and "Ana" not in str(refused.value)
    with pytest.raises(ValueError, match="key"), transaction.atomic():
        refund.record(key="ana@example.test", order_id=1)
    action = record(refund, key="order:1", order_id=7, total=12.5, paid=True, code="card_v2")  # all of these are kept

    def leaks(*, key: str, order_id: int) -> None:
        raise ValueError("the customer ana@example.test said no")

    leaky = record(declare("orders.cancel_order.leaky", leaks), key="order:1", order_id=7)
    core_later.run(leaky.pk)
    assert fresh(leaky).last_error == "ValueError"  # the class name, never the message
    assert fresh(action).payload == {"order_id": 7, "total": 12.5, "paid": True, "code": "card_v2"}
    row = LaterAction.objects.filter(pk=leaky.pk).values().get()
    assert "@" not in repr(row)


# --- Running it: once, under one lock ---------------------------------------------------------------------


def test_local_handler_and_done_mark_commit_together(clock):
    note = declare("stock.put_back.note", nothing)
    tries: list[int] = []

    def put_back(*, key: str, order_id: int) -> None:
        note.record(key=f"stock:{order_id}", order_id=order_id)  # the handler's own write
        tries.append(1)
        if len(tries) == 1:
            raise RuntimeError("fails after its write")

    action = record(declare("stock.put_back.put_back", put_back), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.last_error) == ("waiting", 1, "RuntimeError")
    assert not LaterAction.objects.filter(name="stock.put_back.note").exists()  # its write was rolled back
    clock.shift(timedelta(minutes=1))
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.done_at) == ("done", 2, now())
    assert LaterAction.objects.filter(name="stock.put_back.note").count() == 1  # committed with the done mark


@REAL
def test_failure_is_recorded_under_the_same_lock_as_the_attempt(clock, monkeypatch):
    action = record(declare("stock.put_back.put_back", failing), key="order:1", order_id=1)
    writing, checked = threading.Event(), threading.Event()
    real = core_later._attempt_failed

    def slow(*args: Any, **kwargs: Any) -> Any:
        writing.set()
        checked.wait(10)
        return real(*args, **kwargs)

    monkeypatch.setattr(core_later, "_attempt_failed", slow)
    worker, result = in_thread(lambda: core_later.run(action.pk))
    assert writing.wait(10)
    held = locked_elsewhere(action)  # while the failure is written, the attempt's lock is still held
    checked.set()
    worker.join(10)
    assert held and "error" not in result
    assert not locked_elsewhere(action)
    assert (fresh(action).status, action.tries, action.last_error) == ("waiting", 1, "ConnectionError")


@REAL
@pytest.mark.parametrize("outside", [False, True], ids=["local", "outside"])
def test_a_late_failure_cannot_overwrite_done(clock, outside):
    """Worker A's attempt fails late. Worker B can't finish while A holds the action (local: the row lock),
    or once B has the claim, A's late failure can't be written over B's success (outside: the claim)."""
    provider = Provider()
    inside, release = threading.Event(), threading.Event()
    calls: list[str] = []

    def refund(*, key: str, order_id: int) -> None:
        calls.append(key)
        provider.refund(order_id, idempotency_key=key)
        if len(calls) == 1:  # worker A: its answer comes late, and it is a failure
            inside.set()
            release.wait(10)
            raise TimeoutError("the provider answered late")

    action = record(declare("orders.cancel_order.refund", refund, outside=outside), key="order:1", order_id=1)
    worker_a, result_a = in_thread(lambda: core_later.run(action.pk))
    assert inside.wait(10)
    if outside:
        clock.shift(timedelta(minutes=3))  # A is slow: its claim runs out, and worker B resumes the action
    core_later.run(action.pk)  # worker B
    release.set()
    worker_a.join(10)
    assert "error" not in result_a
    if outside:
        assert (fresh(action).status, action.tries) == ("done", 2)  # A's late failure changed nothing
        assert provider.calls_by_key[given("orders.cancel_order.refund", "order:1")] == 2 and provider.effects == [
            1
        ]  # the same key: one refund
    else:
        assert len(calls) == 1  # B skipped the row A held, so it couldn't finish in between
        assert (fresh(action).status, action.tries) == ("waiting", 1)
        clock.shift(timedelta(minutes=1))
        core_later.run(action.pk)
        assert (fresh(action).status, action.tries) == ("done", 2)
    core_later.run(action.pk)  # and done stays done
    assert fresh(action).status == "done" and len(calls) == 2


def test_running_the_job_twice_runs_the_handler_once():
    calls: list[int] = []

    def put_back(*, key: str, order_id: int) -> None:
        calls.append(order_id)

    action = record(declare("stock.put_back.put_back", put_back), key="order:1", order_id=1)
    core_later.run(action.pk)
    core_later.run(action.pk)
    assert calls == [1] and (fresh(action).status, action.tries) == ("done", 1)


@REAL
@pytest.mark.parametrize("outside", [False, True], ids=["local", "outside"])
def test_two_workers_at_once_run_the_handler_once(outside):
    inside, release = threading.Event(), threading.Event()
    calls: list[int] = []

    def put_back(*, key: str, order_id: int) -> None:
        calls.append(order_id)
        inside.set()
        release.wait(10)

    action = record(declare("stock.put_back.put_back", put_back, outside=outside), key="order:1", order_id=1)
    worker_a, result_a = in_thread(lambda: core_later.run(action.pk))
    assert inside.wait(10)
    core_later.run(action.pk)  # worker B: the row is locked (local) or claimed (outside), so it does nothing
    release.set()
    worker_a.join(10)
    assert "error" not in result_a
    assert calls == [1] and (fresh(action).status, action.tries) == ("done", 1)


@pytest.mark.parametrize("outside", [False, True], ids=["local", "outside"])
def test_a_job_that_arrives_before_next_try_at_does_nothing(clock, outside):
    calls: list[int] = []

    def put_back(*, key: str, order_id: int) -> None:
        calls.append(order_id)
        raise ConnectionError("down")

    action = record(declare("stock.put_back.put_back", put_back, outside=outside), key="order:1", order_id=1)
    core_later.run(action.pk)
    due = fresh(action).next_try_at
    forget_the_jobs(action)
    clock.shift(timedelta(seconds=30))
    core_later.run(action.pk)  # early: a nudge from the sweep, say
    assert calls == [1] and (fresh(action).tries, action.status, action.next_try_at) == (1, "waiting", due)
    assert (action.claim, action.claimed_until) == ("", None)  # an early job claims nothing
    assert waiting_jobs(action) == [due]  # it leaves a job for when the action is due, and nothing else


# --- Recovery, stated -------------------------------------------------------------------------------------


def test_five_tries_wait_1_5_25_and_120_minutes(clock):
    action = record(declare("orders.cancel_order.refund", failing), key="order:1", order_id=1)
    forget_the_jobs(action)  # the worker took the job: it runs the first try
    waits = []
    for _ in range(5):
        core_later.run(action.pk)
        if fresh(action).status == "waiting":
            waits.append(action.next_try_at - now())
            assert waiting_jobs(action)[-1] == action.next_try_at
            forget_the_jobs(action)
            clock.move_to(action.next_try_at)
    assert waits == [timedelta(minutes=m) for m in (1, 5, 25, 120)]
    assert (action.status, action.tries, action.last_error) == ("needs_person", 5, "ConnectionError")
    assert waiting_jobs(action) == []


def test_a_longer_tries_repeats_the_last_wait(clock):
    action = record(declare("orders.cancel_order.refund", failing, tries=7), key="order:1", order_id=1)
    waits = []
    while fresh(action).status == "waiting":
        core_later.run(action.pk)
        if fresh(action).status == "waiting":
            waits.append(action.next_try_at - now())
            clock.move_to(action.next_try_at)
    assert waits == [timedelta(minutes=m) for m in (1, 5, 25, 120, 120, 120)] and action.tries == 7


def test_retryable_failure_waits_then_needs_person_after_the_last_try(clock):
    action = record(declare("orders.cancel_order.refund", failing, tries=2), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.next_try_at) == ("waiting", 1, now() + timedelta(minutes=1))
    clock.shift(timedelta(minutes=1))
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.last_error) == ("needs_person", 2, "ConnectionError")
    assert action in core_later.waiting_on_a_person()


def test_permanent_failure_is_failed_at_once_and_never_retried(clock):
    calls: list[int] = []

    def refund(*, key: str, order_id: int) -> None:
        calls.append(order_id)
        raise Permanent("card_declined")

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    forget_the_jobs(action)
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.last_error) == ("failed", 1, "card_declined")
    clock.shift(timedelta(hours=3))
    assert core_later.sweep() == 0
    core_later.run(action.pk)
    assert calls == [1] and waiting_jobs(action) == []
    with pytest.raises(ValueError, match="short code"):
        Permanent("the card of ana@example.test was declined")


def test_a_handler_that_cannot_be_found_waits_for_a_person(capsys):
    """A worker of an older release has no handler for a new action. The action is never failed for good:
    it waits for a person, `make later` lists it, and a plain RETRY runs it once a worker has the handler."""
    calls: list[int] = []

    def refund(*, key: str, order_id: int) -> None:
        calls.append(order_id)

    action = record(declare("orders.cancel_order.refund", refund), key="order:1", order_id=1)
    forget_the_jobs(action)
    with core_later.isolated():  # a worker that has no such handler (and no such workflow.py)
        core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.last_error) == ("needs_person", 0, "no_handler")
    assert action in core_later.waiting_on_a_person() and waiting_jobs(action) == []
    call_command("later_actions")
    assert f"{action.pk} orders.cancel_order.refund order:1" in capsys.readouterr().out
    call_command("later_actions", retry=action.pk)  # no CHECKED: nothing was called
    assert fresh(action).status == "waiting" and len(waiting_jobs(action)) == 1
    core_later.run(action.pk)  # the new worker
    assert (fresh(action).status, action.tries) == ("done", 1) and calls == [1]


def test_a_worker_without_the_handler_leaves_a_claimed_action_alone(clock):
    """While a release goes out, an older worker has no such handler. The action another worker is calling
    the provider for is that worker's: the older one may not write `failed` over its result."""
    seen: list[tuple[str, str]] = []

    def refund(*, key: str, order_id: int) -> None:
        with core_later.isolated():  # the older worker takes a job for the action meanwhile
            core_later.run(action.pk)
        seen.append((fresh(action).status, action.last_error))

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert seen == [("waiting", "")] and (fresh(action).status, action.last_error) == ("done", "")


def test_a_claim_that_ran_out_and_no_handler_needs_a_person(clock):
    """A worker called the provider and died; the worker that comes next has no such handler, so it can't
    know whether calling again is safe. A person checks: never `failed`, which nobody would look at."""

    def refund(*, key: str, order_id: int) -> None:
        raise WorkerDied

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    with pytest.raises(WorkerDied):
        core_later.run(action.pk)
    clock.shift(timedelta(minutes=3))
    with core_later.isolated():
        core_later.run(action.pk)
    assert (fresh(action).status, action.last_error, action.claim) == ("needs_person", "outcome_unknown", "")
    with pytest.raises(CommandError, match="CHECKED=1"):
        call_command("later_actions", retry=action.pk)


@REAL
def test_a_worker_without_the_handler_does_not_wait_for_a_running_local_action():
    inside, release = threading.Event(), threading.Event()

    def put_back(*, key: str, order_id: int) -> None:
        inside.set()
        release.wait(10)
        raise ConnectionError("down")

    action = record(declare("stock.put_back.put_back", put_back), key="order:1", order_id=1)
    worker_a, result_a = in_thread(lambda: core_later.run(action.pk))
    assert inside.wait(10)
    registry = dict(core_later._registry)
    core_later._registry.clear()  # the older worker has no such handler (worker A is past looking it up)
    older, result_older = in_thread(lambda: core_later.run(action.pk))
    try:
        older.join(5)
        finished = not older.is_alive()  # it skipped the locked row: it didn't wait to fail it
    finally:
        core_later._registry.update(registry)
        release.set()
        worker_a.join(10)
        older.join(10)
    assert finished and "error" not in result_a and "error" not in result_older
    assert (fresh(action).status, action.tries, action.last_error) == ("waiting", 1, "ConnectionError")


@REAL
def test_a_killed_worker_leaves_a_local_action_as_it_was(clock):
    """The known limit: a local handler that kills its worker isn't counted as a try (the stalled-job retry
    runs it again). Postgres rolls the attempt back, the handler's write with it, and frees the row."""
    note = declare("stock.put_back.note", nothing)
    inside, release = threading.Event(), threading.Event()
    calls: list[int] = []

    def put_back(*, key: str, order_id: int) -> None:
        calls.append(order_id)
        note.record(key="stock:1", order_id=order_id)
        if len(calls) == 1:
            inside.set()
            release.wait(10)

    action = record(declare("stock.put_back.put_back", put_back), key="order:1", order_id=1)
    pid: dict[str, int] = {}

    def worker() -> None:
        pid["a"] = backend_pid()
        core_later.run(action.pk)

    worker_a, result_a = in_thread(worker)
    assert inside.wait(10)
    terminate(pid["a"])
    release.set()
    worker_a.join(10)
    assert isinstance(result_a.get("error"), Error)
    assert (fresh(action).status, action.tries) == ("waiting", 0)
    assert not LaterAction.objects.filter(name="stock.put_back.note").exists() and not locked_elsewhere(action)
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries) == ("done", 1) and calls == [1, 1]


# --- Telling the feature that core gives up ---------------------------------------------------------------------


class Told:
    """A feature's `gave_up`: it writes (an action of its own, so a rollback shows), and keeps what it was given."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.note = declare("orders.cancel_order.note", nothing)

    def __call__(self, *, key: str, error: str, order_id: int) -> None:
        self.calls.append({"key": key, "error": error, "order_id": order_id})
        self.note.record(key=f"told:{len(self.calls)}", order_id=order_id)

    def writes(self) -> int:
        return LaterAction.objects.filter(name=self.note.name).count()


def raising(error: Exception) -> Callable[..., None]:
    def handler(*, key: str, order_id: int) -> None:
        raise error

    return handler


@pytest.mark.parametrize(
    ("options", "raised", "status", "error"),
    [
        ({"tries": 1}, ConnectionError("down"), "needs_person", "ConnectionError"),
        ({"tries": 1, "outside": True}, ConnectionError("down"), "needs_person", "ConnectionError"),
        ({"outside": True}, Permanent("card_declined"), "failed", "card_declined"),
        ({"outside": True, "idempotent": False}, TimeoutError("late"), "needs_person", "outcome_unknown"),
    ],
    ids=["the last try, local", "the last try, outside", "permanent", "outcome unknown"],
)
def test_the_feature_is_told_once_when_core_gives_up(options, raised, status, error):
    told = Told()
    refund = declare("orders.cancel_order.refund", raising(raised), gave_up=told, **options)
    action = record(refund, key="order:1", order_id=1)
    core_later.run(action.pk)
    core_later.run(action.pk)  # a second job for it
    assert fresh(action).status == status
    assert told.calls == [{"key": given("orders.cancel_order.refund", "order:1"), "error": error, "order_id": 1}]
    assert told.writes() == 1


def test_the_feature_is_not_told_while_tries_are_left(clock):
    told = Told()
    action = record(declare("orders.cancel_order.refund", failing, tries=2, gave_up=told), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert fresh(action).status == "waiting" and told.calls == []
    clock.move_to(action.next_try_at)
    core_later.run(action.pk)
    assert fresh(action).status == "needs_person" and len(told.calls) == 1
    core_later.retry_action(action.pk)  # a person tries it again, and it fails again: it gives up a second time
    core_later.run(action.pk)
    assert fresh(action).status == "needs_person" and len(told.calls) == 2


@pytest.mark.parametrize(
    ("options", "error"),
    [({"tries": 1}, "claim_expired"), ({"idempotent": False}, "outcome_unknown")],
    ids=["no tries left", "outcome unknown"],
)
def test_the_feature_is_told_when_the_worker_died(clock, options, error):
    told = Told()

    def refund(*, key: str, order_id: int) -> None:
        raise WorkerDied

    handler = declare("orders.cancel_order.refund", refund, outside=True, gave_up=told, **options)
    action = record(handler, key="order:1", order_id=1)
    with pytest.raises(WorkerDied):
        core_later.run(action.pk)
    assert fresh(action).status == "waiting" and told.calls == []
    clock.shift(timedelta(minutes=11))
    core_later.run(action.pk)
    core_later.run(action.pk)
    assert (fresh(action).status, action.last_error, action.claim) == ("needs_person", error, "")
    assert [call["error"] for call in told.calls] == [error] and told.writes() == 1


@REAL
@pytest.mark.parametrize("outside", [False, True], ids=["local", "outside"])
@pytest.mark.parametrize("fails", ["at once", "at the commit"])
def test_a_gave_up_that_fails_takes_back_only_its_own_writes(caplog, outside, fails):
    note = declare("orders.cancel_order.note", nothing)

    def stuck(*, key: str, error: str, order_id: int) -> None:
        note.record(key="told", order_id=order_id)
        if fails == "at once":
            raise RuntimeError("a bug in the feature")
        with connection.cursor() as cursor:  # a link the database checks only at the commit
            cursor.execute("CREATE TEMP TABLE one (id int PRIMARY KEY) ON COMMIT DROP")
            cursor.execute(
                "CREATE TEMP TABLE linked (one int REFERENCES one DEFERRABLE INITIALLY DEFERRED) ON COMMIT DROP"
            )
            cursor.execute("INSERT INTO linked VALUES (1)")

    refund = declare("orders.cancel_order.refund", failing, tries=1, outside=outside, gave_up=stuck)
    action = record(refund, key="order:1", order_id=1)
    core_later.run(action.pk)
    assert (fresh(action).status, action.last_error) == ("needs_person", "ConnectionError")
    assert not LaterAction.objects.filter(name=note.name).exists()
    assert "its gave_up failed too" in caplog.text


@REAL
def test_a_worker_that_dies_while_telling_leaves_the_action_to_the_next(clock):
    told, died = Told(), []

    def stuck(**arguments: Any) -> None:
        if not died:
            died.append(1)
            raise WorkerDied
        told(**arguments)

    refund = declare("orders.cancel_order.refund", failing, tries=1, outside=True, gave_up=stuck)
    action = record(refund, key="order:1", order_id=1)
    with pytest.raises(WorkerDied):
        core_later.run(action.pk)
    assert fresh(action).status == "waiting"  # the mark isn't written without the feature being told
    clock.shift(timedelta(minutes=11))
    core_later.run(action.pk)
    assert fresh(action).status == "needs_person" and len(told.calls) == told.writes() == 1


def test_a_gave_up_the_runner_cannot_call_is_refused_before_the_worker_needs_it():
    async def later_on(*, key: str, error: str, order_id: int) -> None: ...

    def no_error(*, key: str, order_id: int) -> None: ...

    def other_ids(*, key: str, error: str) -> None: ...

    for gave_up in (later_on, no_error):
        with pytest.raises(ValueError, match="Fix: def "):
            declare("orders.cancel_order.refund", nothing, gave_up=gave_up)
    refund = declare("orders.cancel_order.refund", nothing, gave_up=other_ids)
    with pytest.raises(ValueError, match="gave_up.*Fix: "), transaction.atomic():
        refund.record(key="order:1", order_id=1)


def test_a_gave_up_that_would_be_taken_and_do_nothing_is_refused():
    """Each of these was accepted once, and the feature never heard."""

    def takes_all(**given: Any) -> None: ...

    def waits(**given: Any) -> Any:
        yield

    class Waits:
        async def __call__(self, **given: Any) -> None: ...

    def no_error(*, key: str) -> None: ...

    other_action = declare("orders.cancel_order.stuck", takes_all)
    for gave_up in (other_action, waits, Waits(), functools.partial(no_error, key="a"), "stuck"):
        with pytest.raises(ValueError, match="needs a plain `gave_up` function.*Fix: "):
            declare("orders.cancel_order.refund", takes_all, gave_up=gave_up)
    refund = declare("orders.cancel_order.refund", takes_all, gave_up=takes_all)
    with pytest.raises(ValueError, match="argument called `error`.*another name"), transaction.atomic():
        refund.record(key="order:1", error=3)


# --- Outside services ----------------------------------------------------------------------------------------


@REAL
def test_outside_handler_holds_no_row_lock_during_the_call():
    seen: dict[str, bool] = {}

    def refund(*, key: str, order_id: int) -> None:
        seen["in a transaction"] = connection.in_atomic_block
        seen["row locked"] = locked_elsewhere(action)

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert seen == {"in a transaction": False, "row locked": False}
    assert fresh(action).status == "done"


def test_outside_handler_rerun_after_a_crash_passes_the_same_key(clock):
    provider = Provider()

    def refund(*, key: str, order_id: int) -> None:
        provider.refund(order_id, idempotency_key=key)
        if len(provider.calls_by_key) == 1 and provider.calls_by_key[key] == 1:
            raise WorkerDied  # the provider has refunded; the worker dies before it records that

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    with pytest.raises(WorkerDied):
        core_later.run(action.pk)
    assert (fresh(action).status, action.tries, bool(action.claim)) == ("waiting", 1, True)
    core_later.run(action.pk)  # the claim hasn't run out: nobody calls again yet
    assert provider.calls_by_key[given("orders.cancel_order.refund", "order:1")] == 1
    clock.shift(timedelta(minutes=2, seconds=1))
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries, action.claim) == ("done", 2, "")
    assert provider.calls_by_key[given("orders.cancel_order.refund", "order:1")] == 2 and provider.effects == [
        1
    ]  # called twice, refunded once


def test_a_settle_with_a_stale_claim_changes_nothing():
    def refund(*, key: str, order_id: int) -> None:
        # Meanwhile this worker's claim ran out and another worker claimed the action.
        LaterAction.objects.filter(key="order:1").update(claim="another-worker")

    action = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:1", order_id=1)
    core_later.run(action.pk)
    assert (fresh(action).status, action.claim, action.done_at) == ("waiting", "another-worker", None)


def test_no_idempotency_and_an_unknown_outcome_needs_a_person(clock):
    provider = Provider()

    def send(*, key: str, order_id: int) -> None:
        provider.refund(order_id, idempotency_key=None)  # this provider takes no key
        raise WorkerDied  # it has acted; the worker dies before recording it

    action = record(
        declare("orders.cancel_order.send", send, outside=True, idempotent=False), key="order:1", order_id=1
    )
    with pytest.raises(WorkerDied):
        core_later.run(action.pk)
    forget_the_jobs(action)
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 1  # the sweep nudges it (its claim ran out)...
    core_later.run(action.pk)  # ...and the runner doesn't call again: nobody knows if it went through
    assert (fresh(action).status, action.last_error, action.tries) == ("needs_person", "outcome_unknown", 1)
    forget_the_jobs(action)
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 0 and waiting_jobs(action) == []  # nothing nudges it any more
    core_later.run(action.pk)  # nor does a job that still comes (the stalled-job retry's, say)
    assert provider.effects == [1] and fresh(action).status == "needs_person"


@pytest.mark.parametrize(
    "raised",
    [TimeoutError("read timed out"), ConnectionResetError("connection reset"), RuntimeError("unexpected")],
    ids=["a timeout", "a dropped connection", "an unexpected exception"],
)
def test_no_idempotency_and_an_ambiguous_result_needs_a_person_at_once(raised):
    provider = Provider()

    def send(*, key: str, order_id: int) -> None:
        provider.refund(order_id, idempotency_key=None)
        raise raised

    action = record(
        declare("orders.cancel_order.send", send, outside=True, idempotent=False), key="order:1", order_id=1
    )
    forget_the_jobs(action)
    core_later.run(action.pk)
    assert (fresh(action).status, action.last_error, action.tries) == ("needs_person", "outcome_unknown", 1)
    assert waiting_jobs(action) == []  # no next try is queued
    core_later.run(action.pk)
    assert provider.effects == [1]


def test_no_idempotency_and_a_request_that_never_left_is_retried(clock):
    calls: list[int] = []

    def send(*, key: str, order_id: int) -> None:
        calls.append(order_id)
        if len(calls) == 1:
            raise NotSent  # the adapter knows the request never left

    action = record(
        declare("orders.cancel_order.send", send, outside=True, idempotent=False), key="order:1", order_id=1
    )
    forget_the_jobs(action)
    core_later.run(action.pk)
    assert (fresh(action).status, action.last_error, action.tries) == ("waiting", "NotSent", 1)
    assert waiting_jobs(action) == [now() + timedelta(minutes=1)]
    clock.shift(timedelta(minutes=1))
    core_later.run(action.pk)
    assert (fresh(action).status, action.tries) == ("done", 2) and calls == [1, 1]


@REAL
@pytest.mark.parametrize("keyed", [True, False], ids=["with a key", "with no key"])
def test_the_provider_acts_and_the_worker_dies_before_recording(clock, keyed):
    """The failure window (acceptance scenario 6): the fake applies the refund, and the worker's process dies
    before the settle step. The claim runs out and another worker resumes."""
    provider = Provider()
    acted, died = threading.Event(), threading.Event()

    def refund(*, key: str, order_id: int) -> None:
        provider.refund(order_id, idempotency_key=key if keyed else None)
        if not died.is_set():  # the first worker: the provider has acted, and now its process dies
            acted.set()
            died.wait(10)

    handler = declare("orders.cancel_order.refund", refund, outside=True, idempotent=keyed)
    action = record(handler, key="order:1", order_id=1)
    pid: dict[str, int] = {}

    def worker() -> None:
        pid["a"] = backend_pid()
        core_later.run(action.pk)

    worker_a, result_a = in_thread(worker)
    assert acted.wait(10)
    terminate(pid["a"])
    died.set()
    worker_a.join(10)
    assert isinstance(result_a.get("error"), Error)  # its settle never reached the database
    assert (fresh(action).status, action.tries, bool(action.claim)) == ("waiting", 1, True)
    clock.shift(timedelta(minutes=3))  # the claim runs out
    core_later.run(action.pk)  # another worker (the sweep's job, or the stalled-job retry's)
    if keyed:
        assert (fresh(action).status, action.tries) == ("done", 2)
        assert provider.calls_by_key[given("orders.cancel_order.refund", "order:1")] == 2 and provider.effects == [1]
        return
    assert (fresh(action).status, action.last_error) == ("needs_person", "outcome_unknown")
    assert provider.effects == [1]  # nothing called the provider again
    assert action in core_later.waiting_on_a_person()  # `make later` lists it
    with pytest.raises(CommandError, match="CHECKED=1"):
        call_command("later_actions", retry=action.pk)
    call_command("later_actions", done=action.pk)  # a person checked the provider: it happened
    assert (fresh(action).status, action.claim) == ("done", "")
    assert provider.effects == [1]


# --- Organisations (E3) ----------------------------------------------------------------------------------------

if ORGANISATIONS:

    def test_the_same_key_in_two_organisations_is_two_actions(shop):
        refund = declare("orders.cancel_order.refund", nothing)
        other = apps.get_model(scoping.ORGANISATION_MODEL).objects.create(name="Shop B")
        mine = record(refund, key="order:1", order_id=1)
        with scoping.scoped(other):
            theirs = record(refund, key="order:1", order_id=2)  # another payload: no KeyConflict
            assert record(refund, key="order:1", order_id=2).pk == theirs.pk
        assert mine.pk != theirs.pk and record(refund, key="order:1", order_id=1).pk == mine.pk
        assert [(a.organisation_id, a.payload) for a in LaterAction.objects.order_by("pk")] == [
            (shop.pk, {"order_id": 1}),
            (other.pk, {"order_id": 2}),
        ]

    def test_the_same_key_in_two_organisations_reaches_the_provider_as_two_keys(shop):
        """The handler passes its `key` on as the provider's idempotency key. Were it the recorded key alone,
        the provider would answer Shop B's refund with Shop A's, and Shop B's would never happen."""
        provider = Provider()
        keys: list[str] = []

        def refund(*, key: str, order_id: int) -> None:
            keys.append(key)
            provider.refund(order_id, idempotency_key=key)

        handler = declare("orders.cancel_order.refund", refund, outside=True)
        other = apps.get_model(scoping.ORGANISATION_MODEL).objects.create(name="Shop B")
        mine = record(handler, key="month:2026-12", order_id=1)
        with scoping.scoped(other):
            theirs = record(handler, key="month:2026-12", order_id=2)
        with scoping.unscoped("a refund run across every shop"):
            every = record(handler, key="month:2026-12", order_id=3)
        with outside_every_scope():
            for action in (mine, theirs, every):
                core_later.run(action.pk)
        name = "orders.cancel_order.refund"
        assert keys == [f"org{shop.pk}:{name}:month:2026-12", f"org{other.pk}:{name}:month:2026-12"] + [
            f"all:{name}:month:2026-12"
        ]
        assert provider.effects == [1, 2, 3]  # each organisation's refund happened
        assert [a.key for a in LaterAction.objects.order_by("pk")] == ["month:2026-12"] * 3  # as recorded

    def test_an_organisation_with_later_actions_cannot_be_deleted(shop):
        record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
        with pytest.raises(ProtectedError):
            shop.delete()

    def test_an_action_runs_in_the_organisation_it_was_recorded_in(shop):
        seen: list[Any] = []

        def look(*, key: str, order_id: int) -> None:
            seen.append(scoping.organisation_in_scope())

        refund = declare("orders.cancel_order.refund", look)
        other = apps.get_model(scoping.ORGANISATION_MODEL).objects.create(name="Shop B")
        mine = record(refund, key="order:1", order_id=1)
        with scoping.scoped(other):
            theirs = record(refund, key="order:1", order_id=1)
        with outside_every_scope():  # the worker starts outside every scope
            core_later.run(mine.pk)
            core_later.run(theirs.pk)
        assert seen == [shop.pk, other.pk]

    def test_record_outside_an_organisation_scope_is_refused():
        seen: list[Any] = []

        def look(*, key: str, order_id: int) -> None:
            seen.append(scoping.organisation_in_scope())
            seen.append(scoping._current.get() is scoping._ALL)  # inside unscoped()

        refund = declare("orders.cancel_order.refund", look)
        with outside_every_scope():
            with pytest.raises(scoping.UnscopedQuery, match="core.LaterAction"):
                record(refund, key="order:1", order_id=1)
            with scoping.unscoped("a nightly refund run across every shop"):
                action = record(refund, key="order:1", order_id=1)
            core_later.run(action.pk)
        assert fresh(action).organisation_id is None and fresh(action).status == "done"
        assert seen == [None, True]  # it ran inside unscoped(), as it was recorded

else:

    def test_uniqueness_is_name_and_key_without_organisations():
        refund = declare("orders.cancel_order.refund", nothing)
        first = record(refund, key="order:1", order_id=1)
        assert record(refund, key="order:1", order_id=1).pk == first.pk
        constraints = list(LaterAction._meta.constraints)
        assert [tuple(cast(Any, c).fields) for c in constraints] == [("name", "key")]
        with pytest.raises(IntegrityError), transaction.atomic():
            LaterAction.objects.create(name=first.name, key=first.key, payload={}, payload_sha="0" * 64)

    def test_no_organisation_column_without_organisations():
        assert "organisation" not in {field.name for field in LaterAction._meta.get_fields()}
        with connection.cursor() as cursor:
            columns = [c.name for c in connection.introspection.get_table_description(cursor, "core_later_action")]
        assert "organisation_id" not in columns and "name" in columns


# --- make later ----------------------------------------------------------------------------------------------


def exhausted(handler: Any, key: str) -> LaterAction:
    """An action that used its last try and waits for a person."""
    action = record(handler, key=key, order_id=1)
    LaterAction.objects.filter(pk=action.pk).update(status="needs_person", tries=5, last_error="ConnectionError")
    forget_the_jobs(action)
    return fresh(action)


def test_retry_of_an_unknown_outcome_is_refused_until_it_is_marked_checked(clock):
    send = declare("orders.cancel_order.send", failing, outside=True, idempotent=False)
    action = record(send, key="order:1", order_id=1)
    forget_the_jobs(action)
    core_later.run(action.pk)
    assert fresh(action).last_error == "outcome_unknown"
    with pytest.raises(CommandError, match="CHECKED=1"):
        call_command("later_actions", retry=action.pk)
    assert fresh(action).status == "needs_person" and waiting_jobs(action) == []
    with pytest.raises(CommandError, match="RETRY"):
        call_command("later_actions", checked=True)
    call_command("later_actions", retry=action.pk, checked=True)
    assert (fresh(action).status, action.last_error, action.next_try_at) == ("waiting", "", now())
    assert waiting_jobs(action) == [None]


def test_done_and_retry_commands_settle_a_needs_person_action(capsys):
    refund = declare("orders.cancel_order.refund", nothing)
    done, retried = exhausted(refund, "order:1"), exhausted(refund, "order:2")
    call_command("later_actions")
    listed = capsys.readouterr().out
    assert f"{done.pk} " in listed and f"{retried.pk} " in listed and "ConnectionError" in listed
    call_command("later_actions", done=done.pk)
    call_command("later_actions", retry=retried.pk)
    assert (fresh(done).status, done.done_at is not None) == ("done", True)
    assert fresh(retried).status == "waiting" and len(waiting_jobs(retried)) == 1
    for refused in ({"done": done.pk}, {"retry": retried.pk}, {"retry": 999999}):
        with pytest.raises(CommandError):
            call_command("later_actions", **refused)
    call_command("later_actions")
    assert "No later action is waiting for a person" in capsys.readouterr().out
    core_later.run(retried.pk)
    assert fresh(retried).status == "done"


def test_the_list_as_json_is_what_make_health_reads(capsys, clock):
    """Ids and short codes only, and nothing changed: the payload stays in the database."""
    refund = declare("orders.cancel_order.refund", nothing)
    stuck, waits = exhausted(refund, "order:1"), record(refund, key="order:2", order_id=2)
    LaterAction.objects.filter(pk=waits.pk).update(created_at=now() - timedelta(hours=25))
    record(refund, key="order:3", order_id=3)
    capsys.readouterr()
    call_command("later_actions", json=True)
    row = {"id": stuck.pk, "name": stuck.name, "key": "order:1", "status": "needs_person"}
    said = json.loads(capsys.readouterr().out)
    assert said == {"person": [{**row, "last_error": "ConnectionError"}], "waiting_over_a_day": 1}
    assert fresh(waits).status == "waiting"


@pytest.mark.parametrize("status", ["waiting", "done", "failed"])
@pytest.mark.parametrize("last_error", ["", "ConnectionError", "outcome_unknown", "no_handler"])
def test_retry_and_done_are_only_for_an_action_waiting_for_a_person(status, last_error):
    """Whatever its last error says: an action a worker may still run, a finished one and a failed one are
    left as they are, and no job is queued."""
    action = record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
    LaterAction.objects.filter(pk=action.pk).update(status=status, last_error=last_error, tries=3)
    forget_the_jobs(action)
    before = LaterAction.objects.filter(pk=action.pk).values().get()
    for answer in ({"retry": action.pk}, {"retry": action.pk, "checked": True}, {"done": action.pk}):
        with pytest.raises(CommandError, match="isn't waiting for a person"):
            call_command("later_actions", **answer)
    assert LaterAction.objects.filter(pk=action.pk).values().get() == before and jobs(action) == []


# --- One job per action; the sweep and the stalled-job retry ---------------------------------------------------


def test_each_defer_carries_the_action_queueing_lock(clock):
    refund = declare("orders.cancel_order.refund", failing, tries=2)
    action = record(refund, key="order:1", order_id=1)
    locks = [lock for _, lock, _ in jobs(action)]  # recorded
    forget_the_jobs(action)
    core_later.run(action.pk)  # a retry
    locks += [lock for _, lock, _ in jobs(action)]
    forget_the_jobs(action)
    clock.shift(timedelta(minutes=11))
    core_later.sweep()  # the sweep
    locks += [lock for _, lock, _ in jobs(action)]
    forget_the_jobs(action)
    core_later.run(action.pk)  # the last try: a person's turn
    call_command("later_actions", retry=action.pk)  # make later RETRY=<id>
    locks += [lock for _, lock, _ in jobs(action)]
    assert locks == [f"later:{action.pk}"] * 4


def test_sweep_does_not_queue_a_second_job(clock):
    action = record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 0  # its job is still waiting
    assert len(waiting_jobs(action)) == 1


def test_waiting_action_without_a_job_is_picked_up_by_the_sweep(clock):
    def held(*, key: str, order_id: int) -> None:
        raise WorkerDied

    action = record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
    claimed = record(declare("orders.cancel_order.held", held, outside=True), key="order:2", order_id=2)
    with pytest.raises(WorkerDied):
        core_later.run(claimed.pk)  # claimed for 2 minutes, by a worker that died
    forget_the_jobs(action)
    forget_the_jobs(claimed)
    assert core_later.sweep() == 0  # touched less than 10 minutes ago: its job may still be on its way
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 2
    assert waiting_jobs(action) == [now()] and waiting_jobs(claimed) == [now()]
    LaterAction.objects.filter(pk=claimed.pk).update(claimed_until=now() + timedelta(minutes=1))
    forget_the_jobs(claimed)
    assert core_later.sweep() == 0  # a claim that hasn't run out is left alone


@REAL
def test_stalled_job_is_retried_by_the_periodic_task():
    action = record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
    stall(action)
    assert [status for status, _, _ in jobs(action)] == ["doing"]
    retry_stalled_jobs()
    assert [status for status, _, _ in jobs(action)] == ["todo"]


@REAL
def test_leftovers_are_deleted_each_night():
    StoredFile.objects.create(name="a", data=b"a", size=1, created_at=now() - timedelta(days=2))
    for key, days in (("old", -1), ("new", 1)):
        Session.objects.create(session_key=key, session_data="", expire_date=now() + timedelta(days=days))
    tasks.delete_leftovers(timestamp=0)
    assert not StoredFile.objects.exists()
    assert [s.session_key for s in Session.objects.all()] == ["new"]


@REAL
def test_the_queues_old_rows_are_deleted_each_night():
    old = [("succeeded", 11), ("succeeded", 9), ("failed", 11), ("failed", 91), ("todo", 91)]
    with connection.cursor() as cursor:
        for status, days in old:
            cursor.execute(
                "INSERT INTO procrastinate_jobs (queue_name, task_name, status) VALUES ('default', %s, 'todo') "
                "RETURNING id",
                [f"{status} {days}"],
            )
            job_id = cursor.fetchall()[0][0]
            cursor.execute(
                "UPDATE procrastinate_jobs SET status = %s::procrastinate_job_status WHERE id = %s", [status, job_id]
            )
            cursor.execute(
                "INSERT INTO procrastinate_events (job_id, type) SELECT %s, %s::procrastinate_job_event_type "
                "WHERE %s <> 'todo'",
                [job_id, status if status != "todo" else "deferred", status],
            )
            cursor.execute(
                "UPDATE procrastinate_events SET at = NOW() - make_interval(days => %s) WHERE job_id = %s",
                [days, job_id],
            )

    async def once() -> None:
        await tasks.delete_old_jobs(timestamp=0)

    async_to_sync(once)()
    with connection.cursor() as cursor:
        cursor.execute("SELECT task_name FROM procrastinate_jobs WHERE task_name LIKE '% %' ORDER BY id")
        assert [name for (name,) in cursor.fetchall()] == ["succeeded 9", "failed 11", "todo 91"]


@REAL
def test_a_stalled_job_whose_action_has_a_waiting_job_is_closed(clock):
    """The sweep queued a new job before the stalled one was retried: the queueing lock allows one waiting
    job, so the stalled one is closed (failed) and the waiting one does the work."""
    action = record(declare("orders.cancel_order.refund", nothing), key="order:1", order_id=1)
    stall(action)
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 1
    retry_stalled_jobs()
    assert [status for status, _, _ in jobs(action)] == ["failed", "todo"]


# --- The name is the address -------------------------------------------------------------------------------------


def test_a_name_that_does_not_match_its_file_is_refused():
    def refund(*, key: str, order_id: int) -> None: ...

    refund.__module__ = "modules.orders.cancel_order.workflow"
    for name in (
        "orders.refund",
        "orders.cancel_order.refund.now",
        "payments.cancel_order.refund",
        "orders.cancel_items.refund",
        "orders.cancel_order.give_back",
        "Orders.cancel_order.refund",
    ):
        with pytest.raises(ValueError, match="Fix: "):
            later(name)(refund)
    refund.__module__ = "modules.orders.cancel_order.service"
    with pytest.raises(ValueError, match="workflow.py"):
        later("orders.cancel_order.refund")(refund)
    refund.__module__ = "modules.orders.cancel_order.workflow"
    assert later("orders.cancel_order.refund")(refund).name == "orders.cancel_order.refund"
    with pytest.raises(ValueError, match="idempotent"):
        declare("orders.cancel_order.put_back", nothing, idempotent=False)  # a local handler has no provider
    with pytest.raises(ValueError, match="tries"):
        declare("orders.cancel_order.put_back", nothing, tries=0)


def forget_probe_flow() -> None:
    """The next test's probe feature is another folder: this process forgets the one it imported."""
    for name in ("modules.core.probe_flow.workflow", "modules.core.probe_flow"):
        sys.modules.pop(name, None)
    importlib.invalidate_caches()


def probe_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, options: str = "") -> tuple[Any, list[str]]:
    """A feature of core's that only one test sees (a folder added to the package's path): its workflow.py
    declares `core.probe_flow.ping`, whose handler is `body`. Returns the handler, declared in this process
    to record with, and the command of a real worker process that sees the feature, on the test database."""
    import modules.core

    extra = tmp_path / "extra"
    (extra / "probe_flow").mkdir(parents=True)
    (extra / "probe_flow" / "__init__.py").write_text("")
    (extra / "probe_flow" / "workflow.py").write_text(
        "import time\nfrom pathlib import Path\n\nfrom modules.core.api import later\n\n"
        f"HERE = Path({str(tmp_path)!r})\n\n\n"
        f'@later("core.probe_flow.ping"{options})\n'
        "def ping(*, key: str, number: int) -> None:\n" + body
    )
    (tmp_path / "probe_settings.py").write_text(
        "import modules.core\n\n"
        "from config.settings.test import *  # noqa: F403\n"
        "from config.settings.test import DATABASES\n\n"
        f"modules.core.__path__.append({str(extra)!r})\n"
        f'DATABASES["default"]["NAME"] = {connection.settings_dict["NAME"]!r}\n'
    )
    monkeypatch.setattr(modules.core, "__path__", [*modules.core.__path__, str(extra)])
    try:
        ping = importlib.import_module("modules.core.probe_flow.workflow").ping
    finally:
        forget_probe_flow()
    worker = [sys.executable, "manage.py", "procrastinate", "--settings=probe_settings", f"--pythonpath={tmp_path}"]
    return ping, [*worker, "worker"]


def test_two_actions_with_one_key_reach_the_provider_as_two_keys():
    """An action is one (name, key): two handlers may both record `order:7`. Each passes its `key` on as the
    provider's idempotency key, so the key a handler is given carries the action's name too: or the provider
    would answer the shipping refund with the order refund's result, and it would never happen."""
    provider = Provider()

    def refund(*, key: str, order_id: int) -> None:
        provider.refund(order_id, idempotency_key=key)

    order = record(declare("orders.cancel_order.refund", refund, outside=True), key="order:7", order_id=7)
    shipping = record(declare("orders.cancel_order.refund_shipping", refund, outside=True), key="order:7", order_id=8)
    core_later.run(order.pk)
    core_later.run(shipping.pk)
    assert provider.effects == [7, 8]
    assert sorted(provider.calls_by_key) == [
        given("orders.cancel_order.refund", "order:7"),
        given("orders.cancel_order.refund_shipping", "order:7"),
    ]
    assert (fresh(order).key, fresh(shipping).key) == ("order:7", "order:7")  # as recorded


def test_the_key_a_handler_is_given_stays_under_255_characters():
    """A provider's idempotency key has a limit (255 characters at the strictest we know). The recorded key
    is at most 128, so a name is at most 100: with the largest organisation id in front it still fits."""

    def refund(*, key: str, order_id: int) -> None: ...

    refund.__module__ = "modules.orders." + "f" * 86 + ".workflow"
    longest = f"orders.{'f' * 86}.refund"
    assert len(longest) == 100 and later(longest)(refund).name == longest
    row = LaterAction(name=longest, key="k" * 128)
    if ORGANISATIONS:
        row.organisation_id = 2**63 - 1
    assert len(core_later._given_key(row)) < 255
    refund.__module__ = "modules.orders." + "f" * 87 + ".workflow"
    with pytest.raises(ValueError, match="100 characters"):
        later(f"orders.{'f' * 87}.refund")(refund)


def test_a_handler_the_runner_cannot_call_is_refused_where_it_is_written():
    """The runner calls `handler(key=..., **payload)` and waits for nothing: an `async def` would be marked
    done without having run, and a handler that takes no `key` would fail every try, hours after the change."""

    async def refund(*, key: str, order_id: int) -> None: ...

    def put_back(*, order_id: int) -> None: ...

    for handler in (refund, put_back):
        handler.__module__ = "modules.orders.cancel_order.workflow"
        with pytest.raises(ValueError, match="Fix: def "):
            later(f"orders.cancel_order.{handler.__name__}")(handler)


def test_a_payload_the_handler_does_not_take_is_refused_at_record():
    """Inside the change's transaction, where its own test sees it: not in the worker, after the commit."""

    def refund(*, key: str, order_id: int, reason: str = "asked") -> None: ...

    refund.__module__ = "modules.orders.cancel_order.workflow"
    handler = later("orders.cancel_order.refund")(refund)
    for payload in ({"ordr_id": 1}, {}, {"order_id": 1, "customer_id": 2}):
        with pytest.raises(ValueError, match="Fix: ") as refused, transaction.atomic():
            handler.record(key="order:1", **payload)
        assert "order:1" not in str(refused.value)
    assert not LaterAction.objects.exists()
    assert record(handler, key="order:1", order_id=1).payload == {"order_id": 1}
    assert record(handler, key="order:2", order_id=1, reason="late").payload == {"order_id": 1, "reason": "late"}


@REAL
def test_the_worker_finds_a_handler_by_its_name(tmp_path, monkeypatch):
    """Procrastinate's worker imports each app's tasks.py and nothing else. So the runner imports the
    handler's workflow.py from the action's name: here in a real worker process, on the test database."""
    ping, worker = probe_flow(tmp_path, monkeypatch, "    assert number == 7\n")
    action = record(ping, key="ping:1", number=7)
    done = subprocess.run(
        [*worker, "--one-shot", "--name=probe"], cwd=BACKEND, capture_output=True, text=True, timeout=120, check=False
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    assert fresh(action).status == "done", done.stderr[-3000:]
    assert [status for status, _, _ in jobs(action)] == ["succeeded"]


def test_a_workflow_that_fails_to_import_leaves_the_action_waiting(tmp_path, monkeypatch, clock):
    """A workflow.py that is there and can't be imported (a library missing in this release, a mistake) is
    not "no handler": the job fails loudly, the action waits untried, and the sweep nudges it again."""
    ping, _ = probe_flow(tmp_path, monkeypatch, "    pass\n")
    action = record(ping, key="ping:1", number=7)
    forget_the_jobs(action)
    (tmp_path / "extra/probe_flow/workflow.py").write_text("import a_library_this_release_lacks\n")
    importlib.invalidate_caches()
    try:
        with core_later.isolated(), pytest.raises(ModuleNotFoundError, match="a_library_this_release_lacks"):
            core_later.run(action.pk)
    finally:
        forget_probe_flow()
    assert (fresh(action).status, action.tries, action.last_error) == ("waiting", 0, "")
    clock.shift(timedelta(minutes=11))
    assert core_later.sweep() == 1


@REAL
@pytest.mark.parametrize("outside", [False, True], ids=["local", "outside"])
def test_a_worker_process_killed_in_the_handler_is_picked_up_by_another(tmp_path, monkeypatch, outside):
    """The whole recovery, with real processes: a worker is killed (SIGKILL) while the handler runs, so nothing
    of its own tidies up. Its job stays `doing`; once its heartbeat is old, the stalled-job retry (run by a
    second worker, on Procrastinate's own connection) queues the job again, and that worker runs the action:
    a local one from the start (its try was rolled back with the transaction, and isn't counted), an outside
    one again with the same key once the claim has run out."""
    body = (
        "    with (HERE / 'calls').open('a') as calls:\n"
        "        calls.write(key + '\\n')\n"
        "    while not (HERE / 'go').exists():  # the first worker never gets past here\n"
        "        time.sleep(0.05)\n"
    )
    ping, worker = probe_flow(tmp_path, monkeypatch, body, ", outside=True" if outside else "")
    action = record(ping, key="ping:1", number=7)
    quiet = subprocess.DEVNULL
    first = subprocess.Popen([*worker, "--name=first"], cwd=BACKEND, stdout=quiet, stderr=quiet)
    try:
        deadline = time.monotonic() + 60
        while not (tmp_path / "calls").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert (tmp_path / "calls").exists(), "the first worker never reached the handler"
    finally:
        first.kill()
        first.wait(30)
    assert (fresh(action).status, action.tries, bool(action.claim)) == ("waiting", int(outside), outside)
    assert [status for status, _, _ in jobs(action)] == ["doing"]
    (tmp_path / "go").write_text("")
    deadline = time.monotonic() + 60
    while True:
        with connection.cursor() as cursor:  # time passes: the dead worker's heartbeat is old, its claim ran out
            cursor.execute("UPDATE procrastinate_workers SET last_heartbeat = NOW() - interval '1 hour'")
        LaterAction.objects.filter(pk=action.pk, claimed_until__isnull=False).update(claimed_until=now() - CLAIM_LEFT)
        core_jobs.defer_once(tasks.retry_stalled_jobs, lock="retry_stalled_jobs", timestamp=0)  # its 10 minutes are up
        second = subprocess.run(
            [*worker, "--one-shot", "--name=second"],
            cwd=BACKEND,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        assert second.returncode == 0, second.stdout[-3000:] + second.stderr[-3000:]
        # Once is enough, unless the database's clock is a moment behind this machine's: the job retried "now"
        # isn't due yet there, and a worker that stops when it finds no job has stopped.
        if fresh(action).status == "done" or time.monotonic() > deadline:
            break
        time.sleep(0.2)
    assert (fresh(action).status, action.tries, action.claim) == ("done", 1 + int(outside), ""), second.stderr[-3000:]
    assert (tmp_path / "calls").read_text().split() == [
        given("core.probe_flow.ping", "ping:1")
    ] * 2  # the same key both times
