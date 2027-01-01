"""Later actions (R044): something that must happen after a change commits, reliably, and once.

    from modules.core.api import Permanent, later

    @later("orders.cancel_order.refund", tries=5, outside=True)   # in modules/orders/cancel_order/workflow.py
    def refund(*, key: str, order_id: int) -> None:
        payments.refund(order_id, idempotency_key=key)

    refund.record(key=f"order:{order.id}", order_id=order.id)     # inside the change's transaction.atomic()

The record (a `core_later_action` row, models.py) is written in the caller's transaction, with its job, so
both commit with the change or neither does. The row is the truth and the job only the nudge: the runner
(`run`, the job `core.tasks.run_later_action`) reads the row, and a sweep every 10 minutes queues a job
again for a waiting action that has none.

- A local handler (kind 2) runs under the row's lock, in one transaction with its result: its writes and
  the `done` mark commit together, and a failure is written before the lock is let go.
- An outside handler (`outside=True`, kind 3) holds no lock while the provider works: the runner claims
  the row for 2 minutes, calls, then settles only if the claim is still its own. After a crash the call is
  made again with the same `key`, which the adapter passes as the provider's idempotency key.
- A provider that takes no key (`idempotent=False`): any result but "returned", `Permanent` or `NotSent`
  may have gone through, so the action waits for a person (`outcome_unknown`) and nothing calls again.
- A failure waits 1, 5, 25, then 120 minutes before the next try; after the last one a person decides
  (`make later`). `raise Permanent("code")` fails it at once.
- `@later(..., gave_up=refund_stuck)` tells the feature when no more tries come by themselves: the last one
  failed, `Permanent`, an unclear outcome, or a claim that ran out with no tries left. It is called once each
  time that happens, as `refund_stuck(key=..., error=<last_error>, **payload)`, for local writes only (what a
  customer or staff see then). Its writes commit together with the action's mark; if it fails, they are
  rolled back, the mark stays and the error is logged. A person may still retry the action (not after
  `Permanent`), so its handler must be able to finish what `gave_up` marked. Not called by a worker that
  has no handler for the action (it has no `gave_up` either), nor by `make later DONE=<id>`.
- The `key` a handler is given is the action's whole address, `<name>:<key>`
  (`orders.cancel_order.refund:order:12`), so two actions never reach a provider under one idempotency
  key. With organisations (E3) the organisation it was recorded in goes in front: `org7:<name>:<key>`, or
  `all:<name>:<key>` for one recorded inside `unscoped()`. It is at most 252 characters.
- A worker that has no handler for an action (an older release, while a new one goes out) leaves it to a
  person (`no_handler`): `make later` lists it, and `make later RETRY=<id>` runs it.
Written by Rekha.
"""

import hashlib
import importlib
import inspect
import json
import logging
import math
import re
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from django.apps import apps
from django.db import IntegrityError, connection, transaction
from django.db.models import Q

from modules.core import jobs
from modules.core.clock import now
from modules.core.models import ORGANISATIONS, LaterAction

# The organisation scope, in a repo with organisations (E3).
scoping: Any = importlib.import_module("modules.core.scoping") if ORGANISATIONS else None
logger = logging.getLogger(__name__)

WAITING, DONE, FAILED, NEEDS_PERSON = "waiting", "done", "failed", "needs_person"
OUTCOME_UNKNOWN = "outcome_unknown"
WAITS = [timedelta(minutes=minutes) for minutes in (1, 5, 25, 120)]  # a longer `tries` repeats the last
CLAIM = timedelta(minutes=2)
QUIET = timedelta(minutes=10)  # the sweep leaves an action alone this long after it was touched
NAME = re.compile(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z_][a-z0-9_]*")
WORKFLOW = re.compile(r"modules\.([a-z][a-z0-9_]*)\.([a-z][a-z0-9_]*)\.workflow")
NAME_LENGTH = 100  # with a key of 128 and the organisation in front, a handler's key stays under 255
KEY = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
CODE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
ARGUMENT = re.compile(r"[a-z_][a-z0-9_]*")


class OutsideTransaction(Exception):
    """`record()` was called outside a transaction, so the action could outlive a change that rolled back."""


class KeyConflict(Exception):
    """The same name and key were recorded before with another payload."""


