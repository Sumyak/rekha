from modules.accounts.models import User
from modules.accounts.roles import ROLE_SCREENS, Role


def me(user: User) -> dict[str, object]:
    role = Role(user.role)
    return {"id": user.pk, "role": role, "screens": ROLE_SCREENS[role]}
