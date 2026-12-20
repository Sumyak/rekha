# ruff: noqa: I001  (the sample repo orders `seed` as first-party; Rekha's own lint does not know it)
import pytest
from django.contrib.auth import authenticate

import seed
from modules.accounts.api import Role
from modules.accounts.models import User
from modules.core.api import unscoped

pytestmark = pytest.mark.django_db


def test_seed_one_login_per_role():
    emails = seed.seed()
    assert sorted(emails) == sorted(f"{role}@example.test" for role in Role)
    for role in Role:
        user = authenticate(email=seed.demo_email(role), password=seed.DEMO_PASSWORD)
        assert user is not None, role
        assert user.role == role.value  # type: ignore[union-attr]


def test_seed_emails_use_the_reserved_example_domain():
    assert all(email.endswith("@example.test") for email in seed.seed())


def test_seed_twice_changes_nothing():
    seed.seed()
    first = sorted(User.objects.values_list("id", "email", "role"))
    seed.seed()
    assert sorted(User.objects.values_list("id", "email", "role")) == first


def test_restore_brings_back_a_changed_or_removed_login():
    seed.seed()
    roles = list(Role)
    User.objects.filter(email=seed.demo_email(roles[0])).update(is_active=False, role="nobody")
    if len(roles) > 1:
        # Deleting a user looks for the rows that point to them, in every organisation's tables.
        with unscoped("the test removes a demo login"):
            User.objects.filter(email=seed.demo_email(roles[1])).delete()
    seed.restore()
    assert User.objects.count() == len(roles)
    assert authenticate(email=seed.demo_email(roles[0]), password=seed.DEMO_PASSWORD) is not None


def test_seed_refuses_production(settings):
    settings.ENVIRONMENT = "production"
    with pytest.raises(seed.SeedRefused, match="production"):
        seed.seed()
    assert User.objects.count() == 0


def test_the_command_line_says_why_it_refused(settings, capsys):
    settings.ENVIRONMENT = "production"
    assert seed.main() == 1
    assert "production" in capsys.readouterr().err
