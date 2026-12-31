"""Place order: the rules, as pure functions.

No database, clock, network or environment in this file.
"""

from collections.abc import Sequence


class Refused(Exception):
    """The order can't be placed; the text is for the person who placed it."""


def total_cents(lines: Sequence[tuple[int, int]]) -> int:
    """The price of an order from its lines, each a quantity and a unit price in cents."""
    if not lines:
        raise Refused("An order needs at least one line.")
    if any(quantity < 1 for quantity, _ in lines):
        raise Refused("Each line needs a quantity of 1 or more.")
    return sum(quantity * unit for quantity, unit in lines)
