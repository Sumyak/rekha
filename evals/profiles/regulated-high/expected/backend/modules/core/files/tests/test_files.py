"""Uploaded files: kept in the database, sent safely, gone with their record (storage.py). Written by Rekha."""

from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

import pytest
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection, models, transaction
from django.db.models.signals import post_delete
from django.test.utils import isolate_apps

from modules.core.files import storage
from modules.core.files.apps import delete_its_files
from modules.core.files.models import StoredFile
from modules.core.files.send import send_file
from modules.core.files.storage import DatabaseStorage, FileTooLarge

pytestmark = pytest.mark.django_db


@pytest.fixture
def receipts(monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A made-up model with a file, for one test."""
    with isolate_apps("modules.core.files"):

        class Receipt(models.Model):
            photo = models.FileField()

            class Meta:
                app_label = "core_files"

    monkeypatch.setattr(storage, "apps", SimpleNamespace(get_models=lambda: [Receipt]))
    post_delete.connect(delete_its_files, sender=Receipt)
    with connection.schema_editor() as editor:
        editor.create_model(Receipt)
    yield Receipt
    post_delete.disconnect(delete_its_files, sender=Receipt)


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


def test_a_deleted_record_takes_its_file_with_it(receipts: Any):
    first, second = receipts(), receipts()
    first.photo.save("a.png", ContentFile(b"a"))
    second.photo.save("b.png", ContentFile(b"b"))
    copy = receipts.objects.create(photo=second.photo.name)
    with pytest.raises(RuntimeError), transaction.atomic():
        receipts.objects.all().delete()
        raise RuntimeError
    assert StoredFile.objects.count() == 2  # the delete didn't go through, so nothing is lost
    receipts.objects.filter(pk__in=[first.pk, second.pk]).delete()
    assert [f.name for f in StoredFile.objects.all()] == [copy.photo.name]  # another record still holds it
    copy.delete()
    assert not StoredFile.objects.exists()


@pytest.mark.parametrize(
    ("name", "shown"), [("a.png", True), ("a.pdf", True), ("a.html", False), ("a.svg", False), ("a", False)]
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
