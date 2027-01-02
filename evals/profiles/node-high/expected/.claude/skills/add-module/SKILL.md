---
name: add-module
description: "Use when creating a new module (a folder in backend/modules with its own tables and one public api.ts)."
---

# Add a module

1. **Where it sits.** Modules sit in layers (`architecture/layers.toml`): a module imports only from layers below it. Pick the layer by who calls it. If two modules need each other, you have one module or a missing lower one.
2. **Scaffold:** `make new-module NAME=<name>`, with `ABOVE=<module>` to place it in the layer above another. Two made with the same `ABOVE` are stacked; the scaffold says which row to write when neither may call the other. It writes the module and its spec page `docs/spec/<name>.md`; fill in the page.
3. **Critical?** Where a mistake in it is costly (one of the owner's nevers names it, for example), add `CRITICAL=1`: its rules then live in pure `<feature>/logic.ts` files, and every one is tested through each way in. The same command makes an existing module critical. It needs `rekha` on PATH, and changes nothing when something is missing.
4. **Routes** are closed by default. Narrow each with `requireScreen(id)` or `requireRole(...)` from `#modules/accounts/api.ts`, and test that a role it isn't for gets 403. A route is open to anyone only by the owner's decision (`docs/decisions/README.md`).
5. **Models.** Where the repo scopes data by organisation (the organisation rule in `docs/rules.md`, if this repo has one):
   - A link between two tables of organisations is `sameOrganisation(t, t.customerId, customers)`, never `.references(...)`: Postgres then refuses a link to another organisation's row.
   - A unique key names the organisation first: `unique().on(t.organisationId, t.number)`; so does an upsert's `target`.
   - Inside `unscoped("why", ...)` a new row needs its `organisationId` written out.
   - To work for every organisation in turn (a nightly job): read the ids in `unscoped`, then one `scoped(id, ...)` for each, so one that fails doesn't stop the others.
6. **The first feature:** `make new-feature MODULE=<name> NAME=<feature>` (`ENDPOINT=no` when nothing calls it over HTTP). A route takes its search parameters as one schema: `querystring: OrderFilters`.
