"""A shop with one member of staff, and a way to make its orders."""

from collections.abc import Callable
from typing import Any

import pytest
from django.test import Client

from modules.accounts.api import Organisation, Role, create_user
from modules.core.api import scoped
from modules.orders.models import Order


@pytest.fixture
def shop(db: None) -> Organisation:
    return Organisation.objects.create(name="Test shop")


@pytest.fixture
def staff(shop: Organisation) -> Client:
    client = Client()
    client.force_login(create_user("staff@example.test", Role.STAFF, organisation=shop))
    return client


@pytest.fixture
def make_order(shop: Organisation) -> Callable[..., Order]:
    def make(**fields: Any) -> Order:
        with scoped(shop):
            return Order.objects.create(
                **{"customer_name": "A Customer", "customer_phone": "555-0100", "total_minor": 1000, **fields}
            )

    return make