class Permanent(Exception):
    """Trying again can't help (a card declined, an order gone): the action is failed at once. The code is
    kept as the action's last error, so it is a short code, never a sentence."""

    def __init__(self, code: str) -> None:
        if not isinstance(code, str) or not CODE.fullmatch(code):
            raise ValueError(
                "Permanent() takes a short code ([A-Za-z0-9_.:-], up to 64 characters), never a message. "
                'Fix: raise Permanent("card_declined"), and log the details by id.'
            )
        super().__init__(code)
        self.code = code


class NotSent(Exception):
    """Raised by an adapter that knows its request never left (no connection was made): trying again is
    safe, even with a provider that takes no idempotency key."""


@dataclass(frozen=True)
class Later:
    name: str
    fn: Callable[..., None]
    tries: int
    outside: bool
    idempotent: bool
    gave_up: Callable[..., None] | None = None

    def __call__(self, **arguments: Any) -> None:
        self.fn(**arguments)

    def record(self, *, key: str, **payload: Any) -> LaterAction:
        """Record the action in the caller's transaction, with its job. The same key and payload again
        return the first record; the same key with another payload raises KeyConflict."""
        if not connection.in_atomic_block:
            raise OutsideTransaction(
                f"{self.name}.record() was called outside a transaction. Fix: call it inside the "
                "`transaction.atomic()` block of the change it follows, so both commit or neither does."
            )
        if not isinstance(key, str) or not KEY.fullmatch(key):
            raise ValueError(
                f"The key of {self.name} must be ids and short codes ([A-Za-z0-9_.:-], up to 128 characters). "
                'Fix: build it from the row\'s id, like key=f"order:{order.id}".'
            )
        for argument, value in payload.items():
            if not ARGUMENT.fullmatch(argument) or not _plain(value):
                raise ValueError(
                    f"`{argument}` can't be kept by {self.name}: a later action keeps ids, numbers, booleans "
                    "and short codes ([A-Za-z0-9_.:-], up to 64 characters), never a person's details or "
                    "free text. Fix: pass the id of the row that holds it, and read the row in the handler."
                )
        try:
            inspect.signature(self.fn).bind(key=key, **payload)
        except TypeError as error:  # the message names arguments, never their values
            raise ValueError(
                f"{self.name}.record() doesn't fit its handler: {error}. The worker would fail every try, "
                "after the change has committed. Fix: record exactly the arguments the handler takes after `key`."
            ) from None
        if self.gave_up is not None and "error" in payload:
            raise ValueError(
                f"{self.name} has an argument called `error`, and its gave_up is given the action's last error under "
                "that name. Fix: give the handler's argument another name."
            )
        try:
            if self.gave_up is not None:
                inspect.signature(self.gave_up).bind(key=key, error="", **payload)
        except TypeError as error:
            raise ValueError(
                f"{self.name}.record() doesn't fit its gave_up: {error}. Nobody would be told when the action "
                "gives up. Fix: let it take `key`, `error`, and every argument the handler takes after `key`."
            ) from None
        identity: dict[str, Any] = {"name": self.name, "key": key}
        if ORGANISATIONS:
            organisation = scoping._in_scope("core.LaterAction")
            identity["organisation_id"] = None if organisation is scoping._ALL else organisation
        sha = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        found = LaterAction.objects.filter(**identity).first()
        if found is None:
            moment = now()
            try:
                with transaction.atomic():
                    found = LaterAction.objects.create(
                        **identity,
                        payload=payload,
                        payload_sha=sha,
                        next_try_at=moment,
                        created_at=moment,
                        updated_at=moment,
                    )
            except IntegrityError:  # recorded at the same moment by another transaction, which has committed
                found = LaterAction.objects.get(**identity)
            else:
                _queue(found.pk)
                return found
        if found.payload_sha != sha:
            raise KeyConflict(
                f"{self.name} was recorded with the key {key!r} and another payload. Fix: a key names one "
                "action: record the same payload again, or give a different action a different key."
            )
        return found


_registry: dict[str, Later] = {}


