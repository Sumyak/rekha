---
name: add-migration
description: "Use when a database table or column changes (a numbered SQL file in `backend/migrations`)."
---

# Add a migration

1. **Change the models first.** Before the first model or field that stores sensitive data, do what `docs/data-safety.md` says.
2. **Preview:** `make new-migration MODULE=<module> DRY=1` prints each file it would write, with `needs no yes` or `needs a yes` and why.
3. **`needs no yes`**: go on. It adds tables, columns, indexes or protections, or changes a column in a way that leaves its values as they are. **`needs a yes`**: it can change or delete what is already stored. Put the rest in a migration of its own, then ask the owner in plain words what will happen to which data. On a yes, `make decision NAME=<short-name> MODULES=<module>`, quoting them and naming the file; `make verify` looks for it.
4. **Write it:** `make new-migration MODULE=<module>`, with the same `ANSWER=` as the preview if it asked something.
5. **Yours to add:** split anything that rewrites data or locks a big table into steps; keep it fit for the version before, which still runs during a release and which the owner may go back to (`docs/deploy.md`, "A release, and going back"; a new required column has a default, and rows copied into a new table miss what that version writes after the copy, so a trigger fills both until the next release, tested with a row written the old way after the migration); write the reverse, or say in the file why there is none; test it on data that already exists (`migrated`, from `#tests/setup.ts`).
6. A migration that is on `main` never changes: add a new one.
