# 10 · Health and cleanup

A setup decays. Hooks get switched off, docs go stale, exceptions outlive their reason, and agents leave things behind. This section covers how Rekha notices.

**Where it comes from:** the first user's pilot (a list of leftovers found too late), OpenAI's harness write-up (cleanup has to grow as fast as code generation does), and Factory's Agent Readiness (a score in levels, with the fix for each gap).

## Two parts, neither with AI

| Part | Runs | Does |
|---|---|---|
| `make health` | When the owner asks (`/rekha:health` explains it), and weekly in the night run | Is the setup still true? A level, scores by area, a worst-first list with fixes |
| The night run | Every night: on GitHub, or on the owner's computer | `make verify-full`, the package audit, and health on Mondays |

## Levels

One level for the repo. Each needs the ones below it: a level is reached when nothing at it or below fails or couldn't be checked, and a check at it passed.

**Level 1, Guarded.** The guards are on, and stop what they must:

- **Rekha's files are as it wrote them** (the tools' archive included), or a decision on record covers the change. The manifest isn't taken at its word: its history on the branch must account for every entry, by a render or by a decision.
- **The guard is the hook that runs.** `.claude/settings.json` names it for every tool it must see, as Rekha writes the entry; nothing switches hooks off (the repo's settings, the local ones, the person's own, or an organisation's); and git's commit and push hooks are installed where git looks, exactly as pre-commit installs them.
- **It answers.** Planted tool calls go through the repo's own guard: the ones it must stop, and ordinary ones it must let through. A program that would be loaded in place of Rekha's (a `GNUmakefile`, a package folder beside a tool) fails.
- **The settings deny** reading the secrets files, and each `CLAUDE.md` sends a session to the right pages.
- **GitHub's side:** `main` takes only pull requests whose checks passed, and those checks have really run. Where there is no GitHub repo, the plan has no protection, or GitHub's checks don't run, this is "Not applicable", and the report says what that leaves: this computer's hooks and `make merge`.

**Level 2, Verified.** `make verify` passes, in under 10 minutes, with Rekha's own settings (another `pytest.ini` or `ruff.toml` that would be read instead fails). Every rule in force has its check and its proof, and its planted violation was caught in a run now; no rule matches nothing. Rules with no check and rules that wait for their code are listed every time.

**Level 3, Current.**

- `AGENTS.md` is under its line limit and every path it names exists; `docs/facts.md` is there and within its limits.
- Each page in the product, spec, glossary, deploy and rules docs has a `last_verified` date no older than `doc_fresh_days` (90).
- The app's API client is what the backend's API makes now; installed packages and tools are the pinned ones; no profile changed since the last render.
- Every known hole in a locked package is fixed or has an exception that still counts; the cooldown and the lockfiles hold; outside skills are byte for byte what was pinned.
- No environment file or secret is in git, and no two working copies on this computer share their ports or database.

## Listed, and never part of a level

- **Other agent programs on this computer:** for Codex, Cursor, Gemini CLI and Antigravity, what the guard can't do there and how to trust it (section 06). Health can't see whether the person did.
- **What is at stake has grown:** the code now holds people's data, health data or payments that no answer mentions. It is a proposal: names in code can mislead, and only the owner knows (section 03).
- **What the owner should read:** decisions merged since they last looked, and what agents picked where the spec didn't say. `make health SEEN=1` in the owner's own terminal takes them off the list; the guard refuses it to agents.
- **Copied helpers** (R117): a function that is written twice, whatever it and its variables are called, or a private one that two modules have under one name and nearly the same. A change to one doesn't reach the other.
- **Things made outside the repo** (R117) whose day in `docs/cleanup.md` has passed, or that have no day.
- Lessons and parked questions that wait, plans whose done items may not hold any more, later actions that need a person, a check run that got a quarter slower, and the night run's state.

## What the words mean

- **"Couldn't be checked"** is a status of its own: Docker is off, `gh` isn't signed in, the network is away. It isn't a failure, and it holds the level back as one does. Without a network, the last package audit answers for 7 days, if the lockfiles hold exactly what it read.
- **Each finding** says what's wrong, where, and the fix.
- **`--reuse-verify`** takes the newest logged run at this commit instead of a new one, if it was `verify` or `full`, passed, and the files were clean then and are now.
- **The top lines say what the level doesn't cover:** whether the owner has trusted the folder in Claude Code (until then its hooks are left out), and a `main` that no server holds.

**What health can't see** (it guards against a careless or misled agent, not against someone who sets out to fool it on a computer they control): a new `rekha_version` written by hand together with changed files, or a rewritten history; a decision written without the owner's yes; its own files, replaced; a `last_verified` date moved without anyone reading the page; a hole nobody has reported yet; a secret in an older commit or in a file git ignores; a password made of plain words.

## The night run

| Issue | What | When |
|---|---|---|
| `nightly-verify` | `make verify-full` | Every night |
| `nightly-audit` | The audit of the locked packages (R-CVE) | Every night where something is at stake; else each pull request and Mondays |
| `weekly-health` | `make health MIN_LEVEL=3` | Mondays |
| `nightly-setup` | The run couldn't start: its setup failed | When that happens |

**On GitHub,** `.github/workflows/nightly.yml` runs it at 02:23 UTC on `main`. Each problem has one issue, labelled `rekha-nightly`: what is wrong, the one thing to do, the commit and a link. While it stays the issue gets a dated comment; when the check passes it gets "Fixed" and closes.

**Nothing a check printed goes into an issue:** no end of the log, no finding's words, no error. In a public repo the issues are public: of 18 made-up secrets and personal details, 16 came through a filter for them (a password in a failed assertion or split by colour codes, a token over two lines, an email address, a phone number, a name, a home folder). The log stays with the run.

- **A run that couldn't finish** (Docker, a download, the time limit) is told as that: neither a failure nor a pass. It never closes an issue.
- **The workflow can write issues and nothing else,** and only a run on `main` writes them.
- **Monday's health gives no level there:** GitHub shows its protection of `main` only to an admin.

**On the owner's computer** (R099), where GitHub's checks don't run or there is no GitHub:

- **`make nightly-on`** (`tools/health/schedule.py on`) puts one entry in this user's own scheduler: on macOS a LaunchAgent in `~/Library/LaunchAgents`, loaded with `launchctl bootstrap gui/<uid>` (`launchctl load` where that fails); on Linux one line of the user's crontab, marked `# rekha-nightly <label>`, with every other line left exactly as it was (a crontab that can't be read is never written). The label is the folder's name and a short hash of its path, so two folders never share one. On Windows nothing is installed: it prints how to set the same run up in the Task Scheduler and ends with exit code 2. Turning it on twice leaves one entry.
- **Which repo.** One night run for a repo, whichever of its folders turns it on: it belongs to the repo's main folder (the first `git worktree list` names), so an agent's worktree sees the same one, and a second `make nightly-on` from another folder replaces the entry instead of adding one.
- **When.** Every night at 02:23, local time. Mondays it adds `--weekly` (the audit where it isn't nightly, and `make health`), and so does the next run when Monday's weekly part didn't run, or none has yet. A Mac asleep at 02:23 runs it when it wakes; a computer switched off waits for the next night; cron skips a night it missed. One run at a time.
- **Where.** Never in the owner's folder. A git worktree of its own at `.rekha/nightly/<name>-<hash>-night`, which git ignores (the new `.gitignore` line, and a `.gitignore` of its own inside `.rekha/nightly/` for repos made before it). Each night it is checked out, with no branch, at `origin/main` as just fetched (only that remote-tracking branch moves; when the fetch fails, the run says it used the last one fetched), or at this computer's `main` without a remote, and what the last run left there is cleaned away (ignored files, the installed packages, stay). Every git command of the refresh runs in the copy, and only once git, stopped from looking above the night folder (`GIT_CEILING_DIRECTORIES`), finds the copy itself there: a copy that lost its `.git` file is made again, never refreshed by a git that walked up into the owner's folder. No variable that points git at another repo, index or setting (`GIT_DIR`, `GIT_INDEX_FILE`, `GIT_CONFIG_*` and the like, from the owner's shell or a hook) reaches any command it runs, and a copy that is a link is taken away itself, never followed or read through. The owner's branches, their working tree and their uncommitted work are never touched. Only the copy's own entry in the repo's list of worktrees is ever removed (never `git worktree prune`, which takes every missing one). There it runs `tools/setup.py --no-hooks` (git's hooks are shared by all of a repo's folders and stay as the owner's folder installed them: hooks run by the copy's Python would break once the copy is gone), then `uv run python -P tools/health/nightly.py`, and stops the copy's own database after. The copy's database and Docker project come from its folder's name (`tools/worktree_env.py`), never from the environment `make` exports for the owner's folder; every docker command names that project and the copy's folder, and the steps run without the owner's `COMPOSE_*` and `APP_*` variables. A run the scheduler stops (a logout, `make nightly-off`) stops what it started and is recorded as broke off.
- **What it records.** The output goes to `.rekha/nightly/logs/` (the last 7 are kept) and the result to `.rekha/nightly/last.json`: passed; not right (with the lines `nightly.py` said); couldn't run, when Docker isn't running or the copy's setup failed (neither a pass nor a failure, as R081; a failed setup is also told to GitHub as `nightly-setup`, as the workflow does); or broke off (stopped after 3 hours, or an error).
- **Issues.** On GitHub with `gh` signed in as the owner, the run opens and closes the same `rekha-nightly` issues as the workflow: `nightly.py` now takes a checkout with no branch at the exact commit of main (GitHub's when there is a remote, else this computer's) as main. Without GitHub nothing is filed and the result stays on the computer.
- **`make nightly-status`** says, in plain words, whether it is on, when it runs next, and how the last run went, with its log; and what isn't right: the scheduler no longer holds the entry, `uv` is no longer where it was found, or the copy is gone (then: run `make nightly-on` again).
- **`make health`** lists `jobs.night-run` as information, never part of a level, and reads only `.rekha/nightly` (never the scheduler): where nothing else runs every check at night (GitHub's checks don't run here, or no GitHub), that the night run is off with `make nightly-on` as the fix; when it is on, wherever the repo is, the last run's result; and "it stopped running" when the last run, or the turning on with no run since, is more than two days old. A copy that is gone is said at once; a run that is going is said as going, not as one to look into. A computer that is off or asleep every night looks the same; the words say so.
- **`make nightly-off`** takes out exactly what `make nightly-on` put in (the entry, and the record of it), the night copy and the copy's own database, and the database only when Docker says the copy made it (as `make db-reset` checks): one another folder made is left, and the words say so; the logs stay. Twice is no error. On and off wait for a run that is going: they say so and change nothing.
- **Who.** On and off change the computer outside the repo, so they are the owner's, like `make db-reset`: they need a terminal, the script refuses a coding agent by the same test (its variables, the programs above it), loaded from the script's own repo (they take no `--root`), and refuses when that test can't be loaded; `.claude/settings.json` denies agents `make nightly-on`, `make nightly-off`, the script by its path (`health/schedule.py`), as a module (`health.schedule`), or with `on` or `off` after it (`schedule.py on`, `schedule.py off`, either last on the line), run through `run_path`, and `launchctl`, `crontab`, `LaunchAgents`; another file named `schedule.py` (a product's own) and the script's tests stay open and edits in `~/Library/LaunchAgents`. `make nightly-status` is open to anyone. The init skill's report, and the health skill where it is off, offer the owner the command to type.
- **What the entry holds.** Only paths and the command: `uv` by the absolute path found when it was turned on (a scheduler's PATH is short), the Python version, the copy's own `schedule.py`, and the PATH of that moment (absolute folders only, and none inside the repo or its worktrees, an activated environment or the pinned pnpm's), so Docker and Node are found. No other variable of the owner's shell goes in, so no key or token does. A folder whose path holds a control character is refused. A crontab's other lines stay byte for byte. If `uv` moves, status and health say so: turn it on again.
- **What it runs as.** Whatever reaches `main`, and whatever is written into the night copy, runs on this computer every night, unattended, as the owner: with their `gh` login and SSH keys, and outside the agent's deny rules (only a Claude Code session reads `.claude/settings.json`), so a change merged to `main` is code the owner's computer runs that night. The scheduler starts the copy's own `tools/health/schedule.py`, which only then brings the copy back to `main`, and ignored files in the copy (`.venv`, `node_modules`) stay from one night to the next: so anything written into `.rekha/nightly/` (by an agent too, by its full path from another folder) runs that night as well.

**When it stops on GitHub** (R123: Actions switched off, a plan out of minutes, 60 days without a commit in a public repo), nothing there says so. `make health` asks GitHub, and `jobs.night-run` says it when the workflow is switched off, when its last run on `main` is more than two days old, or when GitHub ended that run before its first step (no minutes left). Where GitHub doesn't answer, it says nothing.

**What the night run can't see:** a computer that is never on at night (health says "it stopped running" after two days, and can't tell why); Docker Desktop that is never open at night ("couldn't run" each night); a login keychain or SSH agent the scheduler can't reach (the fetch fails, and the run says it used main as last fetched); an entry the owner removed by hand while `.rekha/nightly/installed.json` stays (status sees it; health only by the age of the last run). No real scheduler was used in the tests: they run against a HOME and stand-ins for `launchctl` and `crontab` of their own.

## Cleanup

Anything an agent or a person creates outside the repo for a while (test data, an open database proxy, a temporary key, a one-off job) gets a row in `docs/cleanup.md` at the moment it's created: what, where, who, and the remove-by date. Agents never delete anything in production; they remind the owner. `make health` lists each row whose day has passed; a thing nobody wrote down stays unseen.

Claude Code's own memory is off in every rendered repo (`autoMemoryEnabled: false`, R045): it keeps notes on one computer, where no other session or person sees them. What a session learned goes in the repo.

**What is left over in the code (R123).** `make cleanup` prints one list, without AI, in three parts. It removes nothing.

| Part | What is in it |
|---|---|
| An agent can take these out | Functions, classes, components, types, constants and whole files that nothing in the app gets at, without a sign of use anywhere else; each with what only it uses |
| Look at these first | The same where there is any sign of a use, with the file it is in, or where tests use it; packages that no file names; addresses of the API that no screen asks; copied helpers; notes to do whose date has passed |
| Only the owner removes these | Rows of `docs/cleanup.md` past their day, branches that are done with, databases of working copies that are gone |

- **Two looks, and both must agree.** The first starts from what the app runs by itself (routes, the screen map, jobs, commands, migrations, settings) and follows every use from there. But code can be used in more ways than a reader of code knows: a registry, a name put together while the app runs, a script started by a workflow. So the second looks for the name, or a part that names are put together from, in every text file, the docs, scripts and settings too. Any sign of it, or a file that does something by being loaded, and the thing is only shown, with where that sign is; and so is what it uses. Tests, lock files, done plans and an import that is only handed on are no sign.
- **A package is never offered for removal:** a driver or a plugin works by being installed, and no check may notice that it is gone.
- **Left out on purpose:** what Rekha wrote and nobody has touched, and what Rekha's own modules offer.
- **Why not the usual tools.** On a shop of 45 screens vulture named 223 things, deptry 727 and knip 197, nearly all of it in use or no leftover at all; a list like that teaches an agent to remove what works. This one named one, rightly. A reviewer then wrote some 90 samples of unusual code in two rounds. The earlier versions offered many that were in use for removal; this one offers none of those.
- **What it can't see:** a use in a program outside the repo or in the database; code found by a name that only comes from data; a method or a field of a class that is itself used; a branch inside a function that never runs.
- `make health` says in one line that there is something, never as part of a level.

**The weekly agent** is the repo's `cleanup` skill (`/cleanup`). It takes at most five things from the first part, checks each against what the list can't see, runs `make verify` and `make e2e`, and opens one pull request, "Cleanup", with why each was safe and what only the owner can decide. It never touches a migration, a model, a decision, stored data or anything outside the repo, and doesn't start a second pull request while one is open. What the owner wants to keep is named in `docs/cleanup.md` and not offered again. The owner puts it on a weekly schedule in Claude's cloud; `docs/cleanup.md` says how.

## The readiness score, for a repo Rekha didn't set up (R100)

`rekha health --repo <path>` (section 02) gives a repo Rekha didn't set up the same kind of answer as `make health`: one level, scores by area, and a worst-first list where each finding says what is wrong, where, and its one fix. It reads files and nothing else, so a level here says what is set up, not that it works.

**The levels, read from the files git holds.** The same rule as `make health`: a level is reached when nothing at it or below fails or couldn't be checked and a check at it passed.

| Level | Here it means |
|---|---|
| 1 Guarded | Agent instructions with something in them once their `@` imports are read (`AGENTS.md`, `CLAUDE.md` or `.claude/CLAUDE.md`), and Claude Code reads them (an `AGENTS.md` alone it doesn't); `.claude/settings.json`'s `Read(…)` deny rules cover both `.env` and `.env.*`, and it has a PreToolUse hook with a command; a commit-time check is committed (pre-commit, husky, lefthook, `.githooks/`, or husky's or simple-git-hooks' settings in `package.json`); a GitHub workflow whose `on:` key names `pull_request` (`pull_request_target` alone runs the base branch's code, so it doesn't count), or another CI's file; no environment file in git, `.gitignore` keeps `.env` out, and no secret-looking value (a private key, a token of a known shape) is in a tracked file |
| 2 Verified (wired) | One test command (a `test`, `verify` or `check` target of `make`, `just` or `task`, a real `test` script in `package.json`, pytest's settings, tox or nox, or `go test ./...` and `cargo test`, which a Go or Rust repo has by itself); a pull-request CI step runs the tests (a test runner such as `pytest`, `vitest`, `jest`, `mocha`, `tox`, `rspec`; a `test`, `tests`, `verify` or `check` target or script of `make`, `just`, `npm`, `pnpm`, `yarn` or `bun`; or a language's own, such as `go test`, `cargo test`, `mvn verify`; wrappers such as `uv run`, `npx`, `python -m` and `docker compose run` are looked through, with their options; a program is known by its file's name, so `vendor/bin/phpunit` counts; `echo test` and `test -f` aren't tests; a step it can't read makes it "couldn't be checked", never a fail; a reusable workflow of the repo's own is followed one level, one in another repo is "couldn't be checked"); each manifest has its lockfile beside it or above it (a `go.mod` that requires nothing needs none); the matching pack's checks |
| 3 Current | `AGENTS.md`, `CLAUDE.md` and `.claude/CLAUDE.md` under 100 lines, and every path they name in backticks exists (except what a build or an install makes, or the root `.gitignore` ignores); a README; a decision log (a `decisions`, `adr` or `decision-records` folder, `DECISIONS.md`); Renovate (any of its files, or its key in `package.json`) or Dependabot |

**Always said at the top ("This score doesn't cover"):** whether the tests and checks pass and the hooks stop what they must (nothing is run); whether GitHub protects `main` (no network: the repo's Settings › Branches); whether the lockfiles match the manifests, and known holes in the packages; whether the docs are still true; secrets in older commits, in files git ignores, past the first 1 MiB of a file, or of a shape the scan doesn't know. And, when it happens: that the secret scan stopped short, or that the score ran out of time.

**Stacks.** Core names a stack from its manifests (`package.json`, `pyproject.toml` with `[project]`, `go.mod`, `Cargo.toml`, `Gemfile`, `composer.json` and the like, at most two folders down, never in `node_modules`, `vendor`, `third_party`, `fixtures`, `testdata` or `examples`) and knows each manifest's lockfiles. Everything else stack-specific is a pack's (section 06). A stack no matching pack covers is named, with what that leaves unchecked: its lint and type settings, its test runner's settings, its module boundaries, and known holes in its packages. It doesn't lower the level.

**What these mean:**

- **`unknown`, "couldn't be checked":** git's index is in a form the reader can't take (split or sparse, or past its limits: 256 MiB, 2 million entries, a path over 4096 bytes); then whether an environment file or a secret in the folder is in git is unknown, and it holds level 1 back. The secret scan cut short by its limits, and every check the 60-second budget left undone, are "couldn't be checked" too, and said at the top. So are a CI step the score can't read (a script it can't see into, a line over 10,000 characters) when no step is known to test, a workflow `on:` it can't read (an `*alias`), the instructions' `@` imports past 200 files or 4 MiB, a root `.gitignore` of more than 5,000 different lines, and a `.git` file that names a folder that isn't there.
- **A path from the index that would leave the repo** (empty, absolute, with an empty, `.` or `..` part, or a part Windows or macOS would read as `.git`: any case, dots, spaces or a `:stream` after it, the characters macOS leaves out such as a zero-width joiner, a short name `git~1`) is skipped and never read, and said as information. That is git's own `verify_path` with its Windows and macOS forms on everywhere. Git never writes one.
- **Not a git repo:** the folder's own files are read as if they were committed (without `node_modules`, `.venv`, builds), and that is said as information.
- **Not environment files here:** `.env.example`, `.sample`, `.template` and `.dist` copies, which hold names and no values, and documents (`.envs/README.md`); direnv's `.envrc` is information, since it more often loads settings than holds them (`make health` counts every `.env…`, `.envrc` included, as a Rekha repo needs none; that stays). Every other name `make health` counts is counted, `prod.env` and `.envs/.production/…` included.
- **Kept quick, whatever the repo holds:** no check does work that grows faster than what it reads. The secret scan reads each file's first 1 MiB, at most 20,000 files and 200 MiB, and keeps none of it; `@` imports are read once each, nearest first; the instructions' paths (at most 500, 20 said one by one) are looked up in the sorted file list; `.gitignore` is read once; a pack's patterns look only where they point. Past 60 s no check starts, and each check with a loop asks the time at every file, line or name it reads, so the score runs on by at most one of those (second review, 22 Dec). On Rekha's own repo it takes under a second.

**What it can't see:** anything only running the code would show; a secret of a shape it doesn't know, in an older commit, or in a file git ignores; a `.gitignore` rule in a sub-folder or a global ignore file (only the root `.gitignore` is read); which CI file really runs (a workflow's triggers are read, not its conditions or required checks), and the triggers of a CI that isn't GitHub's; what a script a step runs does (`./ci.sh`: "couldn't be checked").
