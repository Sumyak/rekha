# ruff: noqa: I001  (the sample repo orders `seed` as first-party; Rekha's own lint does not know it)
from collections.abc import Iterator
from typing import Any

import pytest
from django.contrib.auth import authenticate
from django.db import transaction

import seed
from modules.accounts.api import Role
from modules.accounts.models import User
from modules.core.api import unscoped

pytestmark = pytest.mark.django_db


@pytest.fixture(scope="module")
def seeded(django_db_setup: None, django_db_blocker: Any) -> Iterator[list[str]]:
    """The demo emails, with the demo data made once for this file: it takes longer as the product grows.
    What a test changes is undone after it."""
    outer = transaction.atomic()
    outer._from_testcase = True  # type: ignore[attr-defined]  # as Django's TestCase: `durable=True` still works in it
    with django_db_blocker.unblock(), outer:
        yield seed.seed()
        transaction.set_rollback(True)


def test_seed_one_login_per_role(seeded):
    assert sorted(seeded) == sorted(f"{role}@example.test" for role in Role)
    for role in Role:
        user = authenticate(email=seed.demo_email(role), password=seed.DEMO_PASSWORD)
        assert user is not None, role
        assert user.role == role.value  # type: ignore[union-attr]


def test_seed_emails_use_the_reserved_example_domain(seeded):
    assert all(email.endswith("@example.test") for email in seeded)


def test_seed_twice_changes_nothing(seeded):
    first = sorted(User.objects.values_list("id", "email", "role"))
    seed.seed()
    assert sorted(User.objects.values_list("id", "email", "role")) == first


def test_restore_brings_back_a_changed_or_removed_login(seeded):
    roles = list(Role)
    User.objects.filter(email=seed.demo_email(roles[0])).update(is_active=False, role="nobody")
    if len(roles) > 1:
        # Deleting a user looks for the rows that point to them, in every organisation's tables.
        with unscoped("the test removes a demo login"):
            User.objects.filter(email=seed.demo_email(roles[1])).delete()
    seed.restore()
    assert User.objects.count() == len(roles)
    assert authenticate(email=seed.demo_email(roles[0]), password=seed.DEMO_PASSWORD) is not None


def test_seed_refuses_production(seeded, settings):
    User.objects.update(role="nobody")
    settings.ENVIRONMENT = "production"
    with pytest.raises(seed.SeedRefused, match="production"):
        seed.seed()
    assert not User.objects.exclude(role="nobody").exists()  # no demo login made, or put back, before it refused


def test_the_command_line_says_why_it_refused(settings, capsys):
    settings.ENVIRONMENT = "production"
    assert seed.main() == 1
    assert "production" in capsys.readouterr().err
