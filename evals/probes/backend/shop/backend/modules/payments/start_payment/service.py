"""Start payment: the use case, and the feature's entry point."""

import secrets

from modules.accounts.api import Organisation
from modules.core.api import scoped
from modules.payments.models import Payment


def start(organisation: Organisation, amount_cents: int) -> str:
    """Record a payment that is still to come, and return the reference the provider will use for it."""
    with scoped(organisation):
        return Payment.objects.create(ref=f"pay_{secrets.token_hex(12)}", amount_cents=amount_cents).ref
