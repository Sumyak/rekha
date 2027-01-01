// Fakes of the server for the tests (MSW). Every test starts from these defaults and overrides
// what it needs with `server.use(...)`. A request nobody handled fails the test.
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type { Role } from "../shared/roles";

/** Where the server's sign-in is. */
export const SIGN_IN = "*/_allauth/browser/v1";

export const meResponse = (role: Role, screens: string[] = []) => ({ id: 1, role, screens });

export const handlers = [
  http.get("*/api/health", () => HttpResponse.json({ status: "ok" })),
  http.get("*/api/accounts/me", () =>
    HttpResponse.json({ detail: "Sign in first." }, { status: 401 }),
  ),
  http.get(`${SIGN_IN}/config`, () =>
    HttpResponse.json(
      { status: 200, data: {} },
      { headers: { "Set-Cookie": "csrftoken=first-token; Path=/" } },
    ),
  ),
  http.get(`${SIGN_IN}/auth/session`, () => HttpResponse.json({ status: 401 }, { status: 401 })),
];

export const server = setupServer(...handlers);

/** Sign `role` in for the rest of the test: `/api/accounts/me` now answers with them. */
export function signedInAs(role: Role) {
  server.use(http.get("*/api/accounts/me", () => HttpResponse.json(meResponse(role))));
}
