"""Where uploaded files live: in the database. A new release wipes a server's own disk, and another server (a
worker, say) couldn't read it. They are in the database's backups too.

    photo = models.FileField()                     # in a model: that is all, settings.STORAGES sends it here

    receipt.photo = upload                         # a new file, or one in place of the old
    receipt.save()
    return send_file(receipt.photo, "receipt.png") # an endpoint, once it has found the receipt for this user

- No file has a public address: an endpoint finds the record as this user may, and sends the file.
- The name kept is random. A person's own file name can hold their details: keep it in a field if it is needed.
- A file that no record's FileField holds any more is deleted within two days: its record was deleted, it was
  replaced, or its record was never saved. So never keep a file's name anywhere but in a FileField.
- A file over settings.FILE_MAX_BYTES is refused (413 from an endpoint).

For many or large files, choose a file service and name its storage class in settings.STORAGES: features
stay as they are. Written by Rekha.
"""

import re
from datetime import timedelta
from pathlib import PurePath
from uuid import uuid4

from django.apps import apps
from django.conf import settings
from django.core.files.base import ContentFile, File
from django.core.files.storage import Storage
from django.db.models import Exists, FileField, OuterRef, QuerySet
from ninja.errors import HttpError

from modules.core.clock import now, today
from modules.core.files.models import StoredFile

SUFFIX = re.compile(r"\.[a-z0-9]{1,8}")
# With background jobs core's tasks.py calls delete_unused each night; without, the day's first upload does.
NIGHTLY = apps.is_installed("procrastinate.contrib.django")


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
        if not NIGHTLY and not StoredFile.objects.filter(created_at__date=today()).exists():
            delete_unused()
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


def delete_unused() -> int:
    """Delete the files no record holds, and say how many. Yesterday's and today's stay: a record may still
    be on its way to being saved. It reads every row, whatever a model's own manager hides."""
    unused = StoredFile.objects.filter(created_at__lt=now() - timedelta(days=1))
    for model in apps.get_models():
        for field in model._meta.concrete_fields:
            if isinstance(field, FileField):
                holders = QuerySet(model).filter(**{field.name: OuterRef("name")})
                unused = unused.filter(~Exists(holders))
    return unused.delete()[0]
