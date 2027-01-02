"""`manage.py add_person`: how the first login, and every later one, is made on the live site."""

import io

import pytest
from django.core.management import CommandError, call_command

from modules.accounts.api import Role
from modules.accounts.models import User

pytestmark = pytest.mark.django_db
ROLE = next(iter(Role)).value


def add(*words: str, email: str = "First@Example.test") -> str:
    """Run it, and give the password it printed."""
    out = io.StringIO()
    call_command("add_person", "--email", email, *words, stdout=out)
    return out.getvalue().split()[-1]


def test_the_first_person_can_sign_in():
    password = add("--role", ROLE)
    user = User.objects.get()
    assert user.email == "first@example.test" and user.role == ROLE and user.check_password(password)
    with pytest.raises(CommandError, match="already signs in"):
        add("--role", ROLE)


def test_without_a_role_nobody_is_made():
    with pytest.raises(CommandError, match="Which role"):
        add()
    assert not User.objects.exists()


def test_somebody_who_forgot_theirs_gets_a_new_password():
    with pytest.raises(CommandError, match="Nobody signs in"):
        add("--new-password")
    old = add("--role", ROLE)
    new = add("--new-password")
    user = User.objects.get()
    assert new != old and user.check_password(new) and not user.check_password(old)
    User.objects.update(is_active=False)
    with pytest.raises(CommandError, match="switched off"):
        add("--new-password")


def test_no_email_address_no_login():
    with pytest.raises(CommandError, match="email address"):
        add("--role", ROLE, email="somebody")
    assert not User.objects.exists()
