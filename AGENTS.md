# Rekha: notes for agents working on this repo

Rekha is a Claude Code plugin that interviews a product owner and writes an agent-native repo setup. Right now this repo holds only its spec.

- **Source of truth:** `docs/spec/` (one file per section) and `docs/decisions.md`. Never invent behaviour the spec doesn't state: ask the owner, with a recommendation.
- **Every decision** gets a row in `docs/decisions.md` with the date and the owner's words quoted.
- **Never name** the first or second user's product, company or people (R010), and never copy private code (R006). Use neutral examples.
- **Sources:** every outside claim goes in `docs/research/sources.md` with the section that uses it.
- **Git:** work on a branch, never commit to `main`, never force-push.
