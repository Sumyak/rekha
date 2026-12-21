"""R-NEVER-3: never send an order reminder after 9 pm. Its table; test_reminders_wired.py goes through the endpoint."""

import pytest

from modules.orders.send_reminder import logic

CASES = [
    pytest.param(20, True, id="allowed-at-8pm"),
    pytest.param(22, False, id="blocked-at-10pm"),
    pytest.param(21, False, id="boundary-at-9pm"),
]


@pytest.mark.parametrize(("hour", "allowed"), CASES)
def test_r_never_3_table(hour: int, allowed: bool) -> None:
    assert logic.may_send(hour) is allowed
