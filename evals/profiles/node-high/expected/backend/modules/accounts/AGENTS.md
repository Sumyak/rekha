# accounts

Users, roles and sign-in: email and password, a session cookie that scripts can't read, and a token on every change. No public sign-up: people are made with `createUser`, in the seed data or by who runs the product. No tokens are ever kept in the browser.

- Before changing `accounts`: `make context MODULE=accounts`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `#modules/accounts/api.ts`. Every route is closed: with no `config` it needs a signed-in user with one of the roles. Narrow it with `config: requireScreen("<screen id>")` or `requireRole("<role>")`: 401 without a session, 403 for the wrong role. `currentUser(request)` is who asks.
- `role_screens.json` (the screens each role sees) is written from `frontend/src/app/nav.ts` by `make api`. Don't edit it by hand.
- The role is a plain text column, checked in `createUser`, so adding a role needs no migration.
- What somebody changes of their own sign-in (a new password, "sign out everywhere") goes in `sessions.ts`, with `signingIn`: sessions belong to a person, and no organisation's scope reaches them.
