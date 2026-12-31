"""Place order: the shapes of requests and answers.

They become the generated frontend client.
"""

from ninja import Schema


class LineIn(Schema):
    product: str
    quantity: int
    unit_cents: int


class OrderIn(Schema):
    customer_id: int
    slot_id: int | None = None
    lines: list[LineIn]


class OrderOut(Schema):
    id: int
    status: str
    total_cents: int
    slot_id: int | None
    payment_ref: str


class Problem(Schema):
    detail: str
