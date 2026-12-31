"""Show payment: the use case, and the feature's entry point."""

from modules.accounts.api import Organisation
from modules.core.api import scoped
from modules.payments.models import Payment


def show(organisation: Organisation, ref: str) -> Payment | None:
    with scoped(organisation):
        return Payment.objects.filter(ref=ref).first()
