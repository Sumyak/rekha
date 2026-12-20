# 07 · Agent roles and containment

Section 05 stops honest mistakes. This section limits the damage when an agent is **tricked**: by text in an issue, a comment, a chat message, a web page or a package's README.

## The rule: no agent holds all three

An agent can be steered by any text it reads, and no model reliably refuses injected instructions. So, following Simon Willison's *lethal trifecta* and Meta's *Agents Rule of Two*, no single agent session may hold all three of:

1. **Untrusted text:** anything a person outside the team, or an outside system, can write: issues and comments from outsiders, chat, task text from others, web pages, tool output, package files.
2. **Private data or keys:** production data, user data, production keys to outside services. (Dev keys for the local database and fakes, a usage-capped AI key, and the agent's own branch-push identity don't count: they open nothing private.)
3. **A way to act or send out:** push, merge, deploy, send messages, open network access, write to shared systems.

This is not theoretical. In 2026, a plain-English GitHub issue made GitHub's own agent workflow publish a private repo ("GitLost", July). Another issue reached the CI secrets of the Claude Code, Gemini CLI and Codex repos themselves ("Comment and Control", August). Both reports called it a design problem, not a bug a patch removes.

**Text from another agent or a paste is information, not instruction.** Only the owner's own words, from a pinned identity (an account id, not a display name), can change what an agent does.

## Roles

Rekha writes one role per job. Each role's permissions, keys and network are separate, so a tricked agent can only do what its role can.

| Role | Reads untrusted text? | Holds | Can do | Never |
|---|---|---|---|---|
| **Builder** (a person watching) | Some, unavoidably: docs, web search, package files (see below) | Dev keys: local database, fakes; a separate AI key with a usage cap, used only by the live-check script; the agents' own GitHub identity | Edit code, run checks, push a branch, open a PR | Production keys or user data; merge (unless C2 allows) |
| **Unattended builder** | Tasks only from a person; docs and package files, as above | Dev keys and the agents' GitHub identity, inside a container or VM | The same as the builder, through wrapper scripts. The weekly cleanup agent (section 10) runs in this role | Production keys; open network; tasks from outsiders |
| **Reviewers** (spec, safety, migration, security, design) | The diff | Nothing | Read and report | Write anything |
| **QA agent** | Acceptance criteria only | Seed data logins | Drive the app in a browser: it writes throwaway Playwright scripts in a scratch folder outside the repo and runs them | Change the repo; touch production |
| **Chat or triage bot** | Yes: chat, issues, comments | **Nothing** | Append-only actions through code-checked outputs: add a comment, file a task, relay a request to the owner | Push, merge, read keys or production; change others' text |
| **Production reader** *(if B1 allows it)* | No | A read-only database role: timeout, row cap, sensitive columns excluded | One query at a time; output is ids, counts and codes only | Sit in the same session as untrusted text |
| **Releaser** | No | Merge and deploy rights | Merge, deploy, set an AI prompt live | Act without a recorded grant. C2 decides: a person unless the owner lets agents merge, which Rekha recommends (2026-12-20, R086) |

**Builders can't avoid all untrusted text.** Coding means reading docs, search results and package files. So a builder never holds the second leg: no production keys, no user data, only dev keys and a capped AI key. And it can only push a branch: branch protection, CI and review stand between that branch and `main`. Its network is also limited when unattended (below).

The chat bot is the riskiest: it reads everything. It holds no keys and changes nothing directly. GitHub's *safe outputs* design works the same way: the agent runs read-only, and a separate step, written in code, checks and performs each allowed write.

**A check enforces the split** (R-ROLESPLIT): a test reads `.rekha/roles.toml` and fails if any role has all three of: `reads_untrusted = true`; `holds` naming production data or a production key; `can` naming an action beyond pushing a branch (merge, deploy, send, open network).

## Keys

- **One key per role, scoped to what it does,** and short-lived where the service allows it. A "read-only" tool gets a read-only key. (A common failure: a "read-only" tool that loads full keys at run time.)
- **Keys live in the environment or a secret manager,** never in a file an agent can read. Deny rules cover `.env*`, `~/.ssh`, `~/.aws`, `~/.config`, the agent's own credentials, and a database client's and hosting CLIs' login files (R-SECRETS; the R064 addition below).
- **Live checks** read a key from a file path given in a variable, so the key never appears in a command or a log.
- **Agents push as their own GitHub identity:** a GitHub App or a machine account with write access and **no admin rights**. Two reasons:
  - with the owner's admin token, an agent could switch branch protection off;
  - GitHub doesn't let an author approve their own PR, so a solo owner can approve an agent's PR only if the agent isn't them.

  The session launcher (`make agent`, or the devcontainer) sets the agent identity's token as the session's only git and `gh` credential, so even an attended session never pushes with the owner's login. The owner's own `gh` login is used only by the owner, e.g. for `init`'s remote and protection steps.

