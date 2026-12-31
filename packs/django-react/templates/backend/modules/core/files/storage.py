"""Where uploaded files live: in the database, so a new release doesn't lose them (it wipes a server's own
disk) and the worker, a server of its own, can read them. They are in the database's backups too.

    class Receipt(ScopedModel):
        photo = models.FileField()                 # that is all: settings.STORAGES sends it here

    receipt.photo.save(upload.name, upload)        # part of the transaction it runs in, like the row itself
    return send_file(receipt.photo, "receipt.png") # an endpoint, once it has found the receipt for this user

- No file has a public address: an endpoint finds the record as this user may, and sends the file.
- The name kept is random. A person's own file name can hold their details: keep it in a field if it is needed.
- Deleting a record deletes its files. Replacing one doesn't: `receipt.photo.delete(save=False)` first.
- A file over settings.FILE_MAX_BYTES is refused (413 from an endpoint).

For many or large files, choose a file service and name its storage class in settings.STORAGES: features
stay as they are. Written by Rekha.
"""

import importlib.util
import re
from contextlib import nullcontext
from pathlib import PurePath
from typing import Any
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile, File
from django.core.files.storage import Storage
from django.db import transaction
from django.db.models import FileField
from django.db.models.fields.files import FieldFile
from ninja.errors import HttpError

from modules.core.files.models import StoredFile

SUFFIX = re.compile(r"\.[a-z0-9]{1,8}")


class FileTooLarge(HttpError):
    """The file is over settings.FILE_MAX_BYTES. An endpoint answers 413 by itself."""

    def __init__(self) -> None:
        super().__init__(413, f"The file is larger than {settings.FILE_MAX_BYTES // 1024**2} MB.")


class DatabaseStorage(Storage):
    def get_available_name(self, name: str, max_length: int | None = None) -> str:
        suffix = PurePath(name).suffix.lower()
        return uuid4().hex + (suffix if SUFFIX.fullmatch(suffix) else "")

    def _save(self, name: str, content: File) -> str:
        content.seek(0)
        data = content.read(settings.FILE_MAX_BYTES + 1)
        data = data.encode() if isinstance(data, str) else bytes(data)
        if len(data) > settings.FILE_MAX_BYTES:
            raise FileTooLarge
        StoredFile.objects.create(name=name, data=data, size=len(data))
        return name

    def _open(self, name: str, mode: str = "rb") -> File:
        if mode != "rb":
            raise ValueError("A stored file is only read. Fix: save a new one.")
        data = StoredFile.objects.filter(name=name).values_list("data", flat=True).first()
        if data is None:
            raise FileNotFoundError(name)
        return ContentFile(bytes(data), name=name)

    def delete(self, name: str) -> None:
        StoredFile.objects.filter(name=name).delete()

    def exists(self, name: str) -> bool:
        return StoredFile.objects.filter(name=name).exists()

    def size(self, name: str) -> int:
        size = StoredFile.objects.filter(name=name).values_list("size", flat=True).first()
        if size is None:
            raise FileNotFoundError(name)
        return size

    def url(self, name: str | None) -> str:
        raise ValueError("A stored file has no address. Fix: send it from an endpoint, with send_file().")


def delete_unused(file: FieldFile) -> None:
    """Delete a deleted record's file, unless another record holds the same one."""
    if not file or not file.name or _held(file.name):
        return
    if isinstance(file.storage, DatabaseStorage):
        file.storage.delete(file.name)  # comes back if the transaction doesn't go through
    else:
        name, storage = file.name, file.storage
        transaction.on_commit(lambda: storage.delete(name))


def _held(name: str) -> bool:
    everyone: Any = nullcontext()
    if importlib.util.find_spec("modules.core.scoping"):  # organisations (E3)
        everyone = importlib.import_module("modules.core.scoping").unscoped("a deleted record's file")
    with everyone:
        return any(
            model._base_manager.filter(**{field.name: name}).exists()
            for model in apps.get_models()
            for field in model._meta.concrete_fields
            if isinstance(field, FileField)
        )
