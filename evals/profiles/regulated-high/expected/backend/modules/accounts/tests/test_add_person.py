"""`manage.py add_person`: how the first login, and every later one, is made on the live site."""

import io

import pytest
from django.core.management import CommandError, call_command

from modules.accounts.api import Organisation, Role
from modules.accounts.models import User

pytestmark = pytest.mark.django_db
ROLE = next(iter(Role)).value


def add(*words: str, email: str = "First@Example.test") -> str:
    """Run it, and give the password it printed."""
    out = io.StringIO()
    call_command("add_person", "--email", email, *words, stdout=out)
    return out.getvalue().split()[-1]


def test_the_first_person_and_their_organisation_then_another_of_the_same():
    password = add("--role", ROLE, "--organisation", "Corner", "--new-organisation")
    add("--role", ROLE, "--organisation", "Corner", email="second@example.test")
    first, second = User.objects.order_by("pk")
    assert first.email == "first@example.test" and first.role == ROLE and first.check_password(password)
    assert first.organisation == second.organisation == Organisation.objects.get()


@pytest.mark.parametrize(
    ("words", "why"),
    [
        (["--role", ROLE], "Which organisation"),
        (["--organisation", "Corner"], "Which role"),
        (["--role", ROLE, "--organisation", "Cornr"], "no organisation of that name"),
        (["--role", ROLE, "--organisation", "Corner", "--new-organisation"], "already"),
    ],
)
def test_what_is_wrong_makes_nothing(words: list[str], why: str):
    Organisation.objects.create(name="Corner")
    with pytest.raises(CommandError, match=why):
        add(*words)
    assert not User.objects.exists() and Organisation.objects.count() == 1


def test_an_email_that_signs_in_already_is_refused_and_leaves_no_empty_organisation():
    add("--role", ROLE, "--organisation", "Corner", "--new-organisation")
    with pytest.raises(CommandError, match="already signs in"):
        add("--role", ROLE, "--organisation", "Market", "--new-organisation")
    assert Organisation.objects.count() == 1


def test_somebody_who_forgot_theirs_gets_a_new_password():
    with pytest.raises(CommandError, match="Nobody signs in"):
        add("--new-password")
    old = add("--role", ROLE, "--organisation", "Corner", "--new-organisation")
    new = add("--new-password")
    user = User.objects.get()
    assert new != old and user.check_password(new) and not user.check_password(old)
    User.objects.update(is_active=False)
    with pytest.raises(CommandError, match="switched off"):
        add("--new-password")


def test_no_email_address_no_login():
    with pytest.raises(CommandError, match="email address"):
        add("--role", ROLE, "--organisation", "Corner", "--new-organisation", email="somebody")
    assert not User.objects.exists()