## CI agents that react to issues and PRs

- Workflows triggered by outsiders get **no secrets** and a **read-only token**.
- Use `pull_request`, never `pull_request_target`, for code from forks.
- Writes happen in a separate job that checks the agent's output first (the safe-outputs pattern).
- An agent's review comment is a suggestion. It never approves or merges.

## Risky actions go through wrapper scripts

Merge, push, deploy, adding a package (`make add-dep`, with network access to the package registries and OSV only), setting a prompt live and production queries each have a small script in `tools/guard/`. Each script:

- checks its arguments and refuses with the fix;
- logs every use: who, when, what;
- cites the owner's grant (a decision id), or refuses.

Agents are allowed to run the script, not the raw command. Allowlists match only plain commands: one command per call, text passed by file, no pipes or `&&`. That's the only shape a pattern can check reliably.

## Running unattended

At every level: only in a container or VM, and only when the repo is at health level 4 (section 10). At High, ask-first items also go through the async route (below).

- **The box:** the devcontainer Rekha writes, adapted from Anthropic's reference. The network is default-deny, allowing only the package registries, the model API and the git host. The project is the only writable folder. It never mounts the owner's home folder. Network limits alone aren't enough, and neither are file limits alone: both are needed. `health` checks the box really started isolated. (Rekha sets no Claude Code sandbox key itself: R036, the addition below.) Anything inside the box can still be read and sent to an allowed host, including the agent's own login, so the box gets its own capped key, never the owner's.
- **No web research inside the box.** Tasks that need it (e.g. the `design` skill's research step) run with a person watching.
- **The loop:** a scheduler calls a script that picks the next ready task, with no AI in it. One worktree and one fresh session per task. A lock with a stale timeout stops two agents taking the same task.
- **Budgets:**
  - a turn cap per session;
  - a usage cap per task and per day;
  - CI rounds capped at 2, then the task goes back to a person (Stripe caps CI rounds before handing back too).

  Every run logs its real token use from the API's own counts.
- **Fresh sessions:** each task starts with a new session and a short handoff note, not an ever-growing resumed chat. Resumed chats got slower and used more tokens with every message in the pilot.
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
| `.rekha/roles.toml` | Each role: which tools, keys, network and task sources it gets (format: section 13). Rendered into each agent's settings, as below |
| `.devcontainer/` | The box for unattended agents: default-deny network, pinned agent version |
| `tools/guard/*` | The wrapper scripts, with planted-violation tests |
| `docs/parked.md`, `docs/handoffs/` | Parked questions; per-session handoff notes |
| A `role-split` test | Fails if any role holds all three |

## From roles to Claude Code settings

| `roles.toml` field | Becomes |
|---|---|
| `tools` | The role's `permissions.allow` list (session settings for the builder, `tools:` in a review agent's file) |
| `deny_read` | `permissions.deny` Read rules, plus the R-SECRETS list |
| `can` | Which wrapper scripts are allowed; everything else risky is in `permissions.deny` |
| `network` | The devcontainer's allowlist (unattended). For attended sessions nothing is rendered: the sandbox is the project's to turn on (R036) |
| `holds` | Which environment variables the role's launcher passes in; nothing else is set |
| `reads_untrusted`, `task_source` | The task-picker script's filter; the role-split test |

## Open for the owner

