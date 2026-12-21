"""The owner reads what the shop sold on one day."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.conf import settings
from django.test import Client

from modules.accounts.api import Role, create_user

pytestmark = pytest.mark.django_db


def test_the_report_counts_the_shops_own_day(shop, make_order):
    owner = Client()
    owner.force_login(create_user("owner@example.test", Role.OWNER, organisation=shop))
    for day, hour, total in ((1, 23, 500), (2, 0, 1000), (2, 23, 2000), (3, 0, 4000)):
        make_order(total_minor=total, placed_at=datetime(2027, 3, day, hour, 30, tzinfo=ZoneInfo(settings.TIME_ZONE)))
    answer = owner.get("/api/reports/daily_sales/?day=2027-03-02").json()
    assert (answer["day"], answer["orders"], answer["total_minor"]) == ("2027-03-02", 2, 3000)
