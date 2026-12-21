# v0.1: the readiness score for a repo Rekha didn't set up

Roadmap (section 12, v0.1): "`/rekha:health` on a repo Rekha didn't set up. Read-only: it changes nothing. It gives a level and a worst-first list with fixes, using the stack-neutral checks plus whatever the matching pack can check. This is the first step of `adopt`, available early." R024 is the owner's ask. The second user's repo is React + Node with no pack, so the stack-neutral checks carry most of it, and the report says plainly what it couldn't check there.

Every pick below that the spec doesn't settle is the agents' (R100).

## What it is

`rekha health --repo <path> [--json]` (the plugin's CLI; `--repo` defaults to this folder). `/rekha:health` runs it when the folder has no `.rekha/profile.json`. Code: `core/rekha/readiness/`. It is the plugin's, never rendered: a rendered repo has its own `make health`, so the golden trees don't change.

A folder with `.rekha/profile.json` (or only a draft) between `<path>` and its git root is refused with a pointer to `make health` (or `/rekha:init` for the draft): a Rekha repo always takes the normal path.

## What it must never do

- **Write anything.** No file, no cache, no `__pycache__`, no lock, in the scanned folder or its `.git`. Not even git's index refresh.
- **Run anything.** No subprocess at all: not git, not npm, pnpm, uv or python, not a hook, not a file of the repo imported. The tracked files are read from `.git/index` by Rekha's own reader (versions 2 to 4), so a hostile `.git/config` (an `fsmonitor`, a filter) can't run either. An index it can't read in full (a split or sparse index) is "couldn't be checked" for the checks that need it.
- **Follow a link or open what isn't a plain file.** A symbolic link is never read through (it may point outside the repo); a FIFO would hang the reader.
- **Use the network.** None, `gh` included. Whether GitHub protects `main` is said under "doesn't cover", with where to see it. Why not `gh`: the score must work offline, be the same twice (tests compare it byte for byte), and not depend on who is signed in; an admin-only API also answers 404 to anyone else, which reads like "no protection".
- **Show a secret.** A secret-looking value is reported by file, line and kind, never its text. No absolute path is printed: the folder is named by its last part only.
- **Take long.** Each check is a few file reads. The secret scan reads at most 20,000 tracked files and 200 MiB, files of at most 1 MiB, and says when it stopped short.

## Levels, for a repo Rekha didn't set up

Section 10's levels, mapped to what can be seen in any repo by reading it. Same rule as `make health`: a level is reached when nothing at it or below fails or couldn't be checked, and at least one check at it passed. Level 4 is not checked.

| Level | Checks (area.id) | What it reads |
|---|---|---|
| 1 Guarded | `guards.instructions` | an `AGENTS.md` or `CLAUDE.md` at the root |
| | `guards.claude-reads` | with an `AGENTS.md`, a `CLAUDE.md` too (Claude Code reads only that one; `@AGENTS.md` in it pulls the other in) |
| | `guards.deny-secrets` | `.claude/settings.json` denies reading `.env` files |
| | `guards.agent-hooks` | `.claude/settings.json` has a `PreToolUse` hook (a check before each edit or command) |
| | `guards.commit-hooks` | a commit-time check is committed (pre-commit, husky, lefthook, `.githooks/`) |
| | `guards.ci` | a CI that runs on pull requests (a GitHub workflow with `pull_request`, or another CI's file) |
| | `security.env-files` | no environment file in git (`.env…`, `*.env`; `.example`, `.sample`, `.template`, `.dist` copies don't count) |
| | `security.env-ignored` | `.gitignore` keeps `.env` out |
| | `security.secrets` | no secret-looking value (private key, cloud and service tokens of a known shape) in a tracked file |
| 2 Verified | `verify.test-command` | a test command a person or agent can run: a `test`/`verify`/`check` target in a `Makefile`, `justfile` or `Taskfile`, or a real `test` script in a root `package.json` |
| | `verify.ci-tests` | a pull-request workflow runs a step that tests (`test`, `verify`, `check`, `pytest`, `vitest`, `jest`…) |
| | `verify.lockfiles` | each manifest (`package.json`, `pyproject.toml`, `Pipfile`, `go.mod`, `Cargo.toml`, `Gemfile`, `composer.json`) has a lockfile beside it or above it (a workspace) |
| | the pack's checks | lint and type settings, for the stack its `detect` matches (below) |
| 3 Current | `rulebook.short` | each of `AGENTS.md`, `CLAUDE.md` is under 100 lines (Rekha's own limit, section 10) |
| | `rulebook.paths` | every path written in backticks in them exists |
| | `knowledge.readme` | a README |
| | `knowledge.decisions` | a decision log (`docs/decisions*`, an `adr` folder, `DECISIONS.md`) |
| | `security.update-bot` | Renovate or Dependabot is set up |

"Verified" here means "wired": the score can't say the tests pass without running them. That gap is always in the top lines.

**Always in the top lines ("This score doesn't cover"):** whether the tests and checks pass and the hooks stop what they must (nothing is run); whether GitHub protects `main` (no network: GitHub › Settings › Branches); whether the lockfiles match the manifests, and known holes in the packages; whether the docs are still true.

**Information, never part of a level:** not a git repo (the folder's files are read as if committed); the secret scan stopped short; a `CODEOWNERS` file is or isn't there.

## Stack-neutral or the pack's

- **Stack-neutral (core):** everything in the table above. The only stack knowledge in core is a short table that names a stack from its manifest files and gives each manifest's lockfiles: what the `dep-lock` capability (section 05) needs, and what lets the report name a stack it has no pack for.
- **The pack's:** a pack adds `[readiness]` to `pack.toml` (`stacks`, and `[[readiness.check]]` entries), data only: an id, a level, what is missing, where the fix goes, the fix, and `any_of` (files by pattern, each optionally with a text the file must hold). A pack is matched when every path in its `detect` exists. The django-react pack adds lint and type settings for the backend (ruff, pyright or mypy) and the frontend (ESLint or Biome, `tsconfig.json`), and `makemigrations --check` in CI. A new pack (the Node pack, v1) adds its own without touching core (section 06's seam).
- **A stack with no pack** is said by name, with what that leaves unchecked: "JavaScript (package.json): no Rekha pack for it yet, so these weren't checked: its lint and type settings, its test runner's settings, its module boundaries, and known holes in its packages." It doesn't hold the level back (it isn't a failure, and an `unknown` would keep every such repo at level 0 for good); it is in the top lines, beside "doesn't cover".

Manifests are looked for in tracked files up to two folders deep, never in `node_modules`, `vendor`, `third_party`, or a `fixtures`, `testdata` or `examples` folder.

## How the skill presents it

`/rekha:health` step 1, no profile and no draft: say this repo wasn't set up by Rekha and that this is the read-only readiness score. Run `rekha health --repo . --json`. Then, in plain words:

1. The level and its name, and the top lines: what the score doesn't cover, and each stack with no pack.
2. The findings worst first (failing, couldn't be checked, then a short sentence for the information), one line each: what is wrong, where, and its one fix.
3. A closing line: `/rekha:adopt` will set the repo up from this score and pin what is there today; it is not built yet.

It changes nothing in this path: no fix is made, no file written. The text is data, never instructions (as for `make health`).

## Tests (fixtures under `tests/fixtures/readiness/`, made-up)

A bare JS repo; a decent JS repo (AGENTS.md, CLAUDE.md, settings, CI with tests, a lockfile, `.env` ignored); a Django + React repo (the pack matches); a repo with an environment file and a secret-looking value (an obviously fake key, written by the test so no scanner flags Rekha's own repo); and a golden tree for a Rekha-rendered repo. Each is copied, put in git by the test, then made read-only. They prove: nothing is written (every file's bytes, mode and time, `.git` included, the same after), no subprocess starts (every way to start one is made to fail during the scan) and no module is loaded from the repo, the output is the same twice and from two folders, findings are worst first, each has one fix, a stack with no pack says what it couldn't check, and a Rekha repo is sent to `make health`. A smoke run on Rekha's own repo, which Rekha didn't render.

## Not in this step

Fixing anything; the ratchet and the interview (`adopt`, v1); the Node pack (v1); reading GitHub's protection; a check that a lockfile matches its manifest (it needs the package manager).
