
## The guard

Hooks refuse a few things: reading secrets, commits to `main`, force pushes, weakening a test, editing generated or guard files, a new package without the owner's yes. A refusal says why and what to do instead. Do that; don't look for a way round it.

- `make verify` also runs the owner's rules (`docs/rules.md`). When one fails, its message names the file and the fix.
- `make context MODULE=<module>` prints the rules, decisions, callers and tests that apply to a module.
- `make new-feature`, `make new-job`, `make new-migration` and `make decision` write files in the shape the checks expect.
- The owner's yes to something on the ask-first list is recorded with `make decision`, in their own words.
