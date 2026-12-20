"""Billing's table: what was taken for a booking."""

from django.db import models


class Charge(models.Model):
    """One amount taken for a booking: its charge, or its fee."""

    booking_id = models.IntegerField()
    kind = models.CharField(max_length=20)
