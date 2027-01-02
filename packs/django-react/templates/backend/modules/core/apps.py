"""core's app config: when Django starts, every module's `handlers.py` (its event subscribers) is loaded.

Nothing imports a handlers.py, so without this a process that only runs a command (the worker, say)
would have no subscribers. And each `migrate` makes the table of the live
site's cache (config/settings/production.py). Written by Rekha.
"""

from typing import Any

from django.apps import AppConfig
from django.core.management import call_command
from django.db.models.signals import post_migrate
from django.utils.module_loading import autodiscover_modules


class CoreConfig(AppConfig):
    name = "modules.core"
    label = "core"

    def ready(self) -> None:
        autodiscover_modules("handlers")
        post_migrate.connect(make_cache_table, sender=self)


def make_cache_table(using: str = "default", **_: Any) -> None:
    call_command("createcachetable", database=using, verbosity=0)  # nothing where there is one, or no such cache
