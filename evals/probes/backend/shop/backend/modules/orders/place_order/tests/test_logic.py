"""Place order: the rules as a table.

Each row is an input and the output it must give.
"""

import pytest

from modules.orders.place_order import logic

# (what the row shows, input, expected output). Add a row for every rule written in logic.py.
CASES: list[tuple[str, list[tuple[int, int]], int]] = [
    ("one line", [(2, 150)], 300),
    ("several lines", [(1, 1000), (3, 50)], 1150),
    ("a free line", [(1, 0)], 0),
]


@pytest.mark.parametrize(("why", "given", "expected"), CASES)
def test_rules_table(why: str, given: list[tuple[int, int]], expected: int) -> None:
    assert logic.total_cents(given) == expected


@pytest.mark.parametrize("given", [[], [(0, 100)], [(1, 100), (-1, 100)]])
def test_an_order_with_nothing_in_it_is_refused(given: list[tuple[int, int]]) -> None:
    with pytest.raises(logic.Refused):
        logic.total_cents(given)
