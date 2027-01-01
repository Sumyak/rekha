# The adapter for Gemini CLI and Antigravity

Google has two terminal programs. Since 18 June 2026 Gemini CLI is for companies' licences and paid API keys; personal accounts use Antigravity (`agy`). Checked on 1 January 2027 ([what was tried](../../docs/research/other-agents.md)).

| What | Gemini CLI 0.74.1 | Antigravity (from its documentation, never run) |
|---|---|---|
| The pages | It doesn't look for `AGENTS.md`. `.gemini/settings.json` names `CLAUDE.md`, which brings in `AGENTS.md` and `docs/facts.md` | It reads `AGENTS.md` |
| The guard | `.gemini/settings.json` runs `.claude/guard/guard.py` before its shell, reads, edits and searches | `.agents/hooks.json` runs the same. It takes a no only as an answer (`"decision": "deny"`), so the guard gives it one |
| The skills | `.agents/skills`, a link to `.claude/skills` | The same |
| Permissions | The person's own settings: a repo's policies aren't read | The person's own settings |

**To switch it on:** trust the folder when it asks. In a script, set `GEMINI_CLI_TRUST_WORKSPACE=true`.

**What it can't do**

- In a folder that isn't trusted, Gemini CLI has no guard and no page of rules. `--skip-trust` lets it work like that.
- Antigravity lets a call run when the guard itself fails, and nobody at Rekha has seen it run. `python3 .claude/guard/guard.py --here`, asked of the agent, must be refused: if it answers, the guard is off.