def later(
    name: str,
    *,
    tries: int = 5,
    outside: bool = False,
    idempotent: bool = True,
    gave_up: Callable[..., None] | None = None,
) -> Callable[..., Later]:
    """Declare a later action named `<module>.<feature>.<handler>`, in that feature's workflow.py. `gave_up`,
    a function above it in that file, is told when core stops trying (this file's top says how)."""
    if not isinstance(tries, int) or tries < 1:
        raise ValueError(f"@later({name!r}) needs tries of 1 or more. Fix: leave it out for the default 5.")
    if not idempotent and not outside:
        raise ValueError(
            f"@later({name!r}, idempotent=False) is for a provider that takes no idempotency key. "
            "Fix: add outside=True if the handler calls an outside service; a local handler leaves it out."
        )
    if gave_up is not None and (_does_nothing(gave_up) or not _takes(gave_up, "key", "error")):
        called = getattr(gave_up, "__name__", "gave_up")
        raise ValueError(
            f"@later({name!r}) needs a plain `gave_up` function that takes `key` and `error`. "
            f"Fix: def {called}(*, key: str, error: str, ...) -> None, with the handler's other arguments."
        )

    def declare(fn: Callable[..., None]) -> Later:
        place = WORKFLOW.fullmatch(getattr(fn, "__module__", "") or "")
        expected = f"{place.group(1)}.{place.group(2)}.{fn.__name__}" if place else None
        if len(name) > NAME_LENGTH:
            raise ValueError(
                f"@later({name!r}) is {len(name)} characters long, and a name is at most {NAME_LENGTH} characters: "
                "it is part of the key a handler passes to its provider, which has a limit of its own. "
                "Fix: a shorter feature or handler name."
            )
        if not NAME.fullmatch(name) or name != expected:
            fix = f"name it {expected!r}" if expected else "declare it in that file"
            raise ValueError(
                f"@later({name!r}) is on {fn.__module__}.{fn.__name__}. A later action's name is its address: "
                f"<module>.<feature>.<handler>, declared as `<handler>` in "
                f"backend/modules/<module>/<feature>/workflow.py, where the worker finds it. Fix: {fix}."
            )
        if inspect.iscoroutinefunction(fn) or not _takes(fn, "key"):
            raise ValueError(
                f"@later({name!r}) needs a plain function that takes `key`: the runner calls "
                f"{fn.__name__}(key=..., **payload) and waits for nothing, so an `async def` would be marked done "
                f"without having run. Fix: def {fn.__name__}(*, key: str, ...) -> None."
            )
        action = Later(name=name, fn=fn, tries=tries, outside=outside, idempotent=idempotent, gave_up=gave_up)
        _registry[name] = action
        return action

    return declare


def _does_nothing(fn: Any) -> bool:
    """Whether calling it, and not waiting, does nothing: an `async def`, a generator, another later action (which
    would be called, not recorded), or no function at all."""
    body = fn if inspect.isroutine(fn) else vars(type(fn)).get("__call__")
    waits = (inspect.iscoroutinefunction, inspect.isgeneratorfunction, inspect.isasyncgenfunction)
    return not callable(fn) or isinstance(fn, Later) or any(test(body) for test in waits)


def _takes(fn: Callable[..., None], *names: str) -> bool:
    try:
        inspect.signature(fn).bind_partial(**dict.fromkeys(names, ""))
    except TypeError:
        return False
    return True


@contextmanager
def isolated() -> Iterator[None]:
    """No declared actions inside the block; the ones declared before it come back after it (for tests)."""
    saved = dict(_registry)
    _registry.clear()
    try:
        yield
    finally:
        _registry.clear()
        _registry.update(saved)


def run(action_id: int) -> None:
    """Run one action if it is waiting and due (the job `core.tasks.run_later_action`)."""
    name = LaterAction.objects.filter(pk=action_id).values_list("name", flat=True).first()
    if name is None:
        return
    action = _find(name)
    if action is None:
        _no_handler(action_id, name)
    elif action.outside:
        _run_outside(action_id, action)
    else:
        _run_local(action_id, action)


def _find(name: str) -> Later | None:
    """The declared action, importing its workflow.py first: the worker imports only tasks.py files. A
    workflow.py that is missing means no handler (a person's turn); one that fails to import raises, so the
    action waits."""
    if name not in _registry and NAME.fullmatch(name):
        module, feature, _ = name.split(".")
        path = f"modules.{module}.{feature}.workflow"
        try:
            importlib.import_module(path)
        except ModuleNotFoundError as error:
            if not error.name or not f"{path}.".startswith(f"{error.name}."):
                raise
    return _registry.get(name)


