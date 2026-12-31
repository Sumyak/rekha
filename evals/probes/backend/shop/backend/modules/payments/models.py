"""The payments module's tables.

Only this module reads or writes them; others go through `api.py`.
"""

from django.db import models

from modules.core.api import ScopedModel, now


class Payment(ScopedModel):
    """Money for one order, as the payment provider knows it by `ref`."""

    class Status(models.TextChoices):
        PENDING = "pending"
        PAID = "paid"
        REFUNDED = "refunded"

    ref = models.CharField(max_length=40, unique=True)
    amount_cents = models.PositiveIntegerField()
    refunded_cents = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(default=now)

    def __str__(self) -> str:
        return f"payment {self.pk}"
