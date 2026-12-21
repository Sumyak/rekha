"""Send reminder: the rules as a table."""

import pytest

from modules.orders.send_reminder import logic


@pytest.mark.parametrize(("hour", "allowed"), [(0, True), (20, True), (21, False), (23, False)])
def test_rules_table(hour: int, allowed: bool) -> None:
    assert logic.may_send(hour) is allowed