def _no_handler(action_id: int, name: str) -> None:
    """This worker has no handler for the action (an older release while a new one goes out, or the handler
    is gone). The action is never failed for good: it waits for a person, who retries it once a worker has
    the handler. One another worker is running now (its row locked, or claimed) is that worker's to settle.
    One whose claim ran out was called for and never settled, and without the handler nobody here knows
    whether calling again is safe: its outcome is unknown, so the person checks the provider first."""
    with transaction.atomic():
        row = LaterAction.objects.select_for_update(skip_locked=True).filter(pk=action_id).first()
        moment = now()
        if row is None or row.status != WAITING or (row.claimed_until and row.claimed_until > moment):
            return
        reason = OUTCOME_UNKNOWN if row.claim else "no_handler"
        LaterAction.objects.filter(pk=row.pk).update(
            status=NEEDS_PERSON, last_error=reason, claim="", claimed_until=None, updated_at=moment
        )
    logger.error("Later action %s needs a person (%s): no handler is declared for %s", action_id, reason, name)


def _run_local(action_id: int, action: Later) -> None:
    with transaction.atomic():
        row = LaterAction.objects.select_for_update(skip_locked=True).filter(pk=action_id).first()
        if row is None or row.status != WAITING:
            return  # another worker holds it, or it is settled
        if row.next_try_at > now():
            _queue(row.pk, at=row.next_try_at)  # early: the job for when it is due
            return
        row.tries += 1
        try:
            with transaction.atomic(), _scope(row):
                action.fn(key=_given_key(row), **row.payload)
        except Exception as error:  # the savepoint is rolled back; the failure is written under the same lock
            _attempt_failed(row, action, error)
        else:
            _settle(row, action, status=DONE, done_at=now())


def _run_outside(action_id: int, action: Later) -> None:
    row = _claim(action_id, action)
    if row is None:
        return
    try:
        with _scope(row):
            action.fn(key=_given_key(row), **row.payload)
    except Exception as error:
        _attempt_failed(row, action, error)
    else:
        _settle(row, action, status=DONE, done_at=now())


def _claim(action_id: int, action: Later) -> LaterAction | None:
    """Claim the action for 2 minutes (a short transaction), or None if it isn't this worker's to call."""
    with transaction.atomic():
        row = LaterAction.objects.select_for_update(skip_locked=True).filter(pk=action_id).first()
        moment = now()
        if row is None or row.status != WAITING or (row.claimed_until and row.claimed_until > moment):
            return None
        if row.claim:  # a claim that ran out with no result: its worker died, or the provider never answered
            unsettled = OUTCOME_UNKNOWN if not action.idempotent else "claim_expired"
            if not action.idempotent or row.tries >= action.tries:
                logger.error("Later action %s (%s) needs a person: %s", row.pk, action.name, unsettled)
                _settle(row, action, status=NEEDS_PERSON, last_error=unsettled)
                return None
        if row.next_try_at > moment:
            _queue(row.pk, at=row.next_try_at)
            return None
        row.claim, row.claimed_until, row.updated_at = uuid.uuid4().hex, moment + CLAIM, moment
        row.tries += 1
        row.save(update_fields=["claim", "claimed_until", "tries", "updated_at"])
        return row


def _attempt_failed(row: LaterAction, action: Later, error: Exception) -> None:
    """Write what a failed try leaves: the next try, failed, or a person's turn. `row.tries` counts it."""
    if isinstance(error, Permanent):
        status, last_error = FAILED, error.code
    elif action.outside and not action.idempotent and not isinstance(error, NotSent):
        status, last_error = NEEDS_PERSON, OUTCOME_UNKNOWN  # it may have gone through: nothing calls again
    else:
        status, last_error = (NEEDS_PERSON if row.tries >= action.tries else WAITING), type(error).__name__[:100]
    level = logging.WARNING if status == WAITING else logging.ERROR
    logger.log(level, "Later action %s (%s) try %s: %s", row.pk, action.name, row.tries, status, exc_info=error)
    changes: dict[str, Any] = {"status": status, "last_error": last_error}
    if status == WAITING:
        changes["next_try_at"] = now() + WAITS[min(row.tries, len(WAITS)) - 1]
    _settle(row, action, **changes)


def _settle(row: LaterAction, action: Later, **changes: Any) -> None:
    """Write the try's result; for an outside action only while the claim is still this worker's."""
    changes["updated_at"] = now()
    with transaction.atomic():
        if action.outside:
            found = LaterAction.objects.filter(pk=row.pk, claim=row.claim, status=WAITING)
            if not found.update(claim="", claimed_until=None, **changes):
                return  # its claim ran out and another worker took the action: that one settles it
        else:
            LaterAction.objects.filter(pk=row.pk).update(tries=row.tries, **changes)
        if changes["status"] == WAITING:
            _queue(row.pk, at=changes["next_try_at"])
        elif changes["status"] != DONE and action.gave_up is not None:
            _tell(row, action.gave_up, changes["last_error"])


