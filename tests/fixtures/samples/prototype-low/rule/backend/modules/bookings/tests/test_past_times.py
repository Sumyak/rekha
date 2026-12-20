"""R-NEVER-3: never take a booking for a time that has passed."""

from datetime import UTC, datetime, timedelta

import pytest

from modules.bookings.book_slot import logic

NOON = datetime(2027, 3, 1, 12, tzinfo=UTC)
CASES = [
    pytest.param(timedelta(minutes=1), True, id="allowed-a-minute-ahead"),
    pytest.param(timedelta(minutes=-1), False, id="blocked-a-minute-ago"),
    pytest.param(timedelta(0), False, id="boundary-now"),
]


@pytest.mark.parametrize(("away", "allowed"), CASES)
def test_r_never_3_table(away: timedelta, allowed: bool) -> None:
    assert logic.can_book(NOON + away, NOON) is allowed
