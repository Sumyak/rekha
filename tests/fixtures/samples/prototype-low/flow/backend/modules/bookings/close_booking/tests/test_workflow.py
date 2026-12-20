"""Close booking: the flow's tests (kind 1, one transaction), filled in."""

from typing import Any

import pytest

from modules.billing import api as billing
from modules.bookings.close_booking import workflow

pytestmark = pytest.mark.django_db

STEPS = [(billing, "charge"), (billing, "fee")]
NAMES = ["billing.charge", "billing.fee"]


class StepFailed(Exception):
    """Raised in place of one step."""


def arguments() -> dict[str, Any]:
    return {"booking_id": 7}


def saved() -> Any:
    return billing.charges()


def test_the_whole_flow_through_its_endpoint(client_as):
    answer = client_as("owner").post("/api/bookings/close_booking/7")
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
        workflow.close_booking(**given)
    assert saved() == before
