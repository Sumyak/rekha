"""R-NEVER-3 through the endpoint: no reminder leaves after 9 pm in the shop's time."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import time_machine
from django.conf import settings
from tests.rules import harness

from modules.accounts.api import Role, create_user


@pytest.fixture
def staff_user(shop):
    return create_user("staff@example.test", Role.STAFF, organisation=shop)


def at(hour: int) -> datetime:
    return datetime(2027, 3, 1, hour, tzinfo=ZoneInfo(settings.TIME_ZONE))


@harness.wired("R-NEVER-3", entry="endpoint:POST /api/orders/send_reminder/{order_id}", case="blocked")
def test_r_never_3_wired_route_blocked(client, staff_user, make_order):
    order = make_order()
    with time_machine.travel(at(22), tick=False):
        client.force_login(staff_user)
        answer = client.post(f"/api/orders/send_reminder/{order.pk}")
    assert answer.status_code == 409


@harness.wired("R-NEVER-3", entry="endpoint:POST /api/orders/send_reminder/{order_id}", case="allowed")
def test_r_never_3_wired_route_allowed(client, staff_user, make_order):
    order = make_order()
    with time_machine.travel(at(20), tick=False):
        client.force_login(staff_user)
        answer = client.post(f"/api/orders/send_reminder/{order.pk}")
    assert answer.status_code == 200


@harness.wired("R-NEVER-3", entry="endpoint:POST /api/orders/send_reminder/{order_id}", case="boundary")
def test_r_never_3_wired_route_boundary(client, staff_user, make_order):
    order = make_order()
    with time_machine.travel(at(21), tick=False):
        client.force_login(staff_user)
        answer = client.post(f"/api/orders/send_reminder/{order.pk}")
    assert answer.status_code == 409
