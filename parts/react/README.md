# The React front end

A part: a pack takes it with `parts = ["react"]`, and gets the app in `frontend/`, its checks, its `make` commands and its versions. A command, a version, a check or a layout key that the pack says itself wins; a file has one writer. The part asks these things of the pack's own side:

- **The API** is described by an OpenAPI file, which the command under `[layout.run] schema` prints. `make api` makes the front end's client from it. An error has a `detail` text.
- **Sign-in** sits under the address `sign_in` in `[layout]`, and the browser holds only cookies:

| Request | Answer |
|---|---|
| `GET /config` | Sets the cookie `csrftoken` |
| `POST /auth/login` with `email` and `password` | 200 and a session cookie (`HttpOnly`); 400 for a wrong pair; 400 with `{ "errors": [{ "code": "too_many_login_attempts" }] }` or 429 when it must wait; 409 when already signed in |
| `GET /auth/session` | 200 when signed in, 401 when not |
| `DELETE /auth/session` | 401: signed out |

- **Every request that changes something** carries the cookie's value in the header `X-CSRFToken`, and the server refuses one without it.
- **The roles.** `make api` writes the screens each role may see to `role_screens.json` in the pack's `accounts` module, and the server enforces the same map. `tools/checks/server_roles.py`, which the pack brings, tells the screen map's check what the server knows.
- **The demo data** has one login for each role, for `make dev` and the browser tests.
