# The Cursor adapter

Cursor has been called Grok Build since 30 November 2026: the desktop app and its cloud agents, and a terminal program, `grok`. Seen on 1 January 2027 ([what was tried](../../docs/research/other-agents.md)).

| What | How it gets it |
|---|---|
| The pages | It reads `AGENTS.md`; the terminal program `CLAUDE.md` too, with what that brings in |
| The guard, in the app and its cloud | `.cursor/hooks.json` runs `.claude/guard/guard.py` before its shell, reads, edits, deletions and searches |
| The guard, in `grok` | `.claude/settings.json`, which it reads as its own. It leaves `.cursor/hooks.json` alone unless the person turns that on, and `grok inspect` lists that |
| The skills | `.claude/skills`, or `.agents/skills`, a link to the same folder: each skill shows once |
| Permissions | `grok` keeps to the deny rules of `.claude/settings.json`. Otherwise the person's own settings |

**To switch it on:** trust the folder when it asks; in `grok`, `/hooks-trust`, or `--trust` in a script.

**What it can't do**

- In a folder that isn't trusted there is no guard.
- A cloud agent's first look around, before it may change anything, runs no hooks.
- What it types into a program that already runs isn't seen: the app passes on only how long the text is.
- `grok` has other sets of tools, chosen in `~/.grok/config.toml`. The guard knows those of 1 January 2027 (the `cursor` and `codex` sets, and `hashline`); a new one may go unseen.
- In the app the guard runs twice for most calls, since the app reads `.claude/settings.json` as well. Both give the same answer.
