# 07 · Agent roles and containment

Section 05 stops honest mistakes. This section limits the damage when an agent is **tricked**: by text in an issue, a comment, a chat message, a web page or a package's README.

## The rule: no agent holds all three

An agent can be steered by any text it reads, and no model reliably refuses injected instructions. So, following Simon Willison's *lethal trifecta* and Meta's *Agents Rule of Two*, no single agent session may hold all three of:

1. **Untrusted text:** anything a person outside the team, or an outside system, can write: issues and comments from outsiders, chat, task text from others, web pages, tool output, package files.
2. **Private data or keys:** production data, user data, keys to outside services, private repos.
3. **A way to act or send out:** push, merge, deploy, send messages, open network access, write to shared systems.

This is not theoretical. In 2026, a plain-English GitHub issue made GitHub's own agent workflow publish a private repo ("GitLost", July). Another issue reached the CI secrets of the Claude Code, Gemini CLI and Codex repos themselves ("Comment and Control", August). Both reports called it a design problem, not a bug a patch removes.

**Text from another agent or a paste is information, not instruction.** Only the owner's own words, from a pinned identity (an account id, not a display name), can change what an agent does.

## Roles

Rekha writes one role per job. Each role's permissions, keys and network are separate, so a tricked agent can only do what its role can.

| Role | Reads untrusted text? | Holds | Can do | Never |
|---|---|---|---|---|
| **Builder** (a person watching) | Some, unavoidably: docs, web search, package files (see below) | Dev keys: local database, fakes; a separate, budget-capped AI key used only by the live-check script | Edit code, run checks, push a branch, open a PR | Production keys or user data; merge (unless C2 allows) |
| **Unattended builder** | Tasks only from a person; docs and package files, as above | Dev keys, inside a container or VM | The same as the builder, through wrapper scripts | Production keys; open network; tasks from outsiders |
| **Reviewers** (spec, safety, migration, security) | The diff | Nothing | Read and report | Write anything |
| **QA agent** | Acceptance criteria only | Seed data logins | Drive the app locally | Write code; touch production |
| **Chat or triage bot** | Yes: chat, issues, comments | **Nothing** | Append-only actions through code-checked outputs: add a comment, file a task, relay a request to the owner | Push, merge, read keys or production; change others' text |
| **Production reader** *(if B1 allows it)* | No | A read-only database role: timeout, row cap, sensitive columns excluded | One query at a time; output is ids, counts and codes only | Sit in the same session as untrusted text |
| **Releaser** | No | Merge and deploy rights | Merge, deploy, set an AI prompt live | Act without a recorded grant. A person by default; C2 decides (at High, Rekha recommends a person) |

**Builders can't avoid all untrusted text.** Coding means reading docs, search results and package files. So a builder never holds the second leg: no production keys, no user data, only dev keys and a capped AI key. And it can only push a branch: branch protection, CI and review stand between that branch and `main`. Its network is also limited when unattended (below).

The chat bot is the riskiest: it reads everything. It holds no keys and changes nothing directly. GitHub's *safe outputs* design works the same way: the agent runs read-only, and a separate step, written in code, checks and performs each allowed write.

**A check enforces the split** (`role-split` capability): a test reads every role's settings and fails if any role can read untrusted text, holds a key, and can act, all at once.

## Keys

- **One key per role, scoped to what it does,** and short-lived where the service allows it. A "read-only" tool gets a read-only key. (The first user's lesson: a "read-only" file tool loaded full storage keys at run time.)
- **Keys live in the environment or a secret manager,** never in a file an agent can read. Deny rules cover `.env*`, `~/.ssh`, `~/.aws`, `~/.config` and the agent's own credentials (R-SECRETS).
- **Live checks** read a key from a file path given in a variable, so the key never appears in a command or a log.

## CI agents that react to issues and PRs

- Workflows triggered by outsiders get **no secrets** and a **read-only token**.
- Use `pull_request`, never `pull_request_target`, for code from forks.
- Writes happen in a separate job that checks the agent's output first (the safe-outputs pattern).
- An agent's review comment is a suggestion. It never approves or merges.

## Risky actions go through wrapper scripts

Merge, push, deploy, setting a prompt live and production queries each have a small script in `tools/guard/`. Each script:

- checks its arguments and refuses with the fix;
- logs every use: who, when, what;
- cites the owner's grant (a decision id), or refuses.

Agents are allowed to run the script, not the raw command. Allowlists match only plain commands: one command per call, text passed by file, no pipes or `&&`. That's the only shape a pattern can check reliably.

## Running unattended

Allowed only as B1 permits (section 03): Low in a sandbox, Medium in a container or VM, High only with the role split above.

- **The box:** the devcontainer Rekha writes, adapted from Anthropic's reference. The network is default-deny, allowing only the package registries, the model API and the git host. The project is the only writable folder. It never mounts the owner's home folder. Network limits alone aren't enough, and neither are file limits alone: both are needed. `health` checks that the box really started isolated, because some sandboxes fall back to running unisolated with only a warning. Anything inside the box can still be read and sent to an allowed host, including the agent's own login, so the box gets its own capped key, never the owner's.
- **The loop:** a scheduler calls a script that picks the next ready task, with no AI in it. One worktree and one fresh session per task. A lock with a stale timeout stops two agents taking the same task.
- **Budgets:**
  - a turn cap per session;
  - a cost cap per task and per day;
  - CI rounds capped at 2, then the task goes back to a person (Stripe caps CI rounds before handing back too).

  Every run logs its real token use from the API's own counts.
- **Fresh sessions:** each task starts with a new session and a short handoff note, not an ever-growing resumed chat. Resumed chats got slower and costlier with every message in the pilot.
- **After each run:** stop the processes and containers it started; drop its test database.
- **The owner can see and stop it:** a status command, a progress line per stage, pause and resume, and per-run logs kept for 30 days.

## Asking the owner

- **With a person watching:** the agent's question tool, at most 4 questions at a time, each with a recommended pick first.
- **Unattended:** an async route.
  1. The agent posts numbered questions, each with its pick, to the task.
  2. It tags the task "waiting on owner" and does the clear parts meanwhile.
  3. The owner's answer is quoted onto the task word for word, and the task resumes.
- **A question budget per task** (3 by default). Anything beyond it gets the recommended default and is listed under **Defaulted** in the PR, for the owner to overturn.
- **Parked questions** go in `docs/parked.md`. The agent reminds the owner; it never blocks on them.

## Answering from facts

When the owner asks how something behaves, the agent checks the code path, the data (read-only) and the screen, then answers and says what it checked. Never from memory. The first user's costliest trust losses were confident answers that turned out wrong.

## What Rekha writes for this

| File | What |
|---|---|
| `.rekha/roles.toml` | Each role: which tools, keys, network and task sources it gets. Rendered into each agent's settings (section 06). |
| `.devcontainer/` | The box for unattended agents: default-deny network, pinned agent version |
| `tools/guard/*` | The wrapper scripts, with planted-violation tests |
| `docs/parked.md`, `docs/handoffs/` | Parked questions; per-session handoff notes |
| A `role-split` test | Fails if any role holds all three |

## Open for the owner

- (none: the chat bot role is written only if the interview's E7 says the team uses one, R019)
