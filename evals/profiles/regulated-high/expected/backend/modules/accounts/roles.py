"""The product's roles (interview answer A2) and which screens each one sees.

`ROLE_SCREENS` comes from `role_screens.json`, which is written from the frontend's screen map
(`frontend/src/app/nav.ts`), so the server and the menu share one map. Hiding a menu item is not
protection: `require_role` (in `api.py`) is what keeps a role out.
"""

import json
from enum import StrEnum
from pathlib import Path

ROLE_SCREENS_FILE = Path(__file__).with_name("role_screens.json")


class Role(StrEnum):
    OWNER = "owner"
    STAFF = "staff"
    CUSTOMER = "customer"


def load_role_screens(path: Path = ROLE_SCREENS_FILE) -> dict[Role, list[str]]:
    """Read the screens each role sees. Every role must be named, and no other name may be."""
    data = json.loads(path.read_text(encoding="utf-8"))
    names = {role.value for role in Role}
    if set(data) != names:
        missing, extra = sorted(names - set(data)), sorted(set(data) - names)
        raise ValueError(
            f"{path.name} must name every role and no others (missing: {missing}, unknown: {extra}). "
            "Fix: regenerate it from the screen map."
        )
    out: dict[Role, list[str]] = {}
    for role in Role:
        ids = data[role.value]
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError(f"{path.name}: {role.value} must list each screen id once. Fix: regenerate the file.")
        out[role] = ids
    return out


ROLE_SCREENS = load_role_screens()
