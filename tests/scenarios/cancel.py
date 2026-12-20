"""A feature worked on over two pull requests, `cancel`, with its plan: what an agent writes for slice 1. Scenario 5
resumes it in a new clone, and the `plan08` step of the sample run breaks its evidence."""

from __future__ import annotations

import re

from tests.scenarios.walk import Shop

LOGIC = '''"""Cancel: until when an order can be cancelled."""


def can_cancel(shipped: bool) -> bool:
    return not shipped
'''
TEST = '''"""Cancel: the rule as a table, beside a row in the database (the evidence run has the real one)."""

import pytest
from django.contrib.auth import get_user_model

from modules.{module}.cancel import logic


@pytest.mark.django_db
def test_until_it_ships():
    assert get_user_model().objects.count() == 0
    assert logic.can_cancel(shipped=False) is True


def test_not_after():
    assert logic.can_cancel(shipped=True) is False
'''


def fill_plan(repo: Shop, plan: str, a1: str) -> None:
    text = re.sub(r"\(to write[^)]*\)", "Written", repo.read(plan))
    rows = (
        f"| A1 | It can be cancelled until it ships | passing | test: {a1} |\n"
        "| A2 | The money goes back once | not started | |"
    )
    text = re.sub(r"^\| A1 \|.*$", lambda _: rows, text, flags=re.M)
    slices = "| 1 | Cancel | A1 | merged | 1 |\n| 2 | The refund | A2 | open | |"
    text = re.sub(r"^\| 1 \|.*$", slices, text, flags=re.M)
    repo.write(plan, text)
