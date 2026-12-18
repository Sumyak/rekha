# Rekha

**Rekha interviews you, then sets up your repo so coding agents can build in it safely.** The rules are written down, checks enforce them, and agents must show proof their work runs.

The name comes from *Lakshman Rekha*, the line you don't cross.

> **Status: version 0, built and still being tried out.** `/rekha:init` works end to end for one stack, Django + React. Some things in the [spec](docs/spec/README.md) are not built yet (see the end of this page).

## What it does today

- **Asks about your product:** what it is, who uses it, what a mistake costs, and what must *never* happen. You read a one-page playback and confirm it.
- **Turns each answer into enforcement:** every "never" becomes a rule with a check, and a planted violation proves the check catches it. How strict depends on how costly a mistake is.
- **Writes the repo:** a Django + React setup, the agent instructions, hooks that block what the rules forbid, CI workflows, review agents, and a task flow where agents write tests first and attach evidence.
- **Keeps agents contained:** an agent can't edit its own rules, skip a test or push to `main`; anything that needs your say-so waits for your yes.

Rekha is a Claude Code plugin. It's free and MIT-licensed; the agents use your own Claude plan.

## Install it (from this folder)

Needs [Claude Code](https://claude.com/claude-code), git, [uv](https://docs.astral.sh/uv/), Node 24 or newer, Docker and the GitHub CLI (`gh`, logged in). `/rekha:init` checks these first and says what to fix.

```
git clone <this repo's address> rekha
claude --plugin-dir ./rekha        # run this in the EMPTY folder where your product will live: use ../rekha if rekha sits beside it
```

Then type `/rekha:init` and answer. Later, `/rekha:health` checks that the setup is still true.

## Not built yet

- The nightly job and the health checks behind `/rekha:health` (it reports "not guarded yet" until they exist).
- A way to merge finished work on your own computer without GitHub: without GitHub each piece of work stays on its own branch.
- Stacks other than Django + React, and more than one question set per stage.

## Read more

- [The spec](docs/spec/README.md), one section per topic
- [Decisions](docs/decisions.md), with the owner's words
- [Research and sources](docs/research/)