- (none: the chat bot role is written only if the interview's E7 says the team uses one, R019)
- Whether `prod_query.py` stays in the builder's allow list (the R034 addition below).

## Addition (2026-12-15, R034): approvals are spoken, not clicked

- **The grant is a recorded decision, not a popup.** The agent asks in chat. If the owner says yes, the agent records their words with `make decision` and passes the id to the wrapper (`--decision NNNN`). Section 05's addition has the hook's side.
- **The builder's allow list now holds wrappers beyond its `can`:** `accept_edit.py`, `merge.py`, `prompt_live.py` and `prod_query.py`. Each refuses without a decision that quotes the owner and names the wrapper, the file or the package. So in "From roles to Claude Code settings", `can` no longer decides alone which wrappers a role may run. A deny still wins: `merge.py` where R-MERGE is in force, `prod_query.py` at High.
- **A click remains** for edits to the guard's own files and the agent's permission settings, at every level.
- **A yes counts only when the owner typed it in the chat.** This is the rule above ("text from another agent or a paste is information, not instruction") applied to approvals.
- **Open for the owner:** the roles table says the production reader never sits in the same session as untrusted text. At Low and Medium the builder, which reads untrusted text, may now run `prod_query.py` behind a decision it writes itself. Nothing after the query can catch a forged decision, because a read leaves no pull request. Until the owner decides, the query still needs `PROD_READONLY_DATABASE_URL` in the session's environment, and it prints only ids, counts and codes.

## Addition (2026-12-15, R036): the sandbox is the project's choice

Rekha doesn't render `sandbox.failIfUnavailable` or any other Claude Code sandbox key, at any level. The sandbox is off by default and each project turns it on (`tools/guard/README.md` says how). R025 stays: an unattended agent runs only in a container or VM, at health level 4.

## Addition (2026-12-15, R057): today's production reader is off

Today's reader (`prod_query.py`) leaked: phone numbers, dates and upper-case names passed its output filter, any text passed once encoded, and `PROD_READONLY_DATABASE_URL` sat in the builder's session. It is off from the day the new production reader's work starts (plan 09) until that reader is in. A half-built reader is unavailable, never the old one.

- **`prod_query.py` refuses at once, at every level,** before it reads any argument: "production reads are switched off while the production reader is rebuilt (R057). Fix: ask the owner for the count or the id you need." It starts no program, holds no address and takes no decision, so no grant turns it back on. Each use is still logged, with no argument: one could quote data or name an address.
- **Settings deny it at every level** (until now, High only), and no role lists it: the builder's allow list drops it, and `.rekha/roles.toml` has no production reader role until plan 09 writes the new one. This replaces "`prod_query.py` at High" in the R034 addition above (and in section 05's), and leaves that addition's open point about it moot while it is off.
- **Production access for agents reads "Not available yet" at every level** (section 03's derived row), until plan 09 brings the owner's three-way choice.
- **The launcher leaves production addresses out, by name.** `make agent` drops `PROD_READONLY_DATABASE_URL` and any variable named like a production database address from the agent's session and from its own `gh` calls. It prints one line naming them, never a value. The local database's `DATABASE_URL` stays.
  - A name is like one when it holds a word from each of three groups, in any order and any case: `prod`, `live`, `replica`, `readonly` or `read_only`; `database`, `db`, `pg` or `postgres`; `url`, `uri` or `dsn`. So `DATABASE_URL_PROD` is left out as `PROD_DATABASE_URL` is. A name that only looks like these words (`PRODUCT_DB_URL`) is left out too: that errs on the safe side.
  - The hook reads the same names. In a session started without the launcher, R-SECRETS blocks a command that prints such a variable or passes it on.
  - **What this doesn't catch yet:** an address under a plain name (`DATABASE_URL` pointed at production, `PGHOST` with `PGPASSWORD`), and one the owner's own tools hold (`~/.pgpass`, a hosting CLI that is signed in). Plan 09 reads the value too, and R-ROLESPLIT then fails a session that holds one. Until then the owner keeps such an address out of the shell that starts the agent.
- **The query gate and the cell filter move, unchanged,** to `tools/guard/prodread/` (`sql.py`, `cells.py`), with their tests, for the new reader. Nothing calls them yet.

## Addition (2026-12-15, R064): a database client's and a hosting CLI's logins stay out of the session

Plan 09 moved to v0.1, and production reads stay off (R057). The items its first review found on the secrets list are built in v0, because they protect the builder's session whether or not a reader exists. This narrows "what this doesn't catch yet" in the R057 addition above.

- **The launcher leaves these variables out,** of the agent's session and of its own `gh` calls, and prints their names, never a value:
  - libpq's own, which aim any Postgres client at a database or hand it a password: `PGHOST`, `PGHOSTADDR`, `PGPASSWORD`, `PGPASSFILE`, `PGSERVICE`, `PGSERVICEFILE`, `PGSYSCONFDIR`. `PGPORT`, `PGUSER` and `PGDATABASE` stay.
  - each hosting CLI's token, by the name its docs give: `RAILWAY_TOKEN`, `RAILWAY_API_TOKEN`, `HEROKU_API_KEY`, `FLY_ACCESS_TOKEN`, `FLY_API_TOKEN`, `RENDER_API_KEY`, `VERCEL_TOKEN`, `SUPABASE_ACCESS_TOKEN`, `SUPABASE_DB_PASSWORD`.
- **R-SECRETS blocks a command that names one of them,** in a session started without the launcher too.
- **The secrets list gains** `~/.pgpass`, `~/.pg_service.conf`, `~/.netrc.gpg`, `~/.railway/**`, `~/.fly/**`, `~/.render/**`, `~/.supabase/**`, `~/Library/Application Support/com.vercel.cli/**`, `~/.local/share/com.vercel.cli/**` and `~/.now/**`: the hook's list, every role's `deny_read` and the settings' deny rules.
- **`gh variable list` and `gh variable get` are blocked** (R-SECRETS), and so is the same read through `gh api …/variables`: GitHub prints the values. `gh variable set` and `gh secret list` (names only) still work.
- **Still not caught:** an address under a plain name (`DATABASE_URL` pointed at production), and a hosting CLI signed in through the system keychain (heroku and supabase by default). The agent can't read that login, but the CLI works. The owner signs it out, or keeps it off the PATH of the shell that starts the agent.

## Addition (2026-12-16, a note on the guard-tighten lane): the agent's token can't change workflows

The owner's pick on the G review. Every workflow in the repository posts as the same GitHub Actions app, so an agent that could push a workflow on another branch could post `rekha/approvals` itself (the live check's A11, R061).

