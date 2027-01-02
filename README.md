# Rekha

**Rekha interviews you, then sets up your repo so coding agents can build in it safely.** The rules are written down, checks enforce them, and agents must show proof their work runs.

The name comes from *Lakshman Rekha*, the line you don't cross.

> **Status: version 0, built and still being tried out.** `/rekha:init` works end to end for two stacks: a back end in Django or in Node and TypeScript, both with React. Some things in the [spec](docs/spec/README.md) are not built yet (see the end of this page).

## What it does today

- **Asks about your product:** what it is, who uses it, what a mistake costs, and what must *never* happen. You read a one-page playback and confirm it.
- **Turns each answer into enforcement:** every "never" becomes a rule with a check, and a planted violation proves the check catches it. What is at stake (people's data, money, a module where a mistake is costly) adds more; you never pick a risk level.
- **Writes the repo:** a Django + React or a Node + React setup, one page of facts and rules for agents, a small guard for what can't be undone, CI workflows, and commands that check the work. Every finished change is read by one fresh reviewer.
- **Works in the cloud too:** in Claude Code's cloud sessions the repo sets itself up with one command, and an agent's push to `main` is refused there as well.
- **Works with other agent programs:** Codex, Cursor and Gemini CLI get the same pages, skills and guard, once you trust the folder in them (Codex also asks you to trust the guard itself).
- **Keeps agents contained:** a change that skips a test, edits Rekha's own files or breaks one of your rules doesn't pass the checks. Changing or deleting stored data, new spending and messages to real people wait for your yes.
- **Lets you change your mind:** `/rekha:change` shows what a changed answer does ("we will take payments after all"), then writes it on a branch after your yes and lists the work that is left.
- **Keeps up with itself:** `/rekha:upgrade` brings a repo an older Rekha set up to the one you have now, in one pull request, with your own changes kept.
- **Scores a repo it didn't set up:** `/rekha:health` in an existing repo gives a read-only readiness level (1 to 3), what is missing worst first with one fix each, and what it couldn't check there (for a stack with no Rekha pack, such as Rails: its lint, types and tests). It changes nothing and runs nothing of the repo.
- **Sets up an app that already exists:** `/rekha:adopt` reads what is there, asks only what the code can't say, and adds the facts page, your decisions, the guard and a check of what each change adds, in one pull request that touches no product code. It works with any language; your app keeps its own commands, tests and layout, and what is in it today is never reported.

Rekha is a Claude Code plugin. It's free and MIT-licensed; the agents use your own Claude plan.

## Install it and start

You need:

- [Claude Code](https://claude.com/claude-code), [git](https://git-scm.com/downloads) and [uv](https://docs.astral.sh/uv/)
- your name and email set in git, once: `git config --global user.name "Your Name"` and `git config --global user.email "you@example.com"`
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

### Without a computer: in Claude's cloud

New: adding Rekha there works, and the whole setup has not yet been done by an owner. Nothing to install; you need a paid Claude plan and a GitHub account connected to it.

1. **Turn Rekha on for your account,** once: on [claude.ai/customize/plugins](https://claude.ai/customize/plugins) click **Add**, then **Add marketplace**, then **Add from a repository**, give this page's address, and add `rekha` from it. Chats and sessions that were open before may not know it: start a new one.
2. **Make an empty private repo** on [GitHub](https://github.com/new), named after your product, with nothing ticked.
3. **Start a cloud session on it** at [claude.ai/code](https://claude.ai/code) (the `</>` switch beside the chats, not an ordinary chat), choose that repo, and type `/rekha:init`. If you start in a chat, or on no repo, it offers to make the repo for you, where it can. Answer in one sitting: until the setup is on GitHub, a session that ends takes your answers with it.

You can build and merge from there. To see the app running, use a computer for now.

## Not built yet

- Parts of the nightly run. On GitHub, every check runs every night and `make health` every Monday, and what isn't right becomes a GitHub issue. Without GitHub, or where its checks don't run, your own computer runs the same once you type `make nightly-on` in a terminal (macOS and Linux; on Windows it says how to set it up by hand); until then nothing runs at night. On a computer, `make health` says when the last night run is more than two days old; nothing on GitHub notices when the nightly run itself stops, and nothing cleans up.
- A way to merge finished work with no GitHub repository at all: there each piece of work stays on its own branch. With a free GitHub account whose automatic checks don't run, `make merge PR=<n>` checks and merges it on your own computer.
- New repos on stacks other than Django + React and Node + React, and more than one question set per stage.

## Read more

- [The spec](docs/spec/README.md), one section per topic
- [Decisions](docs/decisions.md), with the owner's words
- [Research and sources](docs/research/)
