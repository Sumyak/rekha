"""The orders module's tables.

Only this module reads or writes them; others go through `api.py`.
"""

from typing import Any

from django.db import models

from modules.core.api import ScopedModel, now


class Customer(ScopedModel):
    """Someone who orders from one shop."""

    name = models.CharField(max_length=200)
    email = models.EmailField(blank=True, default="")

    def __str__(self) -> str:
        return f"customer {self.pk}"


class PickupSlot(ScopedModel):
    """A time at which orders are picked up."""

    starts_at = models.DateTimeField()
    capacity = models.PositiveIntegerField(default=10)

    def __str__(self) -> str:
        return f"slot {self.pk}"


class Order(ScopedModel):
    class Status(models.TextChoices):
        OPEN = "open"
        PACKED = "packed"
        CANCELLED = "cancelled"

    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="orders")
    slot = models.ForeignKey(PickupSlot, on_delete=models.PROTECT, null=True, blank=True, related_name="orders")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    total_cents = models.PositiveIntegerField(default=0)
    payment_ref = models.CharField(max_length=40, blank=True, default="")
    created_at = models.DateTimeField(default=now)
    customer_id: Any
    slot_id: Any

    def __str__(self) -> str:
        return f"order {self.pk}"


class OrderLine(ScopedModel):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    product = models.CharField(max_length=200)
    quantity = models.PositiveIntegerField()
    unit_cents = models.PositiveIntegerField()

    def __str__(self) -> str:
        return f"line {self.pk}"
