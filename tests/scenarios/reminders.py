"""A feature that sends reminders, for a behaviour rule "never after 9 pm": what an agent writes to bring the rule to
life, in any rendered repo. Scenario 1 walks it, and so does the `plan08` step of the sample run."""

from __future__ import annotations

from tests.scenarios.walk import Shop

LOGIC = '''"""Send reminder: the rule, as a pure function."""

LAST_HOUR = 21


def may_send(hour: int) -> bool:
    """Whether a reminder may go out in this hour of the shop's day."""
    return hour < LAST_HOUR
'''
TEST_LOGIC = '''"""Send reminder: the rule as a table."""

import pytest

from modules.{module}.send_reminder import logic


@pytest.mark.parametrize(("hour", "allowed"), [(0, True), (20, True), (23, False)])
def test_rules_table(hour: int, allowed: bool) -> None:
    assert logic.may_send(hour) is allowed
'''
SERVICE = '''"""Send reminder: the use case, and the feature's entry point."""

from zoneinfo import ZoneInfo

from django.conf import settings

from modules.core.api import now
from modules.{module}.send_reminder import logic


def send(item_id: int) -> bool:
    """Send the reminder for `item_id`, unless it is too late in the day. Whether it went."""
    return item_id > 0 and logic.may_send(now().astimezone(ZoneInfo(settings.TIME_ZONE)).hour)
'''
ENDPOINT = '''"""Send reminder: the HTTP side. Parse the request, call the service, return the answer. No logic here."""

from django.http import HttpRequest
from ninja import Router
from ninja.errors import HttpError

from modules.accounts.api import Role, require_role
from modules.{module}.send_reminder import service

router = Router(tags=["{module}"])


@router.post("/{{item_id}}", auth=require_role(Role.STAFF))
def send(request: HttpRequest, item_id: int) -> dict[str, bool]:
    if not service.send(item_id):
        raise HttpError(409, "Too late in the day to send a reminder.")
    return {{"sent": True}}
'''
TABLE = '''"""{rule}: never send a reminder after 9 pm."""

import pytest

from modules.{module}.send_reminder import logic

CASES = [
    pytest.param(20, True, id="allowed-at-8pm"),
    pytest.param(22, False, id="blocked-at-10pm"),
    pytest.param(21, False, id="boundary-at-9pm"),
]


@pytest.mark.parametrize(("hour", "allowed"), CASES)
def test_{slug}_table(hour: int, allowed: bool) -> None:
    assert logic.may_send(hour) is allowed
'''
WIRED_HEAD = '''"""{rule} through the route itself: what a person gets when they press the button."""

from datetime import datetime
from zoneinfo import ZoneInfo

import time_machine
from django.conf import settings
from tests.rules import harness


def at(hour: int) -> datetime:
    return datetime(2027, 3, 1, hour, tzinfo=ZoneInfo(settings.TIME_ZONE))
'''
WIRED_CASE = """

@harness.wired("{rule}", entry="{entry}", case="{case}")
def test_{slug}_wired_route_{case}(client_as):
    with time_machine.travel(at({hour}), tick=False):
        answer = client_as("staff").post("/api/{module}/send_reminder/7")
    assert answer.status_code == {status}
"""
CASES = (("blocked", 22, 409), ("allowed", 20, 200), ("boundary", 21, 409))


class Reminders:
    """The feature `send_reminder` in `module`, and the tests that prove `rule` about it."""

    def __init__(self, repo: Shop, module: str, rule: str):
        self.repo, self.module = repo, module
        self.slug = rule.lower().replace("-", "_")
        self.names = {"module": module, "rule": rule, "slug": self.slug}
        tests = f"backend/modules/{module}/tests"
        self.table, self.wired = f"{tests}/test_reminders.py", f"{tests}/test_reminders_wired.py"
        self.entry = f"endpoint:POST /api/{module}/send_reminder/{{item_id}}"

    def build_route(self) -> None:
        """The route that sends one, through the rule in logic.py."""
        self.repo.make("new-feature", f"MODULE={self.module}", "NAME=send_reminder")
        feature = f"backend/modules/{self.module}/send_reminder"
        self.repo.write(f"{feature}/logic.py", LOGIC)
        self.repo.write(f"{feature}/tests/test_logic.py", TEST_LOGIC.format(**self.names))
        self.repo.write(f"{feature}/service.py", SERVICE.format(**self.names))
        self.repo.write(f"{feature}/endpoint.py", ENDPOINT.format(**self.names))

    def write_table(self) -> None:
        self.repo.write(self.table, TABLE.format(**self.names))

    def write_wiring(self, *wanted: str) -> None:
        """A test through the route for each case wanted."""
        body = [
            WIRED_CASE.format(entry=self.entry, case=c, hour=h, status=s, **self.names)
            for c, h, s in CASES
            if c in wanted
        ]
        self.repo.write(self.wired, WIRED_HEAD.format(**self.names) + "".join(body))
