"""core.seen's one table: who was shown which sensitive record (sensitive.py says how it is filled).

It holds ids and never a person's details, so the id of a sensitive table must not be one (a national number,
an email address). A database trigger refuses to change or delete a line. Written by Rekha.
"""

from django.db import models

from modules.core.clock import now


class Seen(models.Model):
    """One record read for one person in one request; or, with no `record`, a read that names none, and why."""

    at = models.DateTimeField(default=now)
    user = models.CharField(max_length=64, blank=True)  # the user's id, kept when the user is gone; "" is nobody
    table = models.CharField(max_length=120)
    record = models.CharField(max_length=255, blank=True)
    why = models.CharField(max_length=200, blank=True)
    route = models.CharField(max_length=300)  # GET api/patients/{id}: the route, never the address itself
    status = models.PositiveSmallIntegerField()  # what the request answered; a refusal can still say something

    class Meta:
        db_table = "core_seen"
        indexes = [
            models.Index(fields=["table", "record", "at"], name="core_seen_record"),
            models.Index(fields=["user", "at"], name="core_seen_user"),
        ]

    def __str__(self) -> str:
        return f"user {self.user or 'nobody'} was shown {self.table} {self.record or '(no record named)'}"
