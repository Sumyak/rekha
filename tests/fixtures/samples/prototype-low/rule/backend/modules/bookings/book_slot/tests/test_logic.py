"""Book slot: the rules as a table. Each row is an input and the output it must give."""

from datetime import UTC, datetime, timedelta

import pytest

from modules.bookings.book_slot import logic

NOON = datetime(2027, 3, 1, 12, tzinfo=UTC)


@pytest.mark.parametrize(("away", "allowed"), [(timedelta(days=1), True), (timedelta(days=-1), False)])
def test_rules_table(away: timedelta, allowed: bool) -> None:
    assert logic.can_book(NOON + away, NOON) is allowed
