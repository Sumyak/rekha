"""The clock. Everything that needs the time asks here, so a test can move it (time-machine)."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from django.conf import settings


def now() -> datetime:
    """The current moment: timezone-aware, in UTC."""
    return datetime.now(UTC)


def today() -> date:
    """Today's date in the project's time zone (`TIME_ZONE` in settings)."""
    return now().astimezone(ZoneInfo(settings.TIME_ZONE)).date()
