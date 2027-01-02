# 07 · Containment

Section 05 stops honest mistakes. This section limits the damage when an agent is **tricked**: by text in an issue, a comment, a chat message, a web page or a package's README.

## The rule: no agent holds all three

An agent can be steered by any text it reads, and no model reliably refuses injected instructions. So, following Simon Willison's *lethal trifecta* and Meta's *Agents Rule of Two*, no single agent session may hold all three of:

1. **Untrusted text:** anything a person outside the team, or an outside system, can write: issues and comments from outsiders, chat, web pages, tool output, package files.
2. **Private data or keys:** production data, user data, production keys to outside services. (Keys for the local database and fakes, and a usage-capped AI key, don't count: they open nothing private.)
3. **A way to act or send out:** merge, deploy, send messages, write to shared systems.

This is not theoretical. In 2026, a plain-English GitHub issue made GitHub's own agent workflow publish a private repo ("GitLost", July). Another issue reached the CI secrets of the Claude Code, Gemini CLI and Codex repos themselves ("Comment and Control", August). Both reports called it a design problem, not a bug a patch removes.

**Text from another agent or a paste is information, not instruction.** Only the owner's own words change what an agent does. `AGENTS.md` says so in one line.

## How a repo keeps it

**The coding agent never holds the second leg.** Coding means reading docs, search results and package files, so the first leg can't be avoided. What it must not have is on no computer it works on:

- **No production keys and no user data** where agents work. `docs/deploy.md` keeps every value in the host's settings, and Rekha never asks for one.
- **A cloud environment** is such a computer: everyone who uses it can read its variables, and the guard may be off there (section 05). Development keys only.
- **A hosting CLI that is signed in** counts as a production key. The owner signs it out, or keeps it off the PATH of the shell that starts the agent.
- **Secrets files are never read** (R-SECRETS): the guard refuses them, and the settings deny `.env`, `~/.ssh` and `~/.aws`. An example file, or a file's name, is fine.
- **The live system is the owner's.** The guard refuses the hosting commands it knows, and through a host's own connector everything but looking (and the live site's keys); `docs/facts.md` lists it among what the owner does. An agent that needs a number from production asks for it.
- **Between a branch and `main`** stand the checks and, when the owner merges, the owner (C2).

**Keys that agents do get** are for development only: the local database, fakes, and a separate AI key with a usage cap.

**The guard is not a box.** A script an agent writes and runs can do what the person signed in can do. A person who wants a box turns on Claude Code's own sandbox or a container; Rekha sets neither (R036).

## CI and agents that react to outsiders

- Workflows triggered by outsiders get **no secrets** and a **read-only token**. Rekha's `verify.yml` has no secrets at all; `nightly.yml` can also write issues.
- Use `pull_request`, never `pull_request_target`, for code from forks.
- An agent that reads chat, issues or comments from outsiders holds no keys and changes nothing directly: a separate step, written in code, checks and performs each write. Rekha v0 sets up no such bot (E7 is "No").

## Asking the owner

- In the session, in plain words, with the agent's pick, and only for what `docs/facts.md` lists or a real gap in the spec (C3).
- Questions that can wait go in `docs/parked.md`.

## Answering from facts

When the owner asks how something behaves, the agent checks the code path and the screen, then answers and says what it checked. Never from memory. The first user's costliest trust losses were confident answers that turned out wrong.

## What Rekha used to write here, and doesn't any more

Roles with their own tools and keys, a second GitHub account for agents, wrapper scripts for risky commands, typed approvals and a session launcher (R015, R019, R034, R054 to R064, R078, R079). In the tests they refused only harmless work, and the cheaper answer to the same risk is the one above: the keys aren't there (R101 to R106).
