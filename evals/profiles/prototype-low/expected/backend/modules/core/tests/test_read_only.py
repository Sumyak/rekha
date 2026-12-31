"""`read_only()`: what only looks can't change anything, now or later (read_only.py). Written by Rekha."""

from collections.abc import Callable
from typing import Any

import pytest
from django.contrib.auth.models import Group
from django.db import DatabaseError, connection, transaction

from modules.core.read_only import ReadOnly, read_only

pytestmark = pytest.mark.django_db


def raw() -> None:
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM auth_group")


def nested() -> None:
    with transaction.atomic():
        Group.objects.create(name="b")


WAYS: list[tuple[Callable[[], Any], type[Exception]]] = [
    (lambda: Group.objects.create(name="b"), DatabaseError),
    (raw, DatabaseError),
    (nested, DatabaseError),
    (lambda: transaction.on_commit(lambda: None), ReadOnly),
]


@pytest.mark.parametrize(("change", "error"), WAYS)
def test_no_change_is_made_now_or_later(change: Callable[[], Any], error: type[Exception]):
    Group.objects.create(name="a")
    with pytest.raises(error), read_only():
        assert Group.objects.get().name == "a"  # reading works
        change()
    assert not connection.run_on_commit
    Group.objects.create(name="c")  # and so does writing, afterwards
    assert Group.objects.count() == 2
