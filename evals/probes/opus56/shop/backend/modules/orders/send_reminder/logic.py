"""Send reminder: the rules, as pure functions.

No database, clock, network or environment in this file.
"""

LAST_HOUR = 21


def may_send(hour: int) -> bool:
    """Whether a reminder may go out in this hour of the shop's day (R-NEVER-3)."""
    return hour < LAST_HOUR
