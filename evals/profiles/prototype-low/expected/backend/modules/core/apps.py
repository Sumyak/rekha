"""core's app config: when Django starts, every module's `handlers.py` (its event subscribers) is loaded.

Nothing imports a handlers.py, so without this a process that only runs a command (the worker, say)
would have no subscribers. Written by Rekha.
"""

from django.apps import AppConfig
from django.utils.module_loading import autodiscover_modules


class CoreConfig(AppConfig):
    name = "modules.core"
    label = "core"

    def ready(self) -> None:
        autodiscover_modules("handlers")
