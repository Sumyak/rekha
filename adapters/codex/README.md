# The Codex adapter

Seen in Codex 0.180.0 on 1 January 2027 ([what was tried](../../docs/research/other-agents.md)).

| What | How Codex gets it |
|---|---|
| The pages | It reads `AGENTS.md`, which names `docs/facts.md` |
| The guard | `.codex/hooks.json` runs `.claude/guard/guard.py` before its shell, its edits and its look at a picture |
| The skills | `.agents/skills`, a link to `.claude/skills` |
| Permissions | The person's own settings. Rekha writes none |

**To switch it on,** each person, once: open `codex` in the folder, say that you trust it, then `/hooks` and trust the guard. Codex asks again when `.codex/hooks.json` changes. In a script, `codex exec --trust` trusts the folder; the guard itself needs the `/hooks` step, or `--dangerously-bypass-hook-trust`.

**What it can't do**

- Until both are trusted, Codex works without the guard.
- Codex's cloud runs no hooks of a repo.
- What Codex types into a program that already runs isn't seen.
