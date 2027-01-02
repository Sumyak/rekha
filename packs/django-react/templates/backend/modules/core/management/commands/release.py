"""`manage.py release`: make the database ready for the version that is about to start. The host runs it once for each
release, before that version starts (docs/deploy.md); when it fails, the version that is running stays.

- Two at the same moment (the app's and the worker's) are fine: one does the work, the other waits for it.
- It never waits long for a table that is in use, since everybody who needs that table would wait behind it. It fails
  then; release again, and it goes on from there. An `AddIndexConcurrently` that failed leaves a half-made index behind,
  marked invalid: drop that first.
- On an older version than the database has seen (somebody went back), it changes nothing.

Written by Rekha.
"""

import time
from typing import Any

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection

# Asked for again and again, never waited for inside Postgres: a migration that makes an index CONCURRENTLY waits for
# every query still going, so the one at work and the one that waits would wait for each other.
LOCK = "SELECT pg_try_advisory_lock(hashtextextended('release', 0))"
UNLOCK = "SELECT pg_advisory_unlock(hashtextextended('release', 0))"


class Command(BaseCommand):
    help = "Migrate the database before a new version starts."

    def handle(self, *args: Any, **options: Any) -> None:
        with connection.cursor() as cursor:
            cursor.execute("SHOW lock_timeout")
            before = cursor.fetchone()[0]
            while not self.my_turn(cursor):
                time.sleep(1)
            try:
                cursor.execute("SELECT set_config('lock_timeout', '10s', false)")
                call_command("migrate", interactive=False, stdout=self.stdout)
            finally:
                cursor.execute("SELECT set_config('lock_timeout', %s, false)", [before])
                cursor.execute(UNLOCK)
        self.stdout.write("The database is ready for this version.")

    def my_turn(self, cursor: Any) -> bool:
        cursor.execute(LOCK)
        return cursor.fetchone()[0]
