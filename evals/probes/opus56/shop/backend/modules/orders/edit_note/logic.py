"""Edit note: the rules, as pure functions.

No database, clock, network or environment in this file.
"""


def may_edit(status: str) -> bool:
    """Whether staff may change the delivery note of an order in this status."""
    return status == "placed"
