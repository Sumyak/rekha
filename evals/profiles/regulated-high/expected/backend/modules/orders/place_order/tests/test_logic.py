"""Place order: the rules as a table.

Each row is an input and the output it must give.
"""

import pytest

from modules.orders.place_order import logic

# (what the row shows, input, expected output). Add a row for every rule written in logic.py.
CASES: list[tuple[str, object, object]] = []


@pytest.mark.parametrize(("why", "given", "expected"), CASES)
def test_rules_table(why: str, given: object, expected: object) -> None:
    assert logic.decide(given) == expected