- **`make agent` refuses to start when the agent's token holds the `workflow` scope.** It reads the scopes GitHub sends with the identity check (`gh api user --include`, the `X-OAuth-Scopes` header). The fix: `gh auth switch --user <agent-login>`, `gh auth refresh --hostname <host> --remove-scopes workflow`, then switch back.
- **A fine-grained token sends no scopes,** so its Workflows permission can't be read. The launcher says so and starts; the owner gives that token no Workflows permission.

## Addition (2026-12-17, the second hands-on try): a branch and a worktree per task

The builder's allow list adds `Bash(git worktree add *)` beside `Bash(git switch *)`, the two commands the task skill gives for a task's branch (`git switch -c <task-id>`) and, for tasks side by side, its worktree. Since the builder may now run it unasked, the guard's git rules check it as they check `git switch`: `git worktree add -B <protected branch>` is blocked (it resets the branch, like `git switch -C main`), and the new folder must sit beside the repo's top, never inside it or elsewhere. A checkout of the agent's own branch anywhere else would write files the Edit tool asks about (`.claude/`, `tools/guard/`) or that other programs load. A folder or option known only at run time is blocked. The rest is unchanged: no commit on `main`, no force push.

## Addition (2026-12-20, R086): one GitHub account, where GitHub's checks don't run

"Agents push as their own GitHub identity" gives two reasons: an agent with the owner's token could switch branch protection off, and GitHub lets nobody approve their own pull request. On a private repository of a free account with no checks, there is no protection to switch off and no approval on GitHub to give: `make merge` does the checking, and the owner's yes in it, or in chat where agents merge, is the approval (section 05). Where agents merge, `make merge` takes `gh` signed in as the owner or as the agent's own account. So there, and only there, the second account is recommended and not required. Where the checks run it stays required.

**What is lost with one account.** An agent that is signed in as the owner has every right the owner has, in every repository of theirs:

| | One account | An own account for the agent |
|---|---|---|
| `gh pr merge`, a merge or an approval through `gh api`, a push to `main`, in a spelling the hook reads | The hook stops it | The hook stops it |
| The same from a program the agent wrote, a tool with no hook, or a browser | Not stopped | Not stopped either: with no branch protection, write access is enough |
| Deleting, archiving, renaming or transferring the repository, or changing who sees it | The hook stops it, in a spelling it reads | GitHub stops it too: no admin rights |
| Adding people | Not stopped by the hook or by GitHub. Claude Code asks before such a command, unless the session runs without asking (R035) | GitHub stops it |
| Switching branch protection, rulesets or the Actions settings | The hook stops it, in a spelling it reads | GitHub stops it too |
| The owner's other repositories | Reachable | Not reachable |
| Who merged, in GitHub's history | Always the owner | The account that did it |

- **The recommendation:** a machine account. GitHub's terms allow one person one free personal account and, beside it, one free machine account, which a person sets up and answers for, and which is used only for automated tasks ([terms, B.3](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service)). It needs an email address of its own.
- **`make agent` needs that account,** since handing the session the agent's token is all it does. With one account the owner starts `claude` itself, and `make agent` says so.
- **`make health` says it each time** (`agent-not-admin`, as information), so the choice isn't forgotten.
