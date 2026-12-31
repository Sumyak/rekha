"""Uploaded files: kept in the database, sent safely, deleted once no record holds them. Written by Rekha."""

from collections.abc import Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, models
from django.test.utils import isolate_apps

from modules.core.clock import now
from modules.core.files import storage
from modules.core.files.models import StoredFile
from modules.core.files.send import send_file
from modules.core.files.storage import DatabaseStorage, FileTooLarge

pytestmark = pytest.mark.django_db


class Shown(models.Manager):
    def get_queryset(self) -> Any:
        return super().get_queryset().filter(hidden=False)


@pytest.fixture
def receipts(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A made-up model with a file, for one test."""
    with isolate_apps("modules.core.files"):

        class Receipt(models.Model):
            photo = models.FileField()
            hidden = models.BooleanField(default=False)
            objects = Shown()

            class Meta:
                base_manager_name = "objects"
                app_label = "core_files"

    monkeypatch.setattr(storage, "apps", SimpleNamespace(get_models=lambda: [Receipt]))
    with connection.schema_editor() as editor:
        editor.create_model(Receipt)
    yield Receipt


def test_a_file_is_kept_in_the_database_under_a_name_that_says_nothing(receipts: Any):
    assert isinstance(default_storage, DatabaseStorage)
    receipt = receipts()
    receipt.photo.save("Sam Smith's receipt.PNG", ContentFile(b"made up"))
    again = receipts.objects.get()
    assert again.photo.read() == b"made up" and again.photo.size == 7
    assert again.photo.name.endswith(".png") and "Smith" not in again.photo.name
    with pytest.raises(ValueError, match="send_file"):
        _ = again.photo.url


def test_a_file_too_large_is_refused_and_nothing_is_kept(settings: Any):
    settings.FILE_MAX_BYTES = 1024**2
    default_storage.save("a.png", ContentFile(b"x" * 1024**2))
    with pytest.raises(FileTooLarge, match="larger than 1 MB") as refused:
        default_storage.save("a.png", ContentFile(b"x" * (1024**2 + 1)))
    assert refused.value.status_code == 413 and StoredFile.objects.count() == 1


def test_only_a_file_no_record_holds_is_deleted(receipts: Any):
    def stored(name: str, **fields: Any) -> Any:
        receipt = receipts(**fields)
        receipt.photo.save(name, ContentFile(name.encode()))
        return receipt

    deleted, replaced, kept, hidden = stored("a"), stored("b"), stored("c"), stored("d", hidden=True)
    default_storage.save("never saved", ContentFile(b"e"))
    receipts.objects.create(photo=deleted.photo.name)  # another record holds the same one
    deleted.delete()
    replaced.photo = ContentFile(b"new", name="b")
    replaced.save()
    assert storage.delete_unused() == 0  # they are from today: a record may be on its way
    StoredFile.objects.update(created_at=now() - timedelta(days=2))
    assert storage.delete_unused() == 2  # the replaced one and the one never saved
    assert [bytes(f.data) for f in StoredFile.objects.order_by("pk")] == [b"a", b"c", b"d", b"new"]
    assert kept.photo.read() == b"c" and hidden.photo.read() == b"d"


def test_without_a_worker_the_first_upload_of_the_day_cleans_up(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(storage, "NIGHTLY", False)
    old = default_storage.save("a", ContentFile(b"a"))
    StoredFile.objects.update(created_at=now() - timedelta(days=2))
    new = default_storage.save("b", ContentFile(b"b"))
    assert not default_storage.exists(old) and default_storage.exists(new)


@pytest.mark.parametrize(
    ("name", "shown"),
    [("a.png", True), ("a.pdf", True), ("a.html", False), ("a.svg", False), ("a.pdf.gz", False), ("a", False)],
)
def test_only_harmless_kinds_are_shown_in_the_page(receipts: Any, name: str, shown: bool):
    receipt = receipts()
    receipt.photo.save(name, ContentFile(b"<script>made up</script>"))
    sent = send_file(receipt.photo, name)
    assert sent["Content-Disposition"].startswith("inline" if shown else "attachment")
    assert sent["X-Content-Type-Options"] == "nosniff" and "no-store" in sent["Cache-Control"]
    assert b"".join(sent) == b"<script>made up</script>"  # pyright: ignore[reportArgumentType]


def test_a_file_that_is_not_there_says_so():
    with pytest.raises(FileNotFoundError):
        default_storage.open("gone.png")
    with pytest.raises(FileNotFoundError):
        default_storage.size("gone.png")
