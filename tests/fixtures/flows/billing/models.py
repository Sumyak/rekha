"""Billing's table: what was taken for an order."""

from django.db import models

from modules.core.api import ScopedModel


class Charge(ScopedModel):
    """One amount taken for an order: its charge, or its fee."""

    order_id = models.IntegerField()
    kind = models.CharField(max_length=20)
