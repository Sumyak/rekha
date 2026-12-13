"""Who is signed in. Signing in and out themselves are allauth's browser endpoints under /_allauth/."""

from django.http import HttpRequest
from ninja import Router

from modules.accounts.api import Role, current_user, require_role
from modules.accounts.signin import service
from modules.accounts.signin.schemas import Me

router = Router(tags=["accounts"])


@router.get(
    "/me",
    response=Me,
    auth=require_role(*Role),
    operation_id="get_me",
    summary="The signed-in user, their role and their screens",
)
def me(request: HttpRequest) -> dict[str, object]:
    return service.me(current_user(request))
