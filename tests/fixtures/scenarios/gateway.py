"""Run by `uv run python` inside a rendered repo (never imported by a test): the repo's real worker, with a card
gateway that outlives it, as a real one does.

    start FEATURE ORDER        the change that records the flow's later actions, committed; prints their ids by step
    worker NAME [--do WHAT]    a real one-shot worker: it runs every job that is due, then stops. WHAT, at its first
                               call to the gateway: `die-before` or `die-after` the gateway acted (SIGKILL: nothing
                               runs after it), or `hang-after`: it hears nothing until NAME.go is there, then the call
                               times out
    later MINUTES [--dead]     that much time passes for every action and job in the database (--dead: for the workers'
                               heartbeats too: none of them runs any more)
    sweep                      the two recovery jobs of core/tasks.py, queued as their cron does every 10 minutes
    look                       the actions, the calls the gateway got, and what it did, as JSON

The gateway is the fake the adapter scaffold wrote; only its memory (`calls_by_key`, `done`) is kept in a file, so a
killed worker doesn't take it along. A feature named in KEYLESS talks to a gateway that takes no idempotency key: every
call there acts."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path.cwd() / "backend"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.local")
STATE = Path(os.environ["GATEWAY_STATE"])
KEYLESS = "send_voucher"
HANG_S = 600


def remembered() -> dict[str, Any]:
    path = STATE / "gateway.json"
    return json.loads(path.read_text()) if path.exists() else {"calls": [], "calls_by_key": {}, "done": {}}


def connect(worker: str, what: str | None) -> None:
    """Every `build()` in this process answers with the gateway above."""
    from modules.billing.adapters import CardGatewayAdapter, FakeCardGatewayAdapter

    class Gateway(FakeCardGatewayAdapter):
        def send(self, item_id: int, *, idempotency_key: str) -> str:
            nonlocal what
            now, what = what, None
            if now == "die-before":
                os.kill(os.getpid(), signal.SIGKILL)
            memory = remembered()
            self.calls_by_key, self.done = memory["calls_by_key"], memory["done"]
            taken = idempotency_key
            if f".{KEYLESS}." in idempotency_key:  # it takes no key, so to it every call is a new one
                taken = f"{idempotency_key}#{len(memory['calls'])}"
            result = super().send(item_id, idempotency_key=taken)
            memory["calls"].append([worker, idempotency_key])
            draft = STATE / f"{worker}.json"
            draft.write_text(json.dumps(memory))
            draft.replace(STATE / "gateway.json")
            if now == "die-after":
                os.kill(os.getpid(), signal.SIGKILL)
            if now == "hang-after":
                (STATE / f"{worker}.acted").touch()
                until = time.monotonic() + HANG_S
                while not (STATE / f"{worker}.go").exists() and time.monotonic() < until:
                    time.sleep(0.1)
                raise TimeoutError("the card gateway never answered")
            return result

    CardGatewayAdapter.build = classmethod(lambda cls: Gateway())  # type: ignore[assignment,method-assign]


def start(feature: str, order: int) -> None:
    import importlib

    from django.db import transaction
    from modules.accounts.api import Organisation
    from modules.core.api import scoped
    from modules.core.models import LaterAction

    workflow = importlib.import_module(f"modules.orders.{feature}.workflow")
    shop, _ = Organisation.objects.get_or_create(name="Corner shop")
    with scoped(shop), transaction.atomic():
        getattr(workflow, feature)(key=f"order:{order}", order_id=order)
    rows = LaterAction.objects.filter(key=f"order:{order}", name__startswith=f"orders.{feature}.")
    print(json.dumps({row.name.rsplit(".", 1)[1]: row.pk for row in rows}))


def time_passes(minutes: int, *, dead: bool) -> None:
    from django.db import connection

    moved = {"core_later_action": ["next_try_at", "claimed_until", "created_at", "updated_at"]}
    moved["procrastinate_jobs"] = ["scheduled_at"]
    if dead:
        moved["procrastinate_workers"] = ["last_heartbeat"]
    with connection.cursor() as cursor:
        for table, columns in moved.items():
            back = ", ".join(f"{column} = {column} - make_interval(mins => {minutes})" for column in columns)
            cursor.execute(f"UPDATE {table} SET {back}")


def sweep() -> None:
    from modules.core import tasks
    from procrastinate.exceptions import AlreadyEnqueued

    for task in (tasks.retry_stalled_jobs, tasks.sweep_later_actions):
        try:
            task.defer(timestamp=int(time.time()))
        except AlreadyEnqueued:
            pass  # the cron queued it a moment ago


def look() -> None:
    from modules.accounts.api import Organisation
    from modules.billing import api as billing
    from modules.core.api import scoped
    from modules.core.models import LaterAction

    fields = ("status", "tries", "last_error", "claim")
    actions = {row.pk: {field: getattr(row, field) for field in fields} for row in LaterAction.objects.all()}
    with scoped(Organisation.objects.get(name="Corner shop")):
        charges = billing.charges()
    print(json.dumps({"actions": actions, "charges": charges, **remembered()}))


def main() -> None:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    starting = commands.add_parser("start")
    starting.add_argument("feature")
    starting.add_argument("order", type=int)
    working = commands.add_parser("worker")
    working.add_argument("name")
    working.add_argument("--do", choices=("die-before", "die-after", "hang-after"))
    passing = commands.add_parser("later")
    passing.add_argument("minutes", type=int)
    passing.add_argument("--dead", action="store_true")
    commands.add_parser("sweep")
    commands.add_parser("look")
    given = parser.parse_args()

    import django

    django.setup()
    if given.command == "start":
        start(given.feature, given.order)
    elif given.command == "worker":
        from django.core.management import call_command

        connect(given.name, given.do)
        call_command("procrastinate", "worker", "--one-shot")
    elif given.command == "later":
        time_passes(given.minutes, dead=given.dead)
    elif given.command == "sweep":
        sweep()
    else:
        look()


if __name__ == "__main__":
    main()
