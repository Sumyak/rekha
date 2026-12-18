# accounts

Users, roles and sign-in. Sign-in is django-allauth in headless browser mode: a session cookie plus a CSRF header, email and password only, and no public sign-up (people are made with `create_user`, in the seed data or by an admin). No tokens are ever kept in the browser.

- Before changing `accounts`: `make context MODULE=accounts`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `modules.accounts.api`. Guard a route with `auth=require_role(Role.X)`: it answers 401 without a session and 403 for the wrong role.
- `ROLE_SCREENS` (the screens each role sees) is read from `role_screens.json`, which is written from `frontend/src/app/nav.ts`. Don't edit it by hand.
- The role is a plain text column, checked in `create_user`, so adding a role needs no migration.
