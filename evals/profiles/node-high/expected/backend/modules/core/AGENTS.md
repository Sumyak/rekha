# core

Shared plumbing every module may use: the clock, the database, the base class for outside services, events, uploaded files, jobs, later actions and the log. It sits at the bottom of the layer map and imports no other module.

- Before changing `core`: `make context MODULE=core`. It prints the spec, the rules (pending ones too), the callers and the tests that apply here.
- Import only from `#modules/core/api.ts`. Each file's first comment says how it is used.
- Every function that reads or writes takes the `db` it is given as its first argument, so it is part of its caller's transaction. Only an endpoint, a job and a test open one; a transaction inside another is refused.
- Ask for the time with `now()` and `today()`; never `new Date()` elsewhere. Tests move the clock with `vi.setSystemTime(...)`. `today()` follows `TIME_ZONE`, which is UTC until it is set: before the first feature that counts by day or month, ask the owner for the product's time zone, and make it the default in `backend/config/env.ts`.
- An adapter needs a real class and a `fake`; `X.build()` gives the fake in tests and local runs, the same one until the test ends.
- Events are synchronous, in the change's own transaction: a failing handler throws to whoever called `notify(db, ...)`. A module's subscribers live in `<module>/handlers.ts`, which every process loads.
- Three kinds of flow. (1) Every step is a local write: one transaction. (2) Something local must happen after the commit, reliably: a later action, `later("<module>.<feature>.<handler>", {}, ...)` in `<module>/<feature>/workflow.ts`, and its `.record(db, key, ids)` inside the change's transaction. (3) A step calls an outside service: the same with `outside: true`; the handler passes its `key` to the adapter as the idempotency key, as it is, and `idempotent: false` says the provider takes none.
- Where somebody sees the result of a later action, the feature must hear when no more tries come, or its row says "waiting" for ever: `gaveUp` in the options, called with the same ids after the last try, `Permanent`, an unclear outcome or a dead worker. Local writes only.
- `make later` lists the actions waiting for a person; `make later RETRY=<id>` (with `CHECKED=1` for `outcome_unknown`, once you checked the provider) or `make later DONE=<id>` settles one.
- An uploaded file has no address: a row links to its id, an endpoint finds the row as this user may, then returns `sendFile(reply, await readFile(db, row.photoId), name)`. A file no row links to is deleted within two days.
- Every log line is masked (emails, phone numbers). Still log ids, never a person's details.
- A table whose rows never change or get deleted gets `select app_append_only('receipts');` in its migration: Postgres then refuses every UPDATE, DELETE and TRUNCATE. A correction is a new row pointing to the old one.
- The files that start with "Written by Rekha", and `db.ts`, `tables.ts`, `files.ts`, `jobs.ts`, `later.ts`, `tasks.ts`: change them only when the owner asked for it.
- Where organisations share the app (the organisation rule in `docs/rules.md`, if this repo has one):
  - Every table outside accounts and core has `organisationId: organisationId()` and `...inOrganisation(t)`. Work in one organisation goes in `scoped(organisationId, async (db) => ...)`, or `inMyOrganisation(request, ...)` in an endpoint; work across them in `unscoped("why", ...)`.
  - While a route answers somebody who is signed in, only their own organisation opens: `unscoped` and another organisation's `scoped` are refused, through any helper. What a cache or a variable keeps from one request to the next isn't held: put the organisation in its key. A page that is meant to read across (a head office's totals) says so in its own route, `config: { ...requireScreen("earnings"), across: true }`, with the owner's decision (`docs/decisions/README.md`) and a test that nobody else gets it. Somebody above the organisations is a user with no organisation: `clientAs(role, null)` in a test.
  - A link from one such table to another is `sameOrganisation(t, t.orderId, orders)`, never `.references(...)`.
