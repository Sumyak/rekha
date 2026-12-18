"""Refund order: the flow's tests, filled in."""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
import time_machine
from django.db import transaction

from modules.accounts.api import Organisation
from modules.billing import api as billing
from modules.core.api import Permanent, now, scoped
from modules.orders.refund_order import workflow

pytestmark = pytest.mark.django_db

# Each later action the flow records, and the step its handler calls: the module's api and the function's name.
ACTIONS = [(workflow.refund, billing, "refund"), (workflow.fee, billing, "fee")]
NAMES = [handler.name for handler, _, _ in ACTIONS]
OUTSIDE = [(workflow.refund, billing, "refund")]
LOCAL = [(workflow.fee, billing, "fee")]
KEY = "test:1"  # the key the change records them under, like f"order:{order.id}"


@pytest.fixture(autouse=True)
def organisation() -> Iterator[Organisation]:
    """Where organisations share the app, rows and later actions belong to one: each test runs inside its scope."""
    shop = Organisation.objects.create(name="Test organisation")
    with scoped(shop):
        yield shop


class Rollback(Exception):
    """Ends the change's transaction without a commit."""


class Interrupted(Exception):
    """A handler stopped part-way."""


def arguments() -> dict[str, Any]:
    return {"order_id": 7}


def effects() -> Any:
    return billing.charges()


def fake(monkeypatch: pytest.MonkeyPatch) -> Any:
    one = billing.CardGatewayAdapter.fake()
    monkeypatch.setattr(billing.CardGatewayAdapter, "build", classmethod(lambda cls: one))
    return one


def start(given: dict[str, Any]) -> None:
    """The change, with the flow's actions recorded in its transaction."""
    with transaction.atomic():
        workflow.refund_order(key=KEY, **given)


def statuses(later_actions: Any) -> list[str]:
    return [action["status"] for name in NAMES for action in later_actions(name)]


def test_a_rollback_leaves_no_action(later_actions):
    given = arguments()
    with pytest.raises(Rollback), transaction.atomic():
        workflow.refund_order(key=KEY, **given)
        raise Rollback
    assert statuses(later_actions) == []


def test_the_same_key_twice_is_one_action(later_actions):
    given = arguments()
    start(given)
    start(given)
    assert statuses(later_actions) == ["waiting"] * len(NAMES)


def test_the_job_run_twice_does_the_work_once(run_job, later_actions):
    given = arguments()
    before = effects()
    start(given)
    for name in NAMES:
        run_job(f"later:{name}")
    once = effects()
    for name in NAMES:
        run_job(f"later:{name}")
    assert statuses(later_actions) == ["done"] * len(NAMES)
    assert once != before and effects() == once


@pytest.mark.parametrize(("handler", "api", "function"), LOCAL, ids=[handler.name for handler, _, _ in LOCAL])
def test_an_interrupted_handler_run_again_ends_done_with_its_effect_once(
    handler, api, function, run_job, later_actions, monkeypatch
):
    given = arguments()
    start(given)
    before = effects()
    step = getattr(api, function)

    def interrupted(*args: Any, **kwargs: Any) -> None:
        step(*args, **kwargs)
        raise Interrupted

    monkeypatch.setattr(api, function, interrupted)
    run_job(f"later:{handler.name}")
    [action] = later_actions(handler.name)
    assert (action["status"], action["tries"], action["last_error"]) == ("waiting", 1, "Interrupted")
    assert effects() == before  # its writes were rolled back with it
    monkeypatch.setattr(api, function, step)
    with time_machine.travel(now() + timedelta(minutes=2), tick=False):
        run_job(f"later:{handler.name}")
        once = effects()
        run_job(f"later:{handler.name}")  # a job that comes again finds it done
    [action] = later_actions(handler.name)
    assert action["status"] == "done"
    assert once != before and effects() == once


@pytest.mark.parametrize(("handler", "api", "function"), OUTSIDE, ids=[handler.name for handler, _, _ in OUTSIDE])
def test_an_outside_call_made_again_after_a_crash_passes_the_same_key_and_acts_once(
    handler, api, function, run_job, later_actions, monkeypatch, organisation
):
    provider = fake(monkeypatch)
    given = arguments()
    start(given)
    step = getattr(api, function)

    def crashed(*args: Any, **kwargs: Any) -> None:
        step(*args, **kwargs)  # the provider acted
        raise Interrupted  # and the worker never heard back

    monkeypatch.setattr(api, function, crashed)
    run_job(f"later:{handler.name}")
    [action] = later_actions(handler.name)
    assert (action["status"], action["tries"]) == ("waiting", 1)
    monkeypatch.setattr(api, function, step)
    with time_machine.travel(now() + timedelta(minutes=2), tick=False):
        run_job(f"later:{handler.name}")
    [action] = later_actions(handler.name)
    assert action["status"] == "done"
    [(sent, calls)] = provider.calls_by_key.items()
    assert sent == f"org{organisation.pk}:{handler.name}:{KEY}" and calls == 2  # the whole address, both times
    assert list(provider.done) == [sent]  # and it acted once


@pytest.mark.parametrize(("handler", "api", "function"), ACTIONS, ids=NAMES)
def test_permanent_ends_failed_and_is_never_tried_again(handler, api, function, run_job, later_actions, monkeypatch):
    def declined(*args: Any, **kwargs: Any) -> None:
        raise Permanent("declined")

    given = arguments()
    start(given)
    monkeypatch.setattr(api, function, declined)
    run_job(f"later:{handler.name}")
    with time_machine.travel(now() + timedelta(hours=3), tick=False):
        run_job(f"later:{handler.name}")
    [action] = later_actions(handler.name)
    assert (action["status"], action["tries"], action["last_error"]) == ("failed", 1, "declined")


@pytest.mark.parametrize(("handler", "api", "function"), ACTIONS, ids=NAMES)
def test_the_last_try_ends_waiting_for_a_person(handler, api, function, run_job, later_actions, monkeypatch):
    def broken(*args: Any, **kwargs: Any) -> None:
        raise Interrupted

    given = arguments()
    start(given)
    monkeypatch.setattr(api, function, broken)
    moment = now()
    for attempt in range(handler.tries):
        with time_machine.travel(moment + timedelta(hours=3 * attempt), tick=False):
            run_job(f"later:{handler.name}")
    [action] = later_actions(handler.name)
    assert (action["status"], action["tries"]) == ("needs_person", handler.tries)
