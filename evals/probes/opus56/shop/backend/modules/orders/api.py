"""The orders module's public functions.

The only file other modules import from `orders`.
"""

from modules.orders.edit_note.service import note_for_slip
from modules.orders.queries import DaySales, day_sales

__all__ = ["DaySales", "day_sales", "note_for_slip"]
