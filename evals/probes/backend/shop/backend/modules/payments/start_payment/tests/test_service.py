import pytest

from modules.accounts.api import Organisation
from modules.core.api import scoped
from modules.payments.api import start_payment
from modules.payments.models import Payment


@pytest.mark.django_db
def test_a_payment_starts_pending_under_a_reference_of_its_own() -> None:
    shop = Organisation.objects.create(name="Shop")
    first, second = start_payment(shop, 500), start_payment(shop, 500)
    assert first != second
    with scoped(shop):
        assert Payment.objects.get(ref=first).status == "pending"
