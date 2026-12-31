"""Cancel order: the shapes of requests and answers.

They become the generated frontend client.
"""

from ninja import Schema


class CancelledOut(Schema):
    id: int
    status: str


class CancelProblem(Schema):
    detail: str
