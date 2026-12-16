"""core's one table: the later-action record (R044; `later.py` says how it is used).

A row is the truth about one later action: what to run (`name`, with `key` and `payload`), how far it got
(`status`, `tries`, `last_error`) and when it may run next (`next_try_at`; `claim` and `claimed_until` while
a worker calls an outside service). A job in the queue only nudges it. `payload` holds ids, numbers,
booleans and short codes, and `last_error` an exception's class name or a short code: never a person's
details, never message text.

With organisations (E3) the organisation is part of the key, so the same key in two organisations is two
actions, and the `key` a handler is given starts with it (`org7:<name>:<key>`, see `later.py`). It is left
empty for an action recorded inside `unscoped("why")`. This table is not a ScopedModel: the worker reads
it across organisations, and runs each action in its own.
Written by Rekha.
"""

import importlib.util
from typing import Any

from django.db import models

from modules.core.clock import now

# Organisations (E3) are on in a repo that has core's scoping guard; that file is rendered only then.
ORGANISATIONS = importlib.util.find_spec("modules.core.scoping") is not None


class LaterAction(models.Model):
    class Status(models.TextChoices):
        WAITING = "waiting"
        DONE = "done"
        FAILED = "failed"
        NEEDS_PERSON = "needs_person"

    if ORGANISATIONS:
        organisation = models.ForeignKey(
            "accounts.Organisation", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
        )
        organisation_id: Any
    name = models.CharField(max_length=200)
    key = models.CharField(max_length=128)
    payload = models.JSONField(default=dict)
    payload_sha = models.CharField(max_length=64)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.WAITING)
    tries = models.PositiveIntegerField(default=0)
    next_try_at = models.DateTimeField(default=now)
    claim = models.CharField(max_length=32, blank=True, default="")
    claimed_until = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=100, blank=True, default="")
    created_at = models.DateTimeField(default=now)
    updated_at = models.DateTimeField(default=now)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "core_later_action"
        constraints = [
            models.UniqueConstraint(
                fields=["organisation", "name", "key"], name="core_later_action_one_per_key", nulls_distinct=False
            )
            if ORGANISATIONS
            else models.UniqueConstraint(fields=["name", "key"], name="core_later_action_one_per_key")
        ]
        # What the sweep reads: the waiting actions nobody has touched for a while.
        indexes = [
            models.Index(fields=["updated_at"], condition=models.Q(status="waiting"), name="core_later_action_waiting")
        ]

    def __str__(self) -> str:
        return f"later action {self.pk} ({self.name}, {self.status})"
