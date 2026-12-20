"""`make later`: the later actions waiting for a person, and what a person does with one.

    make later                       list them, with how many actions are in each state
    make later RETRY=<id>            it waits again, and runs now
    make later RETRY=<id> CHECKED=1  the same, for one whose outcome was unknown: you checked, it didn't happen
    make later DONE=<id>             it happened (you checked the provider): mark it done

`later_actions --json` is the same list for `make health`: {"person": [{"id", "name", "key", "status", "last_error"}],
"waiting_over_a_day": <how many>}.
Written by Rekha.
"""

import json
from datetime import timedelta
from typing import Any

from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db.models import Count

from modules.core import later
from modules.core.clock import now
from modules.core.models import ORGANISATIONS, LaterAction


class Command(BaseCommand):
    help = "List the later actions waiting for a person; retry one, or mark it done."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--retry", type=int, metavar="ID", help="put the action back to waiting, and run it")
        parser.add_argument("--done", type=int, metavar="ID", help="mark the action done: it happened")
        parser.add_argument("--json", action="store_true", help="the list as JSON, for `make health`; changes nothing")
        parser.add_argument("--checked", action="store_true", help="with --retry: the provider was checked")

    def handle(self, *args: Any, **options: Any) -> None:
        retry, done, checked = options.get("retry"), options.get("done"), bool(options.get("checked"))
        if checked and retry is None:
            raise CommandError("CHECKED=1 goes with RETRY=<id>: make later RETRY=<id> CHECKED=1.")
        if retry is not None and done is not None:
            raise CommandError("RETRY and DONE are two answers: give one of them.")
        try:
            if retry is not None:
                later.retry_action(retry, checked=checked)
                self.stdout.write(f"Later action {retry} waits again; its job is queued.")
            elif done is not None:
                later.mark_done(done)
                self.stdout.write(f"Later action {done} is marked done.")
            elif options.get("json"):
                self.stdout.write(json.dumps(self.for_health()))
            else:
                self.show()
        except ValueError as error:
            raise CommandError(str(error)) from error

    def for_health(self) -> dict[str, Any]:
        fields = ("id", "name", "key", "status", "last_error")
        late = LaterAction.objects.filter(status=later.WAITING, created_at__lt=now() - timedelta(days=1))
        person = [{f: getattr(row, f) for f in fields} for row in later.waiting_on_a_person()]
        return {"person": person, "waiting_over_a_day": late.count()}

    def show(self) -> None:
        counts = {r["status"]: r["n"] for r in LaterAction.objects.values("status").annotate(n=Count("pk")).order_by()}
        self.stdout.write(
            "Later actions: "
            + ", ".join(f"{counts.get(s, 0)} {s}" for s in ("waiting", "done", "failed", "needs_person"))
        )
        waiting = later.waiting_on_a_person()
        if not waiting:
            self.stdout.write("No later action is waiting for a person.")
            return
        self.stdout.write("Waiting for a person (id, name, key, tries, last error, since):")
        for row in waiting:
            where = f" organisation {row.organisation_id}" if ORGANISATIONS else ""
            self.stdout.write(
                f"{row.pk} {row.name} {row.key}{where} tries {row.tries} {row.last_error} "
                f"since {row.updated_at:%Y-%m-%d %H:%M} UTC"
            )
        self.stdout.write("Check each one, then: make later RETRY=<id> (CHECKED=1 for outcome_unknown) or DONE=<id>.")
