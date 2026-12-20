"""Book slot: the rules, as pure functions. No database, clock, network or environment in this file."""

from datetime import datetime


def can_book(slot: datetime, at: datetime) -> bool:
    """Whether a booking for `slot` may still be taken at the moment `at`."""
    return slot > at
