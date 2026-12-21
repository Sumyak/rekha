# Rekha

**Rekha interviews you, then sets up your repo so coding agents can build in it safely.** The rules are written down, checks enforce them, and agents must show proof their work runs.

The name comes from *Lakshman Rekha*, the line you don't cross.

> **Status: version 0, built and still being tried out.** `/rekha:init` works end to end for one stack, Django + React. Some things in the [spec](docs/spec/README.md) are not built yet (see the end of this page).

## What it does today

- **Asks about your product:** what it is, who uses it, what a mistake costs, and what must *never* happen. You read a one-page playback and confirm it.
- **Turns each answer into enforcement:** every "never" becomes a rule with a check, and a planted violation proves the check catches it. How strict depends on how costly a mistake is.
- **Writes the repo:** a Django + React setup, the agent instructions, hooks that block what the rules forbid, CI workflows, review agents, and a task flow where agents write tests first and attach evidence.
- **Keeps agents contained:** an agent can't edit its own rules, skip a test or push to `main`; anything that needs your say-so waits for your yes.
- **Scores a repo it didn't set up:** `/rekha:health` in an existing repo gives a read-only readiness level (up to 3 of 4), what is missing worst first with one fix each, and what it couldn't check there (for a stack with no Rekha pack, such as Node: its lint, types and tests). It changes nothing and runs nothing of the repo. Setting such a repo up (`/rekha:adopt`) is not built yet.

Rekha is a Claude Code plugin. It's free and MIT-licensed; the agents use your own Claude plan.

## Install it and start

You need:

- [Claude Code](https://claude.com/claude-code), [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/)
- [Node](https://nodejs.org/en/download) 24 or newer
- [Docker](https://docs.docker.com/get-docker/), open and running
- the [GitHub CLI](https://cli.github.com/), logged in with `gh auth login` (you can start without it: the repo then stays on your computer). A free GitHub account is enough: where GitHub's automatic checks don't run (a private repo whose free minutes are used up, or an account whose billing is blocked), your own computer runs them, and one command there checks and merges each piece of work, by itself or after your yes, as you choose

`/rekha:init` checks these first and says what to fix.

**1. Get Rekha,** once, into your home folder. The address is behind the green **Code** button on this page. In a terminal:

```
git clone <the address you copied> ~/rekha
```

**2. Make an empty folder for your product** and start Claude Code there with Rekha loaded. Use your product's name in place of `my-product`:

```
mkdir ~/my-product
cd ~/my-product
claude --plugin-dir ~/rekha
```

**3. Type `/rekha:init`** and answer. It asks about 12 questions, shows you one page to check, and sets up the repo after your yes; that last part takes around 10 minutes. If you stop half way, do the last two lines of step 2 again and type `/rekha:init`: it carries on from your saved answers.

**Afterwards,** open `claude` in that folder. It asks whether you trust the folder, with "No, exit" marked: press the down arrow to "Yes, I trust this folder", then Enter. Then say what to build first. `make dev` in a terminal there starts the app and prints its address. Rekha itself is no longer needed for that.

## Not built yet

- Part of `/rekha:health`. Today it checks that the guards are on, that the repo's own checks pass, and that the documents and packages are still up to date (levels 1 to 3 of 4). It doesn't yet say whether agents can run unattended.
- Parts of the nightly run. On GitHub, every check runs every night and `make health` every Monday, and what isn't right becomes a GitHub issue. Without GitHub, or where its checks don't run, your own computer runs the same once you type `make nightly-on` in a terminal (macOS and Linux; on Windows it says how to set it up by hand); until then nothing runs at night. On a computer, `make health` says when the last night run is more than two days old; nothing on GitHub notices when the nightly run itself stops, and nothing cleans up.
- A way to merge finished work with no GitHub repository at all: there each piece of work stays on its own branch. With a free GitHub account whose automatic checks don't run, `make merge PR=<n>` checks and merges it on your own computer.
- Stacks other than Django + React, and more than one question set per stage. `/rekha:adopt`, which sets up an existing repo from its readiness score.

## Read more

- [The spec](docs/spec/README.md), one section per topic
- [Decisions](docs/decisions.md), with the owner's words
- [Research and sources](docs/research/)