def _tell(row: LaterAction, gave_up: Callable[..., None], error: str) -> None:
    """Tell the feature that core stops trying, in the transaction of the action's mark: a worker that dies here
    leaves neither, and the action is picked up again. A `gave_up` that fails takes only its own writes back."""
    try:
        with transaction.atomic(), _scope(row):
            gave_up(key=_given_key(row), error=error, **row.payload)
            connection.check_constraints()  # now: a link to nothing, found at the commit, would undo the mark too
    except Exception as failure:
        logger.error("Later action %s (%s): its gave_up failed too", row.pk, row.name, exc_info=failure)


def _given_key(row: LaterAction) -> str:
    """The `key` the handler is given, which it passes on as the provider's idempotency key: the action's
    whole address. The recorded key is unique only under its name (and, with organisations, inside its
    organisation), so both go in front: a provider must never answer one action's call with another's
    result. A name has no `:`, so no two actions share a key."""
    address = f"{row.name}:{row.key}"
    if not ORGANISATIONS:
        return address
    return f"all:{address}" if row.organisation_id is None else f"org{row.organisation_id}:{address}"


@contextmanager
def _scope(row: LaterAction) -> Iterator[None]:
    """With organisations, the handler runs in the organisation the action was recorded in."""
    if scoping is None:
        yield
    elif row.organisation_id is None:
        with scoping.unscoped(f"later action {row.name} was recorded across organisations"):
            yield
    else:
        with scoping.scoped(apps.get_model(scoping.ORGANISATION_MODEL).objects.get(pk=row.organisation_id)):
            yield


def _queue(action_id: int, at: datetime | None = None) -> bool:
    """Queue the runner for the action, unless one of its jobs is already waiting (queueing lock)."""
    from modules.core import tasks  # tasks.py imports this file

    return jobs.defer_once(tasks.run_later_action, lock=f"later:{action_id}", at=at, action_id=action_id)


def _plain(value: Any) -> bool:
    if isinstance(value, bool | int):
        return True
    if isinstance(value, float):
        return math.isfinite(value)
    return isinstance(value, str) and CODE.fullmatch(value) is not None


def sweep() -> int:
    """Queue a job again for each waiting action untouched for 10 minutes whose claim, if any, has run out.
    Returns how many were queued (an action whose job is still waiting isn't)."""
    moment = now()
    quiet = LaterAction.objects.filter(status=WAITING, updated_at__lte=moment - QUIET).filter(
        Q(claimed_until__isnull=True) | Q(claimed_until__lt=moment)
    )
    return sum(_queue(pk, at=max(moment, due)) for pk, due in quiet.values_list("pk", "next_try_at"))


def waiting_on_a_person() -> list[LaterAction]:
    return list(LaterAction.objects.filter(status=NEEDS_PERSON).order_by("updated_at", "pk"))


def retry_action(action_id: int, *, checked: bool = False) -> None:
    """A person's retry (`make later RETRY=<id>`): the action waits again and its job is queued now. One
    whose outcome is unknown needs `checked`: a person has looked at the provider and it didn't happen."""
    with transaction.atomic():
        row = LaterAction.objects.select_for_update().filter(pk=action_id).first()
        if row is None or row.status != NEEDS_PERSON:
            raise ValueError(f"Later action {action_id} isn't waiting for a person. Fix: see the list, `make later`.")
        if row.last_error == OUTCOME_UNKNOWN and not checked:
            raise ValueError(
                f"Later action {action_id} may have reached the provider already ({OUTCOME_UNKNOWN}). Fix: check "
                f"the provider first; then `make later DONE={action_id}` if it happened, or "
                f"`make later RETRY={action_id} CHECKED=1` if it didn't."
            )
        moment = now()
        LaterAction.objects.filter(pk=row.pk).update(
            status=WAITING, next_try_at=moment, claim="", claimed_until=None, last_error="", updated_at=moment
        )
        _queue(row.pk)


def mark_done(action_id: int) -> None:
    """A person settled it by hand (`make later DONE=<id>`)."""
    moment = now()
    settled = LaterAction.objects.filter(pk=action_id, status=NEEDS_PERSON).update(
        status=DONE, done_at=moment, claim="", claimed_until=None, updated_at=moment
    )
    if not settled:
        raise ValueError(f"Later action {action_id} isn't waiting for a person. Fix: see the list, `make later`.")
