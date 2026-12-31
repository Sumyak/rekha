---
name: add-module
description: "Use when creating a new module (a Django app with its own tables and one public api.py)."
---

# Add a module

1. **Where it sits.** Modules sit in layers (`architecture/layers.toml`): a module imports only from layers below it. Pick the layer by who calls it. If two modules need each other, you have one module or a missing lower one.
2. **Scaffold:** `make new-module NAME=<name>`, with `ABOVE=<module>` to place it in the layer above another. Two made with the same `ABOVE` are stacked; the scaffold says which row to write when neither may call the other. It writes the module and its spec page `docs/spec/<name>.md`; fill in the page.
3. **Critical?** Where a mistake in it is costly (one of the owner's nevers names it, for example), add `CRITICAL=1`: its rules then live in pure `<feature>/logic.py` files, and every one is tested through each way in. The same command makes an existing module critical. It needs `rekha` on PATH, and changes nothing when something is missing.
4. **Routes** are closed by default. Narrow each with `require_screen(id)` or `require_role(...)` from `modules.accounts.api`, and test that a role it isn't for gets 403. A route is open to anyone only by the owner's decision (`docs/decisions/README.md`).
5. **Models.** Where the repo scopes data by organisation (the organisation rule in `docs/rules.md`, if this repo has one):
   - A key from a scoped model to a table every organisation shares (users, the organisation itself) is hidden: `related_name="+"`.
   - An upsert names `organisation` in `unique_fields`.
   - Finish the work inside `scoped(org)` and never `yield` there.
   - Fixtures and `loaddata` need `unscoped("why")`.
   - Deleting a user or an organisation needs a scope.
6. **The first feature:** `make new-feature MODULE=<name> NAME=<feature>` (`ENDPOINT=no` when nothing calls it over HTTP). A route takes its search parameters as one schema: `filters: Query[OrderFilters]`.
