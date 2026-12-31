"""core.files' one table: the uploaded files (storage.py says how it is used). Written by Rekha."""

from django.db import models

from modules.core.clock import now


class StoredFile(models.Model):
    """One file. Nobody finds it but through the record whose FileField holds its name, a long random one."""

    name = models.CharField(max_length=60, unique=True)
    data = models.BinaryField()
    size = models.PositiveIntegerField()
    created_at = models.DateTimeField(default=now)

    class Meta:
        db_table = "core_stored_file"

    def __str__(self) -> str:
        return f"file {self.pk} ({self.size} bytes)"
