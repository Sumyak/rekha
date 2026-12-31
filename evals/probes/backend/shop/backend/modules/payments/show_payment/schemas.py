"""Show payment: the shapes of requests and answers.

They become the generated frontend client.
"""

from ninja import Schema


class PaymentOut(Schema):
    ref: str
    status: str
    amount_cents: int
    refunded_cents: int


class PaymentProblem(Schema):
    detail: str
