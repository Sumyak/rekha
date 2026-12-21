from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import time_machine
from django.conf import settings
from django.test import Client

from modules.accounts.api import Organisation, Role, create_user
from modules.core.api import scoped
from modules.orders.adapters import _FakeTextMessageAdapter
from modules.orders.models import Order

pytestmark = pytest.mark.django_db
ZONE = ZoneInfo(settings.TIME_ZONE)


def person(shop: Any, role: Any) -> Client:
    client = Client()
    client.force_login(create_user(f"h-{role}-{shop.pk}@example.test", role, organisation=shop))
    return client


def order(shop: Any, **fields: Any) -> Any:
    with scoped(shop):
        return Order.objects.create(**{"customer_name": "A", "customer_phone": "+919845012309", "total_minor": 1000, **fields})


def a_shop(name: str = "One") -> Any:
    return Organisation.objects.create(name=name)


