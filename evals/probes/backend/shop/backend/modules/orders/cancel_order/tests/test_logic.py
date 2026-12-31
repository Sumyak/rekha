"""Cancel order: the rules as a table."""

import pytest

from modules.orders.cancel_order import logic


@pytest.mark.parametrize("status", ["packed", "cancelled"])
def test_only_an_open_order_is_cancelled(status: str) -> None:
    logic.check("open")
    with pytest.raises(logic.Refused):
        logic.check(status)
