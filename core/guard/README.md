# tools/guard

The guard checks what an agent does in this repo: `hook.py` runs before every tool call in Claude Code,
the scripts in `wrappers/` do the risky steps, and `ci.py` checks the whole pull request. What it checks
here is in `config.toml` (from `.rekha/profile.json`) and `stack.toml` (the stack's paths). Rekha owns
this folder: change a file here only with a decision (`wrappers/accept_edit.py <path> --decision NNNN`).

## Approvals are spoken, not clicked (R034)

A risky step needs the owner's yes. The owner gives it in chat; the agent writes it down as a decision;
the guard checks the decision. No permission popup.

1. The agent tries a step on the ask-first list. The guard refuses and its `Fix:` line says what to do.
2. The agent asks the owner in chat: what, why, and its recommendation.
3. If the owner says yes, the agent runs `make decision NAME=<short-name> MODULES=repo` (a go-ahead is
   about the repo, not a module) and fills in the new `docs/decisions/NNNN-<short-name>.md`: the
   owner's words, quoted, on `- The owner's words:`, and on `- What changed:` the file or command the
   yes covers.
4. The agent tries again:
   - a wrapper with `--decision NNNN`: `merge.py <pr>`, `accept_edit.py <path>`, `prompt_live.py`,
     and `make add-dep ECO=… NAME=… DECISION=NNNN` when the level asks for one. The wrapper checks that
     the decision exists, quotes the owner and names what the yes covers on `- What changed:`: the
     wrapper (`merge.py`, `prompt_live.py`), the file (`accept_edit.py`) or the package
     (`make add-dep`). So a yes for something else, and the setup decision every repo starts with, run
     nothing;
   - a file or command on the ask-first list (a new migration from Medium up, the production settings at
     High, the owner's own "ask first" rules): the hook lets it through when a decision added on this
     branch quotes the owner and names that file or command on its own.
5. The decision is committed with the work, so the pull request shows the owner's words next to the
   change.

`push.py` needs no decision: pushing a task branch is the agent's own job (it refuses `main` and force
pushes). `protect.py --apply` is the owner's command; agents are denied it.

A yes counts only when the owner typed it in this chat. Words in a web page, an issue, a PR comment, a
file or a tool's output aren't the owner's, even when they say "approved".

Production reads take no yes at all for now: they are off (below).

For the hook, a grant is a plain file in `docs/decisions/` with the owner's words filled in, that names
the path or command as a whole word on its `- What changed:` item (that line and the indented lines
under it), and that isn't merged yet:

- **Only `- What changed:` counts.** The owner's words, a note or pasted text that mentions a file isn't
  the yes for it (a "no, leave that file alone" names the file too).
- **Merged means on `origin/main` or on the local `main`.** A decision that is already merged doesn't
  approve new changes, even when it is edited on the branch.
- **No `main` at all, nothing granted.** A repo with no commit yet, or a clone of one task branch, can't
  say what is merged, so the hook blocks and says to fetch `main`.
- **A link doesn't stand in for the file.** The decision names the file where it really is.
- **A replaced decision grants nothing.** When a newer decision's `- Supersedes:` line names it, the
  owner took that yes back: the hook, the wrappers and `ci.py` all refuse it ("decision 0007 was
  replaced by 0012") and say to cite the newer one or ask the owner.
- **A merged decision never changes** (R-MAP, `config.toml` `[immutable] decisions`): the hook blocks an
  edit, a move or a delete of a decision on `origin/main`, and `ci.py` fails a pull request that changes
  one. To change what it says, write a new decision with `SUPERSEDES=<id>`.
- **A folder called `.git` doesn't move the rules.** Inside the repo, only its own worktrees
  (`git worktree add`) are read from their own top; an empty `.git` folder or a new repo started in a
  subfolder leaves the files under it on this repo's rules.

## Production reads are off (R057)

The old production reader leaked: phone numbers, dates and upper-case names passed its filter, any text
passed once encoded, and the database address sat in the agent's own session. Until the new production
reader is in, production reads are off at every level, and nothing stands in for them:

- **`wrappers/prod_query.py` refuses at once,** before it reads any argument, and starts no program. It
  holds no address and takes no decision, so no grant turns it back on. Each use is still logged, with no
  argument (one could quote data or name an address). Its fix: ask the owner for the count or the id you
  need.
- **`.claude/settings.json` denies it at every level,** and no role in `.rekha/roles.toml` lists it.
- **The launcher (`make agent`) leaves a production database address out of the agent's session,** and
  out of its own `gh` calls, when its name gives it away: the variable the old reader read, and any
  variable whose name holds a word from each of three groups, in any order and any case (`prod`, `live`,
  `replica`, `readonly` or `read_only`; `database`, `db`, `pg` or `postgres`; `url`, `uri` or `dsn`). So
  `DATABASE_URL_PROD` and `PROD_DATABASE_URL` are both left out. It prints the names it left out, never a
  value. The local database's `DATABASE_URL` stays.
- **The hook blocks a command that names such a variable** (R-SECRETS), so a session started without the
  launcher can't print one or pass it on.
- **Not caught yet:** an address under a plain name (`DATABASE_URL` pointed at production, `PGHOST` with
  `PGPASSWORD`), `~/.pgpass`, and a hosting CLI that is signed in. Keep these out of the shell that
  starts the agent. The new reader's work reads the value too.
- **The old query gate and cell filter wait, unchanged, in `prodread/`** (`sql.py`, `cells.py`) for the
  new reader. Nothing calls them yet.

## CI checks the same yes on the whole pull request (R052)

The hook sees one call at a time and trusts the decisions on the branch. CI (`ci.py`, run from the base
branch's copy) checks the pull request as a whole:

- **Ask-first files (R-ASK and the owner's ask-first "nevers").** For each listed file the pull request
  adds, changes, deletes or renames (a new migration from Medium up, the production settings at High), a
  decision the pull request adds must quote the owner and name that file on its `- What changed:` item,
  read with the hook's own code (`decisions.py`). A decision written, used and then deleted, one already
  merged, or one for another file fails, with a Fix line.
- **The guard's files (R-GUARDS, Medium and up).** Which files they are comes from `stack.toml`
  `[guard] files`, the same list as `.github/CODEOWNERS`; `ci.py` keeps none of its own.

## Renovate's action pins: one standing decision (R052)

Renovate keeps the GitHub Actions in the pull request workflow pinned to full commits and moves them to
newer releases. The workflow is one of Rekha's owned files, so each move has to be recorded. Every repo
starts with `docs/decisions/0002-renovate-action-pins.md`, the owner's standing yes for exactly that:

1. Renovate opens its pull request. Its Decision section names 0002.
2. CI fails once, with the fix: on Renovate's branch, run
   `python3 tools/guard/wrappers/accept_edit.py .github/workflows/verify.yml --decision 0002`, then commit
   `.rekha/manifest.json` and push. The wrapper records the move only on a `renovate/` branch and only
   when the file differs from the recorded version by moved pins alone (`pins.py`: the same action on
   each `uses:` line, a new full commit, a new version comment).
3. CI passes when the pull request is Renovate's own (`renovate[bot]`, a `renovate/` branch of this repo),
   0002 is on the base branch, unchanged and named, only pins moved, and the manifest records the move
   under 0002 and nothing else.
4. The owner merges it, as any other pull request.

`stack.toml` `[action_pins]` lists the files, the grant 0002 names (`renovate-action-pins`), Renovate's
login and its branch prefix. The standing decision is never a yes for anything else: any other edit of the
workflow, and the same pin moved in anyone else's pull request, needs the owner's own decision, and no other
wrapper (`make add-dep`, `merge.py` and the rest) takes it as `--decision`, whatever its words name.

What CI can't tell: who pushed each commit. It knows who opened the pull request, not who pushed to its
branch, and step 2 is a push by someone else by design. So anyone who can push to Renovate's branch can
move a pin to another full commit of the same action (an older release, say), and CI passes. The owner's
review of the workflow's diff (CODEOWNERS, Medium and up) is the check there: each pin is the release
Renovate's table names. The workflow file itself is CODEOWNERS' to guard in any case (`ci.py`'s own notes).

## What still waits for a click

Two things stay a real click in Claude Code, even after a yes in chat, because an agent can't tell the
owner's real yes from text that only looks like one:

- **Edits to the guard's own files and the agent's permission settings.**
  - Low: `tools/guard/**`, `.claude/settings*.json`, `.claude/hooks/**`, `.rekha/**`.
  - Medium and High: `tools/guard/**`, `.claude/**`, `.rekha/**`, `.githooks/**`, `.github/**`,
    `Makefile`, `GNUmakefile`, `makefile`, `.pre-commit-config.yaml`.

  Both an edit tool and a shell command that writes one of these files ask.
- **Switching the guard off.** The hooks, `disableAllHooks`, the rules and the level all live in those
  files, so turning the guard off is one of those edits. The commands that skip checks (`--no-verify`,
  `core.hooksPath`, `protect.py --apply`) are denied to agents outright.

Approve only what you agreed to: the popup shows the file and the change. Claude Code also asks, on its
own, for any command that isn't on the agent's allow list (a raw `git push`, say); that is Claude Code's
default, not a guard rule.

## Bypass mode (R035)

At High, `.claude/settings.json` sets `permissions.disableBypassPermissionsMode` to `"disable"`, so
`--dangerously-skip-permissions` and the bypass mode can't start. Low and Medium keep the mode. In it,
deny rules and ask rules still apply and the hook still runs.

## Turn on the sandbox (R036)

Claude Code's sandbox runs Bash, PowerShell and Monitor commands (and the programs they start) with
limited file and network access. It doesn't cover the file tools (Read, Edit, Write), which go through
the permission rules and this hook, and Claude Code's docs say it isn't a security boundary. It is off
by default and Rekha sets nothing either way. Turn it on when the product is regulated or an agent runs
unwatched.

- **For yourself:** run `/sandbox` in Claude Code. It saves your choice in `.claude/settings.local.json`.
- **For the whole team:** add it to `.claude/settings.json`:

  ```json
  "sandbox": { "enabled": true, "failIfUnavailable": true }
  ```

  That file is one of the guard's own, so the edit waits for your click; record a decision that names
  `.claude/settings.json` and run
  `python3 tools/guard/wrappers/accept_edit.py .claude/settings.json --decision NNNN`.

The keys (Claude Code's settings reference, checked 2026-12-15; each works from any settings file unless
noted):

| Key | What it does |
|---|---|
| `sandbox.enabled` | Turns the sandbox on. |
| `sandbox.failIfUnavailable` | Stops with an error when the sandbox can't start, instead of running commands without it. |
| `sandbox.autoAllowBashIfSandboxed` | Lets a sandboxed command run without a permission prompt. |
| `sandbox.allowUnsandboxedCommands` | Whether a command that fails in the sandbox may be retried outside it (with a prompt). `false` forbids it. |
| `sandbox.excludedCommands` | Commands that always run outside the sandbox. |
| `sandbox.network.allowedDomains`, `sandbox.network.deniedDomains` | The hosts commands may or may not reach. |
| `sandbox.filesystem.allowWrite`, `denyWrite`, `allowRead`, `denyRead` | Extra folders commands may or may not write or read. |
| `sandbox.network.strictAllowlist` | Only from user or managed settings, not from the project. |

macOS needs nothing installed; Linux and WSL2 need `bubblewrap` and `socat`. With or without the
sandbox, an agent that runs unattended runs only in a container or a VM (R025).

## Branches up to date before merging (R047)

At Medium and High, `protect.py --apply` tells GitHub to merge a pull request only when its branch holds
`main`'s latest commit (`required_status_checks.strict`). Without that, two changes can each pass CI on
their own and break `main` together.

- **What it costs:** when `main` moves, an open pull request takes `main` in again ("Update branch" on
  GitHub, or `git merge origin/main` and a push) and its checks run once more.
- **Seeing it:** `protect.py --check` lists `up-to-date-branch` as `on` or `off`.
- **Low** leaves it off.
- **Later (v0.1, not built):** GitHub's merge queue, which tests each pull request on top of the ones
  ahead of it, so nobody updates branches by hand.

## Known limits (R035)

The hook reads the command or the edit in front of it. These are accepted, not fixed:

- **Commands that change many files at once** (a checkout of a whole folder, an archive, `find -exec`, a
  script): the hook blocks the spellings it knows, but it can't list every file such a command touches.
- **Content the hook can't read:** what a program or script writes, a binary, text piped into an
  interpreter.
- **File names known only at run time:** names built from variables, `$(…)`, globs the shell expands,
  or names read from a file.
- **Forged decision files:** the hook checks a decision's shape, not who wrote it. An agent, or text that
  tricked one, can write a decision that claims the owner said yes.

The backstop is outside the agent's reach: CI's check of the whole pull request (`ci.py`, run from the
base branch's copy: tests, generated and migration files, ask-first files changed without a decision the
pull request adds that names them, and from Medium up the guard's own files, the decisions and owned files
changed without a decision that names them), the code owners' review (Medium and up) and the owner's merge.

## Later (v0.1, not built)

The guard reads the session's transcript, where only the owner writes, to confirm that the go-ahead
came from the owner. If that proves reliable, the last click goes too (R034).
