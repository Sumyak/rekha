"""Daily sales: the use case."""

from datetime import date
from typing import Any

from modules.orders.api import day_sales


def report(day: date) -> dict[str, Any]:
    """What the shop sold on `day`, for the organisation in scope."""
    sales = day_sales(day)
    return {"day": day, "orders": sales.orders, "total_minor": sales.total_minor}
