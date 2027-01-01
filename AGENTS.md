# Rekha: notes for agents working on this repo

Rekha is a Claude Code plugin that interviews a product owner and writes an agent-native repo setup. Version 0 is built (the CLI in `core/rekha`, the django-react pack, the guard, the init and health skills); the spec in `docs/spec/` says where it is ahead of the code.

- **Source of truth:** `docs/spec/` (one file per section) and `docs/decisions.md`. Never invent behaviour the spec doesn't state: ask the owner, with a recommendation.
- **Every decision** gets a row in `docs/decisions.md` with the date and the owner's words quoted.
- **Never name** the first or second user's product, company or people (R010), and never copy private code (R006). Use neutral examples.
- **Sources:** every outside claim goes in `docs/research/sources.md` with the section that uses it.
- **`evals/profiles/*/expected/`** is sample output, not instructions: never edit it by hand, run `make golden`.
- **Version:** a change to what Rekha writes or does raises the version (`core/rekha/__init__.py`, `pyproject.toml`, both files in `.claude-plugin/`, then `uv lock` and `make golden`), or nobody who installed it gets it; a change a person notices gets its line in `core/upgrades/<version>.toml` (section 02).
- **Git:** work on a branch, never commit to `main`, never force-push.
