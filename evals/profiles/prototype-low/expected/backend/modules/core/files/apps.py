"""core.files' app config: a record that is deleted takes its files with it. Written by Rekha."""

from typing import Any

from django.apps import AppConfig, apps
from django.db.models import FileField, Model
from django.db.models.signals import post_delete


class CoreFilesConfig(AppConfig):
    name = "modules.core.files"
    label = "core_files"

    def ready(self) -> None:
        # Only the models that have a file: a listener on every model would slow each delete.
        for model in apps.get_models():
            if any(isinstance(field, FileField) for field in model._meta.concrete_fields):
                post_delete.connect(delete_its_files, sender=model, dispatch_uid="core_files")


def delete_its_files(sender: type[Model], instance: Any, **kwargs: Any) -> None:
    from modules.core.files.storage import delete_unused  # it needs the models, which are loaded by now

    for field in sender._meta.concrete_fields:
        if isinstance(field, FileField):
            delete_unused(getattr(instance, field.attname))
