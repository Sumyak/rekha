"""core.seen's app config: its check runs with Django's own, so with every `manage.py` command. Written by Rekha."""

from django.apps import AppConfig
from django.core import checks


class CoreSeenConfig(AppConfig):
    name = "modules.core.seen"
    label = "core_seen"

    def ready(self) -> None:
        from modules.core.seen.check import every_sensitive_table_is_marked

        checks.register(every_sensitive_table_is_marked, checks.Tags.models)
