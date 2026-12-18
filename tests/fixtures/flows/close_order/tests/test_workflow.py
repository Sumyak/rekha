"""Close order: the flow's tests (kind 1, one transaction), filled in."""

from collections.abc import Iterator
from typing import Any

import pytest
from django.test import Client

from modules.accounts.api import Organisation, Role, create_user
from modules.billing import api as billing
from modules.core.api import scoped
from modules.orders.close_order import workflow

pytestmark = pytest.mark.django_db

STEPS = [(billing, "charge"), (billing, "fee")]
NAMES = ["billing.charge", "billing.fee"]


@pytest.fixture(autouse=True)
def organisation() -> Iterator[Organisation]:
    shop = Organisation.objects.create(name="Test organisation")
    with scoped(shop):
        yield shop


class StepFailed(Exception):
    """Raised in place of one step."""


def arguments() -> dict[str, Any]:
    return {"order_id": 7}


def saved() -> Any:
    return billing.charges()


def test_the_whole_flow_through_its_endpoint(organisation):
    client = Client()
    client.force_login(create_user("staff@example.test", Role.STAFF, organisation=organisation))
    answer = client.post("/api/orders/close_order/7")
    assert answer.status_code == 200 and answer.json() == {"closed": True}
    assert saved() == [(7, "charge"), (7, "fee")]


@pytest.mark.parametrize(("api", "function"), STEPS, ids=NAMES)
def test_a_step_that_fails_leaves_nothing_saved(api, function, monkeypatch):
    given = arguments()
    before = saved()

    def fail(*args: Any, **kwargs: Any) -> None:
        raise StepFailed(function)

    monkeypatch.setattr(api, function, fail)
    with pytest.raises(StepFailed):
        workflow.close_order(**given)
    assert saved() == before
