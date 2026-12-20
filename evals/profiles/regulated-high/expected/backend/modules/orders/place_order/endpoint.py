"""Place order: the HTTP side.

Parse the request, call the service, return the answer. No logic here.

Every route here needs a signed-in user (the API's default, in config/api.py). Let in only the roles
whose screens use it: `auth=require_screen("<screen id>")` on the route, or `require_role(Role.X)`,
both from `modules.accounts.api`. The server enforces the screen map; the menu only hides things.
"""

from ninja import Router

router = Router(tags=["orders"])
