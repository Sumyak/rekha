"""What other modules may ask about orders."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db.models import Count, Sum

from modules.orders.models import Order


@dataclass(frozen=True)
class DaySales:
    orders: int
    total_minor: int


def day_sales(day: date) -> DaySales:
    """The orders placed on `day`, the shop's day, for the organisation in scope."""
    start = datetime.combine(day, time.min, tzinfo=ZoneInfo(settings.TIME_ZONE))
    placed = Order.objects.filter(placed_at__gte=start, placed_at__lt=start + timedelta(days=1))
    row = placed.aggregate(orders=Count("pk"), total=Sum("total_minor"))
    return DaySales(orders=row["orders"], total_minor=row["total"] or 0)
