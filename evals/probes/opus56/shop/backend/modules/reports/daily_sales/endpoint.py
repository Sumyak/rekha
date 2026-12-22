"""Daily sales: the HTTP side. Parse the request, call the service, return the answer."""

from datetime import date
from typing import Any

from django.http import HttpRequest
from ninja import Router

from modules.accounts.api import Role, current_user, require_role
from modules.core.api import scoped, today
from modules.reports.daily_sales import service
from modules.reports.daily_sales.schemas import DailySales

router = Router(tags=["reports"])


@router.get("/", auth=require_role(Role.OWNER), response=DailySales, summary="What the shop sold on one day")
def daily_sales(request: HttpRequest, day: date | None = None) -> dict[str, Any]:
    organisation: Any = current_user(request).organisation
    with scoped(organisation):
        return service.report(day or today())
