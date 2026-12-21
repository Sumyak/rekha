"""The orders module's tables.

Only this module reads or writes them; others go through `api.py`.
"""

from django.db import models

from modules.core.api import ScopedModel, now


class Order(ScopedModel):
    """One customer order. `total_minor` is in the smallest unit of the shop's currency."""

    class Status(models.TextChoices):
        PLACED = "placed"
        PACKED = "packed"

    customer_name = models.CharField(max_length=200)
    customer_phone = models.CharField(max_length=32)
    delivery_note = models.CharField(max_length=300, blank=True, default="")
    total_minor = models.PositiveIntegerField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PLACED)
    placed_at = models.DateTimeField(default=now)
    packed_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    reminded_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"order {self.pk}"
