"""`manage.py run_worker`: the background jobs, as the live site's image runs them (docs/deploy.md).

When the worker ends by itself, because the database went away, this ends with an error. Procrastinate's own command
says that all is well then, and a host that only starts again what failed would leave the jobs undone.

Written by Rekha.
"""

from typing import Any

from django.core.management.base import BaseCommand, CommandError

from modules.core import jobs


class Command(BaseCommand):
    help = "Run the background jobs, and fail when the worker ends by itself."

    def handle(self, *args: Any, **options: Any) -> None:
        if not jobs.run_worker():
            raise CommandError("The worker ended by itself: start it again.")
