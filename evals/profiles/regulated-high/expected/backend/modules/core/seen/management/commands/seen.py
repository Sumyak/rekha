"""`make seen`: who looked at which sensitive record (modules/core/seen/sensitive.py).

    make seen RECORD=patients.Patient:12     everyone who was shown this record
    make seen USER_ID=5                         everything this user was shown
    make seen USER_ID=5 DAYS=90                 further back than the usual 30 days

It prints ids and never a person's details. Written by Rekha.
"""

from datetime import timedelta
from typing import Any

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError, CommandParser

from modules.core.clock import now
from modules.core.seen import sensitive
from modules.core.seen.models import Seen


class Command(BaseCommand):
    help = "Who looked at which sensitive record, newest first."

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("--record", metavar="MODULE.MODEL:ID", help="who was shown this record")
        parser.add_argument("--user", metavar="ID", help="what this user was shown")
        parser.add_argument("--days", type=int, default=30, help="how far back (30)")

    def handle(self, *args: Any, **options: Any) -> None:
        record, user, days = options.get("record"), options.get("user"), options["days"]
        if not record and not user:
            raise CommandError("Whose? Fix: make seen RECORD=patients.Patient:12, or make seen USER_ID=5.")
        rows = Seen.objects.filter(at__gte=now() - timedelta(days=days)).order_by("-at", "-pk")
        if user:
            known = user.isdigit() and get_user_model().objects.filter(pk=user).exists()
            if not known and not rows.filter(user=user).exists():
                raise CommandError(f"There is no user {user!r}. Fix: give the user's id, a number.")
            rows = rows.filter(user=user)
        if record:
            table, _, key = record.partition(":")
            if not key:
                raise CommandError(f"{record!r} names no record. Fix: write it as patients.Patient:12.")
            if table.lower() not in {t.label.lower() for t in sensitive._tables().values()}:
                raise CommandError(f"{table!r} isn't a SensitiveModel. Fix: write module.Model, like patients.Patient.")
            # A read that named no record may have held this one.
            rows = rows.filter(table__iexact=table, record__in=[key, ""])
        count = 0
        for row in rows.iterator():
            what = f"{row.table}:{row.record}" if row.record else f"{row.table}, no record named: {row.why}"
            refused = "" if row.status < 400 else f"  (answered {row.status})"
            self.stdout.write(f"{row.at:%Y-%m-%d %H:%M} UTC  user {row.user or 'nobody'}  {what}  {row.route}{refused}")
            count += 1
        self.stdout.write(f"{count} in the last {days} days.")
