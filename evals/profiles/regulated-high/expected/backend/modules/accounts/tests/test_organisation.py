import pytest
from django.db.models import ProtectedError

from modules.accounts.api import Organisation, Role, create_user
from modules.accounts.models import User
from modules.core.api import scoped

pytestmark = pytest.mark.django_db


def test_a_user_belongs_to_one_organisation():
    org = Organisation.objects.create(name="Shop One")
    user = create_user("a@example.test", next(iter(Role)), password="a-long-test-password", organisation=org)
    assert user.organisation == org
    assert list(User.objects.filter(organisation=org)) == [user]


def test_an_organisation_with_people_cannot_be_deleted():
    org = Organisation.objects.create(name="Shop One")
    create_user("a@example.test", next(iter(Role)), password="a-long-test-password", organisation=org)
    # Deleting an organisation looks for its rows in every scoped table, so it runs in its own scope.
    with scoped(org), pytest.raises(ProtectedError):
        org.delete()
