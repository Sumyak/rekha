"""Cancel order: the rules, as pure functions.

No database, clock, network or environment in this file.
"""


class Refused(Exception):
    """The order can't be cancelled; the text is for the person who asked."""


def check(status: str) -> None:
    """Only an open order can be cancelled."""
    if status != "open":
        raise Refused(f"Only an open order can be cancelled, and this one is {status}.")
