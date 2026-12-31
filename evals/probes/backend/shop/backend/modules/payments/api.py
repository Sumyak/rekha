"""The payments module's public functions.

The only file other modules import from `payments`.
"""

from modules.accounts.api import Organisation

__all__ = ["start_payment"]


def start_payment(organisation: Organisation, amount_cents: int) -> str:
    """Record a payment that is still to come, and return its reference."""
    from modules.payments.start_payment.service import start

    return start(organisation, amount_cents)
