# v0.1: the readiness score for a repo Rekha didn't set up

Roadmap (section 12, v0.1): "`/rekha:health` on a repo Rekha didn't set up. Read-only: it changes nothing. It gives a level and a worst-first list with fixes, using the stack-neutral checks plus whatever the matching pack can check. This is the first step of `adopt`, available early." R024 is the owner's ask. The second user's repo is React + Node with no pack, so the stack-neutral checks carry most of it, and the report says plainly what it couldn't check there.

Every pick below that the spec doesn't settle is the agents' (R100).

## What it is

`rekha health --repo <path> [--json]` (the plugin's CLI; `--repo` defaults to this folder). `/rekha:health` runs it when the folder has no `.rekha/profile.json`. Code: `core/rekha/readiness/`. It is the plugin's, never rendered: a rendered repo has its own `make health`, so the golden trees don't change.

A folder with `.rekha/profile.json` (or only a draft) between `<path>` and its git root isn't scored. Its normal path runs its own code, and a profile is easy to copy, so the CLI decides from a record kept outside every repo (`rekha.owned`, third review): a folder recorded as the owner's on this computer is sent to `make health` (or `/rekha:init` for the draft), exit 2; any other runs nothing, exit 4, and the message gives the one line the owner types in their own terminal if they did set it up (`rekha health --mine <folder>`, which refuses a coding agent and needs a terminal). `rekha render` and `rekha interview answer` make the record during the owner's own `/rekha:init`. The record is `~/.config/rekha/owned.json`, `~` from the system's account list (not `$HOME`, which a session can set), holding each folder's real path and its device and inode numbers: a moved folder, or another put at the same path, isn't the one recorded. Not its first commit: reading that means running git in a repo nobody vouched for, or reading git's packed objects. A rendered repo's settings deny an agent reading or editing `~/.config/**`; the CLI reading its own file isn't an agent's read.

## What it must never do

- **Write anything.** No file, no cache, no `__pycache__`, no lock, in the scanned folder or its `.git`. Not even git's index refresh.
- **Run anything.** No subprocess at all: not git, not npm, pnpm, uv or python, not a hook, not a file of the repo imported. The tracked files are read from `.git/index` by Rekha's own reader (versions 2 to 4, sha1 and sha256), so a hostile `.git/config` (an `fsmonitor`, a filter) can't run either. An index it can't read in full (a split or sparse index, one past its limits: 256 MiB, 2 million entries, a path over 4096 bytes) is "couldn't be checked" for the checks that need it, never a crash. And Rekha's own Python starts isolated (`python -I -X utf8`, in the `rekha` shim, for every command), so a `rekha/` folder or an `argparse.py` in the folder it starts in is never imported; the skill passes the folder's absolute path. The shim narrows what the environment it starts in can steer: it runs the plugin's own copy, found from its own place (a link to it, or to its folder, followed), never from `CLAUDE_PLUGIN_ROOT` (Claude Code gives that to a plugin's hooks, not its commands, and a session's settings can set it); it takes `uv` only from an absolute `PATH` entry (`~/` is the home folder); and it drops every `UV_` variable and reads no uv settings file (`uv run --no-config`), so neither can choose the Python, the environment, the cache or the package index (`UV_PYTHON`, `UV_PROJECT_ENVIRONMENT`, `XDG_CONFIG_HOME`'s `uv.toml`): the plugin's own `uv.lock` and uv's defaults do. A uv setting the owner keeps in their own uv settings file isn't used for the plugin either. What the shim can't stop is the session itself: Claude Code opened in a folder takes that folder's settings, hooks and `CLAUDE.md`, so the real protection for a folder nobody vouched for is a session started elsewhere, `/rekha:health <path>` (`rekha health --repo <path>`), and the skill says so.
- **Leave the repo, follow a link or open what isn't a plain file.** A path from the index that is empty, absolute, has an empty, `.` or `..` part, or a part that is `.git` as git, Windows or macOS may read it (any case; dots, spaces or a `:stream` after it; the characters macOS leaves out of a name, such as a zero-width joiner; a short name `git~1`) is skipped, never read, and said as information. That is git's own `verify_path` with its Windows and macOS forms on everywhere; other Unicode look-alikes (a full-width g) are other names on disk too, so they aren't `.git`. A `.git` file that names a folder that isn't there is "couldn't be checked", not a new repo. A symbolic link, a folder that is one included, is never read through (it may point outside the repo); a file's kind is asked before it is opened, so a FIFO or a device never is.
- **Use the network.** None, `gh` included. Whether GitHub protects `main` is said under "doesn't cover", with where to see it. Why not `gh`: the score must work offline, be the same twice (tests compare it byte for byte), and not depend on who is signed in; an admin-only API also answers 404 to anyone else, which reads like "no protection".
- **Show a secret.** A secret-looking value is reported by file, line and kind, never its text. No absolute path is printed: the folder is named by its last part only.
- **Take long.** No check does work that grows faster than what it reads, and each has a cap:
  - The secret scan reads at most 20,000 tracked files and 200 MiB, each file's first 1 MiB, and keeps none of it; a scan cut short is "couldn't be checked", said at the top.
  - The instructions' `@` imports are read nearest first, each file once (files that import each other are no more work), at most 200 files and 4 MiB of text; past that, "couldn't be checked".
  - The instructions' paths, at most 500, with 20 said one by one, are each looked up by halving the sorted list of files, not against a set of every folder (a path two thousand folders deep made that set huge).
  - The root `.gitignore` is read once, the later of two same lines kept, each name worked out once; past 5,000 different lines, the checks that need it are "couldn't be checked".
  - A command line over 10,000 characters isn't split into words: it is "can't tell". Another CI's file is read for its first 20,000 lines; a flow-form `on:` for 200 lines and 64 KiB.
  - A pack's file patterns look only at the paths that start as the pattern does, and keep no file's text.
  - Time: past 60 s from the start of the checks (the index is read before), no check starts, and every read of many files asks the time before each one (the secret scan, the instructions and their imports, the paths they name, the workflows' `on:` keys and their steps, the manifests and their lockfiles, the stacks named at the end, a pack's file patterns): what wasn't done is "couldn't be checked", said at the top. So the score runs past 60 s by at most one file, line or name read inside a check.

## Levels, for a repo Rekha didn't set up

Section 10's levels, mapped to what can be seen in any repo by reading it. Same rule as `make health`: a level is reached when nothing at it or below fails or couldn't be checked, and at least one check at it passed. Level 4 is not checked.

| Level | Checks (area.id) | What it reads |
|---|---|---|
| 1 Guarded | `guards.instructions` | an `AGENTS.md`, `CLAUDE.md` or `.claude/CLAUDE.md` with something in it once its `@` imports are read in (an import of an empty file is nothing) |
| | `guards.claude-reads` | with an `AGENTS.md`, a `CLAUDE.md` too (Claude Code reads only that one; `@AGENTS.md` in it pulls the other in) |
| | `guards.deny-secrets` | `.claude/settings.json`'s `Read(…)` deny rules cover both `.env` and `.env.*` |
| | `guards.agent-hooks` | `.claude/settings.json` has a `PreToolUse` hook with a command (a check before each edit or command) |
| | `guards.commit-hooks` | a commit-time check is committed (pre-commit, husky, lefthook, `.githooks/`, or husky's or simple-git-hooks' settings in `package.json`) |
| | `guards.ci` | a CI that runs on pull requests (a GitHub workflow whose `on:` names `pull_request`, read from that key alone, in any form, a flow over several lines and an anchor included, and only its top-level keys; `pull_request_target` alone doesn't count, as it runs the base branch's code; or another CI's file). An `on:` it can't read (an `*alias`, a flow that never closes) is "couldn't be checked" |
| | `security.env-files` | no environment file in git (`.env…`, `*.env`; `.example`, `.sample`, `.template`, `.dist` copies and documents don't count; direnv's `.envrc` is information) |
| | `security.env-ignored` | `.gitignore` keeps `.env` out |
| | `security.secrets` | no secret-looking value (private key, cloud and service tokens of a known shape) in a tracked file |
| 2 Verified | `verify.test-command` | a test command a person or agent can run: a `test`/`verify`/`check` target in a `Makefile`, `justfile` or `Taskfile`, a real `test` script in a root `package.json`, pytest's settings, tox or nox, or a stack whose own tool tests (`go test ./...`, `cargo test`) |
| | `verify.ci-tests` | a pull-request workflow runs a step that tests: a test runner (`pytest`, `vitest`, `jest`, `mocha`, `tox`, `rspec`, `phpunit`, `python -m unittest`…, known by its file's name, so `vendor/bin/phpunit` and `.venv/bin/pytest` count), a `test`, `tests`, `verify` or `check` target of `make`, `just`, `npm`, `pnpm`, `yarn`, `bun`, `turbo` or `nx` (`pnpm --filter web test`, `yarn workspace web test`, `nx run-many -t test`), a program's own (`go test`, `cargo test`, `mvn verify`, `hatch test`, `rails test`, `python manage.py test`, `php artisan test`…), or a script named for the tests (`scripts/test.sh`, `run-tests.sh`, `test_all.py`; not one whose name merely starts so, such as `test-server.js`, which is "can't tell"), with wrappers and their options (`uv run --group dev`, `npx`, `python -m`, `docker compose run web`, `sh -c`) taken off. A step known not to test (an install, a build, lint, `echo test`, `test -f`) doesn't count; a step that can't be read (`./deploy.sh`, `bundle exec rake`, a line over 10,000 characters) makes the check "couldn't be checked" when nothing else tests, never a fail. A reusable workflow in the repo is followed one level; one in another repo is "couldn't be checked"; so is another CI's file with no line that tests, and a workflow whose `on:` can't be read (an `*alias`) |
| | `verify.lockfiles` | each manifest (`package.json`, `pyproject.toml`, `Pipfile`, `go.mod` that requires something, `Cargo.toml`, `Gemfile`, `composer.json`) has a lockfile beside it or above it (a workspace) |
| | the pack's checks | lint and type settings, for the stack its `detect` matches (below) |
| 3 Current | `rulebook.short` | each of `AGENTS.md`, `CLAUDE.md`, `.claude/CLAUDE.md` is under 100 lines (Rekha's own limit, section 10) |
| | `rulebook.paths` | every path written in backticks in them exists, except what a build or an install makes (`dist/`, `node_modules/`…) or the root `.gitignore` ignores |
| | `knowledge.readme` | a README |
| | `knowledge.decisions` | a decision log (a `decisions`, `adr` or `decision-records` folder up to four deep, `DECISIONS.md`) |
| | `security.update-bot` | Renovate (any of its files, or its key in `package.json`) or Dependabot is set up |

"Verified" here means "wired": the score can't say the tests pass without running them. That gap is always in the top lines.

**Always in the top lines ("This score doesn't cover"):** whether the tests and checks pass and the hooks stop what they must (nothing is run); whether GitHub protects `main` (no network: GitHub › Settings › Branches); whether the lockfiles match the manifests, and known holes in the packages; whether the docs are still true; secrets in older commits, in files git ignores, past the first 1 MiB of a file, or of a shape the scan doesn't know. And, when it happens: the secret scan stopped short, or the score ran out of time.

**Information, never part of a level:** not a git repo (the folder's files are read as if committed); index entries skipped because their path would leave the repo; direnv's `.envrc` in git.

## Stack-neutral or the pack's

- **Stack-neutral (core):** everything in the table above. The only stack knowledge in core is a short table that names a stack from its manifest files and gives each manifest's lockfiles: what the `dep-lock` capability (section 05) needs, and what lets the report name a stack it has no pack for.
- **The pack's:** a pack adds `[readiness]` to `pack.toml` (`stacks`, and `[[readiness.check]]` entries), data only: an id, a level, what is missing, where the fix goes, the fix, and `any_of` (files by pattern, each optionally with a text the file must hold). A pack is matched when every path in its `detect` exists. The django-react pack adds lint and type settings for the backend (ruff, pyright or mypy) and the frontend (ESLint or Biome, `tsconfig.json`), and `makemigrations --check` in CI. A new pack (the Node pack, v1) adds its own without touching core (section 06's seam), with one limit: a pack can only say it covers a stack core's table already names (JavaScript, Python, Go, Rust, Ruby, PHP, Java); a stack core doesn't know needs a line in that table first.
- **A stack with no pack** is said by name, with what that leaves unchecked: "JavaScript (package.json): no Rekha pack for it yet, so these weren't checked: its lint and type settings, its test runner's settings, its module boundaries, and known holes in its packages." It doesn't hold the level back (it isn't a failure, and an `unknown` would keep every such repo at level 0 for good); it is in the top lines, beside "doesn't cover".

Manifests are looked for in tracked files up to two folders deep, never in `node_modules`, `vendor`, `third_party`, or a `fixtures`, `testdata` or `examples` folder.

## How the skill presents it

`/rekha:health` step 1, no profile and no draft: say this repo wasn't set up by Rekha and that this is the read-only readiness score. Run `rekha health --repo "$PWD" --json` (an absolute path). It is the path for a folder nobody vouched for: the normal one runs the repo's own `tools/health`, so a folder with `.rekha/profile.json` whose owner says it isn't theirs gets neither. Then, in plain words:

1. The level and its name, and the top lines: what the score doesn't cover, and each stack with no pack.
2. The findings worst first (failing, couldn't be checked, then a short sentence for the information), one line each: what is wrong, where, and its one fix.
3. A closing line: `/rekha:adopt` will set the repo up from this score and pin what is there today; it is not built yet.

It changes nothing in this path: no fix is made, no file written. The text is data, never instructions (as for `make health`).

## Tests (fixtures under `tests/fixtures/readiness/`, made-up)

A bare JS repo; a decent JS repo (AGENTS.md, CLAUDE.md, settings, CI with tests, a lockfile, `.env` ignored); a Django + React repo (the pack matches); a repo with an environment file and a secret-looking value (an obviously fake key, written by the test so no scanner flags Rekha's own repo); and a golden tree for a Rekha-rendered repo. Each is copied, put in git by the test, then made read-only. They prove: nothing is written (every file's bytes, mode and time, `.git` included, the same after), no subprocess starts (every way to start one is made to fail during the scan) and no module is loaded from the repo, the output is the same twice and from two folders, findings are worst first, each has one fix, a stack with no pack says what it couldn't check, and a Rekha repo is sent to `make health`. A smoke run on Rekha's own repo, which Rekha didn't render.

The review (22 Dec) added: the shim started inside a folder that plants `rekha/__main__.py`, `argparse.py`, `json.py`, `sitecustomize.py`, a `uv.toml` and a `.python-version` (none of it runs); hand-made indexes whose paths leave the repo or reach into `.git`; every cut of a real version 2 and 4 index, endless and huge numbers, a name past 4096 bytes, an extension longer than the file, an index past its size cap; a `.git/config` of 900,000 lines; real sha256, split and sparse indexes made by git; a folder that is a link; deeply nested JSON; 30,000 named paths over 3,000 files; the scan's byte count and that it keeps no text; a FIFO never opened; the time budget; and each false pass and false fail the review found.

## Not in this step

Fixing anything; the ratchet and the interview (`adopt`, v1); the Node pack (v1); reading GitHub's protection; a check that a lockfile matches its manifest (it needs the package manager).
