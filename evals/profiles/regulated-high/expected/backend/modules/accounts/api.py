"""The accounts module's public functions: the only file other modules import from `accounts`."""

from typing import TYPE_CHECKING, Any

from django.db import IntegrityError, transaction
from django.http import HttpRequest
from ninja.errors import HttpError
from ninja.security import SessionAuth

from modules.accounts.models import Organisation
from modules.accounts.roles import ROLE_SCREENS, Role
from modules.core.api import answer_for

if TYPE_CHECKING:
    from modules.accounts.models import User

__all__ = [
    "Organisation",
    "ROLE_SCREENS",
    "Role",
    "create_user",
    "current_user",
    "ensure_user",
    "require_role",
    "require_screen",
]


class RoleAuth(SessionAuth):
    """Ninja authentication: a signed-in user whose role is one of `roles`.

    No session: 401. A session with the wrong role: 403 (not 404, so the mistake is plain). A
    state-changing request must carry the CSRF token, as with every session cookie.

    While the route answers, only the user's own organisation opens. `across=True` lifts that, for a page that is meant
    to read across organisations: the owner decides which (docs/decisions/README.md).
    """

    def __init__(self, roles: frozenset[Role], *, across: bool = False):
        super().__init__()
        self.roles = roles
        self.across = across

    def authenticate(self, request: HttpRequest, key: str | None) -> Any:
        user = super().authenticate(request, key)
        if user is None:
            return None
        if user.role not in self.roles:
            raise HttpError(403, "This role can't do that.")
        answer_for(request, user.organisation_id, across=self.across)
        return user


def require_role(*roles: Role, across: bool = False) -> RoleAuth:
    """Use as `auth=require_role(Role.X, Role.Y)` on a route (or a router)."""
    if not roles:
        raise ValueError("require_role needs at least one role. Fix: name the roles that may use the route.")
    return RoleAuth(frozenset(roles), across=across)


def require_screen(screen_id: str, *, across: bool = False) -> RoleAuth:
    """Use as `auth=require_screen("orders")` on the routes a screen calls: the roles that have the
    screen in the screen map (`ROLE_SCREENS`, written from the frontend's nav.ts) get in, every other
    role gets a 403. The server enforces the same map the menu shows."""
    roles = frozenset(role for role, screens in ROLE_SCREENS.items() if screen_id in screens)
    if not roles:
        raise ValueError(
            f"No role has the screen {screen_id!r}. Fix: use a screen id from frontend/src/app/nav.ts "
            "(`make screens NAME=...` lists them), or add the screen with `make new-screen`."
        )
    return RoleAuth(roles, across=across)


def current_user(request: HttpRequest) -> "User":
    """The signed-in user, or a 401."""
    user = request.user
    if not user.is_authenticated:
        raise HttpError(401, "Sign in first.")
    return user  # type: ignore[return-value]


def create_user(
    email: str,
    role: Role | str,
    password: str | None = None,
    organisation: Organisation | None = None,
) -> "User":
    """Make a user. The role must be one of `Role`. A 409 when somebody signs in with this email already, in any
    organisation: don't look first, since a page sees its own organisation's people only."""
    from modules.accounts.models import User

    try:
        with transaction.atomic():
            return User.objects.create_user(email=email, role=str(role), password=password, organisation=organisation)
    except IntegrityError as error:
        if "(email)" not in str(error):  # the database names the column that was taken
            raise
        raise HttpError(409, "Somebody already signs in with this email.") from error


def ensure_user(
    email: str,
    role: Role | str,
    password: str,
    organisation: Organisation | None = None,
) -> "User":
    """Make the user, or bring the existing one back to this role and password and sign-in allowed.
    Used by the seed data, so running it again changes nothing that was already right."""
    from modules.accounts.models import User

    existing = User.objects.filter(email=email.strip().lower()).first()
    if existing is None:
        return create_user(email, role, password=password, organisation=organisation)
    if str(role) not in {r.value for r in Role}:
        raise ValueError(f"{role!r} isn't one of the roles ({', '.join(r.value for r in Role)}). Fix: use one of them.")
    existing.role = str(role)
    existing.is_active = True
    existing.set_password(password)
    existing.organisation = organisation
    existing.save()
    return existing
