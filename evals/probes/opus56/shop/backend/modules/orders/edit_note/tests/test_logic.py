"""Edit note: the rules as a table."""

import pytest

from modules.orders.edit_note import logic


@pytest.mark.parametrize(("status", "allowed"), [("placed", True), ("packed", False)])
def test_rules_table(status: str, allowed: bool) -> None:
    assert logic.may_edit(status) is allowed
