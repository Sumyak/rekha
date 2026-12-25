---
name: add-migration
description: "Use when a database table or column changes (a Django migration)."
---

# Add a migration

1. **Change the models first.** Before the first model or field that stores sensitive data, do what `docs/data-safety.md` says.
2. **Preview:** `make new-migration MODULE=<module> DRY=1` prints each file it would write, with `add-only` or `needs a yes` and why.
3. **`add-only`** (new tables, columns, indexes or protections) needs no question. **`needs a yes`** changes or deletes what is already stored: put what only adds in a migration of its own, then ask the owner in plain words what will happen to which data. On a yes, `make decision NAME=<short-name> MODULES=<module>`, quoting them and naming the file; `make verify` looks for it.
4. **Write it:** `make new-migration MODULE=<module>`.
5. **Yours to add:** split anything that rewrites data or locks a big table into steps; write the reverse, or say in the file why there is none; test it on data that already exists.
6. A migration that is on `main` never changes: add a new one.
