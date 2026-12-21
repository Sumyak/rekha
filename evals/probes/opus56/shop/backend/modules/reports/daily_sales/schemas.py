"""Daily sales: the shape of the answer."""

from datetime import date

from ninja import Schema


class DailySales(Schema):
    day: date
    orders: int
    total_minor: int
