# Rekha

**Rekha interviews you, then sets up your repo so coding agents can build in it safely.** The rules are written down, checks enforce them, and agents must show proof their work runs.

The name comes from *Lakshman Rekha*, the line you don't cross.

> **Status: spec only.** Nothing is built yet. The design is in [docs/spec](docs/spec/README.md); v0 is next.

## What it will do

- **Asks about your product:** what it is, who uses it, what a mistake costs, and what must *never* happen.
- **Turns each answer into enforcement:** every "never" becomes a rule with a check and a test that proves the check works. How strict depends on how costly a mistake is.
- **Writes the repo:** a Django + React setup (other stacks later), the agent instructions, hooks, CI, review agents, and a task flow where agents write tests first and attach evidence.
- **Keeps agents contained:** no agent holds untrusted text, private data and a way to act all at once.
- **Keeps the setup true:** a health check and a nightly job catch drift and leftovers.

Rekha is a Claude Code plugin. It's free and MIT-licensed; the agents use your own Claude plan.

## Read more

- [The spec](docs/spec/README.md), one section per topic
- [Decisions](docs/decisions.md), with the owner's words
- [Research and sources](docs/research/)
