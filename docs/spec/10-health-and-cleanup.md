# 10 · Health and cleanup

A setup decays. Hooks get switched off, docs go stale, exceptions outlive their reason, and agents leave things behind: dead code, test data, open ports, notes in one person's memory. This section covers how Rekha notices, and how the mess gets cleared without a person doing it by hand.

**Where it comes from:**
- The first user's pilot: a no-AI watchdog, a second-check job, and a list of leftovers found too late.
- OpenAI's harness write-up (Feb 2026): a weekly "garbage collection" session, and background agents that compare the code with the team's written principles and open small fix PRs. Cleanup has to grow as fast as code generation does.
- Factory's Agent Readiness: a score in levels, with the fix for each gap.

## Two parts

| Part | Runs | AI? | Does |
|---|---|---|---|
| `make health` (and `/rekha:health`) | `make health` weekly in the nightly job; `/rekha:health` when the owner asks | `make health`: no. `/rekha:health` runs it, explains and offers fixes | Is the setup still true? A level, scores by area, a worst-first list with fixes |
| The nightly job | Every night, in CI, or a local scheduler when CI can't run | Mostly no | Full verify, audits, the watchdog, the cleanup sweep, re-checks |

## Health levels

One level for the repo, so "can we let agents run unattended?" has a plain answer. Each level needs the ones below it.

| Level | Name | Means |
|---|---|---|
| 1 | Guarded | Hooks and deny rules installed and unchanged; the server-side guards this profile calls for are on. Ones the GitHub plan can't provide (e.g. branch protection on a free private repo) count as "not available", with pre-push and the nightly run as the floor |
| 2 | Verified | `make verify` passes within its time budget; every planted violation is still caught; no rule matches zero files |
| 3 | Current | Docs within their `last_verified` limit; the API client is fresh; dependencies audited; no expired exceptions; AGENTS.md under its line limit and every path in it exists |
| 4 | Ready for unattended | The role-split test passes; the box really starts isolated; budgets, caps and the watchdog are on |

**Unattended agents start only at level 4** (section 07). If the level drops, the scheduler pauses them and tells the owner why.

## What `health` checks, by area

The areas from section 02, plus:

- **Security:**
  - cooldown and lockfile settings in place;
  - open CVE exceptions and their expiry dates;
  - the last audit's date;
  - outside skills still at their pinned commit.
- **Containment:**
  - the role-split test;
  - no keys in files agents can read;
  - the box isolated;
  - wrapper scripts used rather than the raw commands (from their logs).
- **Speed:** each verify level's time, and slow or often-blocking hooks, both as trends.
- **Knowledge:**
  - how many "learned, not yet a rule" notes are waiting;
  - how many parked questions are past their reminder date.

Each finding has the same shape as a check's error: what's wrong, where, and the fix.

## The nightly job

1. **`make verify-full`.** On failure it files one issue. A failure that's already open is updated, not duplicated.
2. **Audits** at the strictness level's pace: CVEs, outside skills drift.
3. **The watchdog.** No AI, so it works when the AI doesn't. It checks:
   - schedulers alive;
   - the age of the last successful run;
   - error words in the run logs;
   - stale locks;
   - tasks waiting on the owner for more than 7 days (set in the profile).

   It alerts, repeats while the problem stays, and says "fixed" when it clears.
4. **Re-checks.** Anything an agent marked fixed in the last week gets its acceptance test or planted violation run again.
   - A watermark file records where the last run stopped.
   - Findings are deduplicated before filing, and each one points exactly where to look.
5. **The cleanup sweep** (below). It reports. It doesn't fix at night.

## Cleanup: what gets left behind

| Kind | Found by | What happens |
|---|---|---|
| Dead code, unused dependencies | vulture, deptry; knip on the frontend | Listed. The weekly cleanup agent opens small PRs |
| Feature flags past their removal date *(if production)* | A date on each flag | Listed; a PR removes the flag |
| TODOs with no task or a past date | A lint rule (ruff's TODO rules; ESLint on the frontend): every TODO needs a task id or a date | Listed |
| Merged branches, stale worktrees, test databases, stopped containers | Git and Docker queries | Removed locally; remote branches listed, not deleted |
| **Leftovers outside the repo:** test data, an open database proxy, a temporary key, a one-off job | **The cleanup ledger,** `docs/cleanup.md` | See below |
| Expired exceptions (CVE, cooldown, overrides) | Their expiry dates | Listed; the check they excused starts failing again on its own |
| Knowledge in the wrong place: one person's agent memory, chat, a temp folder | The handoff notes and "learned" list | Moved into the repo's docs, or turned into a check |

**The cleanup ledger.** Anything an agent or a person creates outside the repo for a while gets a row in `docs/cleanup.md` at the moment it's created:
- what it is;
- where it is;
- who made it;
- the remove-by date.

`health` lists overdue rows. Agents never delete anything in production; they remind the owner. Leftovers like these are easy to forget for days when nothing records them.

## The weekly cleanup

Once a week, after the nightly job:

1. **The cleanup agent** opens at most 3 small PRs, one kind of cleanup each.
   - It doesn't touch a critical module unless the safety reviewer is on that PR.
   - It never deletes data.
   - A person merges.
2. **The "learned, not yet a rule" list** gets triaged. Each note becomes one of:
   - a check (preferred);
   - a trap line in AGENTS.md;
   - nothing, with a reason.
3. **Docs past their `last_verified` limit** each get a task: re-check against the code, or delete.
4. **One report,** in the report style:
   - the health level and what moved;
   - the PRs opened;
   - what needs the owner.

   At most 15 lines, readable in a few minutes.

## What Rekha writes for this

| File | What |
|---|---|
| `.github/workflows/nightly.yml` | The nightly job; a local scheduler script for when CI can't run |
| `make health` (`tools/health/`) | The health checks, in the repo, runnable without the plugin; `/rekha:health` calls it |
| `tools/watchdog/` | The no-AI watchdog and its alert route (issue, email or chat, from the interview) |
| `docs/cleanup.md` | The cleanup ledger |
| `docs/handoffs/learned.md` | Lessons waiting to become a check, a trap or nothing |
| A TODO lint rule | Every TODO has a task id or a date |

## Decided

- Watchdog alerts go to a GitHub issue by default; email or chat if E8 names one (R022).

## Addition (2026-12-19, plan 06 T2-T4): levels 1 and 2 are built

`make health` checks levels 1 and 2. Nothing checks level 3 yet (docs, dependencies, exceptions, the decisions and agents' picks since the owner last looked, overdue cleanup rows), so no repo reaches it; the report says "no check for it is built yet". Level 4 is not in v0, and there is no nightly job.

**Level 1, Guarded.** All of these must hold:

- **Rekha's files are as it wrote them**, links and modes included, or a decision on record covers the change. The manifest itself isn't taken at its word: its history on the branch must account for every entry, by a render or by a decision (the next addition says what counts as one; rendering again with a newer Rekha and the same profile can't be told from a hand edit, so the upgrade command, when it is built, must write the new `rekha_version` into the profile).
- **The hooks are the ones that run.** `.claude/settings.json` names Rekha's hooks for every tool they must see, nothing switches hooks off (the repo's settings, the local ones, or the person's own), and git's hooks are installed where git looks. A decision that recorded an edit doesn't excuse a hook that no longer runs.
- **They stop what they must.** The guard's planted tool calls go through the repo's own hook scripts, in a throwaway copy of the repo.
- **The guard's settings** have every active rule, the deny rules cover the secrets list, and `CLAUDE.md` sends each session to `AGENTS.md` and `docs/facts.md`.
- **GitHub's side**, read with `protect.py --check`: every protection the profile calls for, required checks that have really run, CODEOWNERS, and an agent account without admin rights. What an admin can still do is said every time.

**Level 2, Verified.** Every rule in force has its capability, its proof, and a planted violation that was caught in a run now; a behaviour rule's tests ran at each way in; no rule's paths match nothing. `make verify` passes, in under 10 minutes. Prose-only rules and pending ones are listed every time.

**Not part of a level:** verify runs a quarter slower than the ten before, and hooks that are slow or stop more than one call in five.

**What these mean:**

- **`unknown`, "Couldn't be checked",** is a status of its own (agent pick): Docker is off, `gh` isn't signed in, the folder isn't set up. It isn't a failure, and it holds the level back as one does. A `make verify` that ends "NOT FINISHED" is this, not a failed level.
- **No GitHub repo, or a protection the GitHub plan doesn't have,** is "Not applicable": level 1 can be reached, and the report says what that leaves (the hooks on this computer). There is no nightly run behind them, whatever "Health levels" above says, until that job is built.
- **`make verify`** is run by health itself. With `--reuse-verify` the newest logged run at this commit answers instead, if it was `verify` or `full`, passed, and the files were clean then and are now. An exit code alone is no pass: the run must be in verify's own log.
- **Not seen from here:** whether the owner has trusted the folder in Claude Code (until then it leaves the repo's hooks out). Health says when no real session has called the hooks yet. That, and a main no server holds, stand in the top lines ("This level doesn't cover: …"), since an owner may read no further. And the logs in `.rekha/logs` are the computer's own: they can speed an answer up, so a check that decides something for others (CI) doesn't use `--reuse-verify`.

## Addition (2026-12-19, plan 06 T2-T4, the adversarial review): what would have passed, and what still can

The review tried to get level 1 or 2 from repos whose guard was off or whose checks were red. These passed and now hold the level back:

**Level 1**

- **A rewritten manifest is explained by a decision or by new answers, nothing else.** New answers are a changed profile as the manifest records it, not a changed file (a line added to it explains nothing), and one change explains one rewrite. Rekha's programs (the guard, the checks, the hook scripts, verify's steps, the pre-commit config) are the same for every answer, so only a new `rekha_version` or new tool versions in the profile explains a change to them. A decision that a later one replaced covers nothing any more. Every commit is read, and a clone without its whole history is "couldn't be checked".
- **A profile that was changed and not rendered** fails: the guards in place are not the ones it asks for.
- **The rules every repo has** (R-SECRETS, R-GIT, R-TESTS, R-GEN, R-DEPS, R-DONE) are expected whatever the rule list says.
- **A hook entry is as Rekha writes it.** `async`, `if`, another command, a shorter time limit than the guard's own, or a missing `onFailure` lets calls through while the entry still names the guard. A decision doesn't excuse it.
- **The settings Claude Code really reads** (source: [its settings docs](../research/sources.md)): in a worktree the local settings are the main folder's, and an organisation's managed settings count, with `allowManagedHooksOnly`, which leaves the repo's hooks out. A settings file that can't be read is "couldn't be checked". A setting that steps past git's hooks (`SKIP`, git config by environment) fails, and its value is never shown.
- **Git's hooks are exactly what pre-commit installs,** with the repo's own Python and config, not only a file that names pre-commit.
- **Nothing is loaded in place of Rekha's files:** a `GNUmakefile`, a package folder or a compiled module beside one of the guard's modules, a cached copy that wasn't made from its source.
- **The planted tool calls go through every tool the hook is asked about,** so a guard that lets one kind of tool through (searches, notebooks, a background command) is seen even when a decision covers the change.

**Level 2**

- **`verify.own-settings`:** `make verify` reads Rekha's settings. A `pytest.ini`, `ruff.toml`, `pyrightconfig.json` or the like that is read instead, and a `conftest.py` that can leave tests out or change their results, fail unless a decision on record names the file. The steps that run the checks and the Python tests must be there, decided or not.
- **`--reuse-verify`** isn't taken when git is told to hide files on this computer only (`.git/info/exclude`, a personal ignore file): the logged run may not have seen them.

**What health still can't see** (it guards against a careless or misled agent, not against someone who sets out to fool it on a computer they control):

- someone who writes a new `rekha_version` into the profile together with a changed guard and manifest, or rewrites the branch's history;
- a decision written without the owner having said yes (R035: the pull request is where the owner sees it), and what a decided change to the guard lets through that no planted call tries;
- health's own files, replaced: it can't vouch for itself, so CI and the pull request's review are what cover `tools/health`;
- a forged line in verify's log, with `--reuse-verify`;
- fewer tests through a file that is the team's own (`frontend/vitest.config.ts`, a test deleted before it was ever committed);
- a Claude Code started with its own settings (`--settings`), or settings an organisation sends from its server.

## Addition (2026-12-19, plan 06 T5): level 3 is built

This replaces "Nothing checks level 3 yet" in the first addition of this date.

**Level 3, Current.** Levels 1 and 2 hold, and all of these too:

- **The rulebook:** AGENTS.md is under its line limit and every path it names exists; `docs/facts.md` is there, within its limits and with its ten headings (R050). Whether a fact is still true, no check can say.
- **The docs:** each page in the product, spec, glossary, deploy and rules docs has a `last_verified` date that is no older than `doc_fresh_days` in the profile (90 without one). No date, a date that can't be read and one still to come all fail.
- **The app's API client** is what the backend's API makes now.
- **Installed packages** are the ones `pyproject.toml` and `frontend/package.json` pin, and Python and Node are the profile's.
- **The files are the profile's:** no profile changed since the last render.
- **Security:** every known hole in a locked package is fixed or has an exception that still counts; no exception is past its date, unfounded or left for a rule that takes none; the cooldown and the lockfiles hold; the outside skills are byte for byte what was pinned, with nothing added to their folders, and only another version of Rekha pins another commit.
- **Containment:** no role in `.rekha/roles.toml` reads untrusted text and can also reach production data and act on it; an agent's session holds no production address or login; no environment file is in git (`.env` and what begins with it, in any case and as a folder too, and `prod.env`), and no secret is in a file git holds or would take.
- **The development setup:** no two working copies of the repo on this computer share their ports or database.

**Listed, and never part of a level:** lessons and parked questions that wait, feature plans whose done items may not hold any more, later actions that need a person (in this computer's own database, never production's), the decisions merged since the owner last looked, and what agents chose where the spec didn't say (R068).

**What these mean:**

- **An audit that couldn't run** is "couldn't be checked". Without a network, the last audit answers for 7 days, if the lockfiles hold exactly what it read (their dates say nothing), and today's exceptions are what count. A recorded report that somebody hands to the audit never counts as one. The scanner gets no settings from the repo: an `osv-scanner.toml` beside a lockfile, which it would read by itself, could switch off a package without an exception.
- **The owner's mark.** `make health SEEN=1` says "I have read what this lists". A decision that was changed or taken out of main since is listed again, and says so. The mark is a commit of main, kept outside the repo (`~/.rekha/`), so that a decision with a low number that is merged late is still listed, and every working copy shares it. It moves only after a whole report was printed. Without one, or when that commit left main's history, the last 14 days are listed and the report says why. Agents can't set it (section 05).

**Not built, and said so here:**

- The reader of production's later actions. Production reads are off (R062, R064), so nothing can be listed from there.
- Overdue rows of `docs/cleanup.md`, the TODO rule, and the sweep: v0.1. `docs/cleanup.md` says that nothing checks it yet.
- The box's isolation, and wrapper scripts used rather than raw commands: level 4.

**What level 3 can't see:**

- a page whose `last_verified` date was moved without anyone reading the page;
- a hole nobody has reported yet, or one in a program that is in no lockfile (Docker images, the computer itself);
- a secret in an older commit, or in a file git ignores; a password made of plain words, in a file that isn't an environment file;
- variables of a session that isn't running: in the owner's own terminal it says so, and an agent's session is what can answer.

## Addition (2026-12-19, plan 06 T6): the nightly run is built, in part

This replaces "there is no nightly job" in the first addition of this date and "There is no nightly run behind them" in it. Steps 1 and 2 of "The nightly job" above are built, and `make health` weekly. Steps 3 to 5 (the watchdog, the re-checks, the cleanup sweep), the weekly cleanup and level 4 are v0.1: nothing in the repo stands in for them.

**What runs.** `.github/workflows/nightly.yml` runs `tools/health/nightly.py` every night at 02:23 UTC, on main:

| Issue | What | When |
|---|---|---|
| `nightly-verify` | `make verify-full` | Every night |
| `nightly-audit` | The audit of the locked packages (R-CVE) | Every night at High, Mondays at Low. At Medium each pull request does it, and Monday's `make health` |
| `weekly-health` | `make health MIN_LEVEL=3`, the outside skills' drift included | Mondays |
| `nightly-setup` | The run couldn't start: its setup failed | When that happens |

The workflow's "Run workflow" button runs all of it.

**One issue for each.** It has the label `rekha-nightly` and says in plain words what is wrong and the one thing to do: the failed step or the health checks by name, the command that runs it again, the commit, and a link to the run. While it stays, the same issue gets a dated comment; when the same check passes, it gets "Fixed" and closes.

**Nothing a check printed goes into an issue:** no end of the log, no finding's words, no error. In a public repo the issues are public, and plan 06's "log tails, passed through the redacting patterns" didn't hold: of 18 made-up secrets and personal details, 16 came through the filter (a password in a failed assertion or split by colour codes, a token over two lines, an email address, a phone number, a name, a home folder). So the filter is gone. The log stays with the run: on GitHub's Actions page, which in a public repo is public too, as each pull request's is.

**What these mean:**

- **A run that couldn't finish** (Docker, a download, the time limit) is told as that: neither a failure nor a pass. It never closes an issue.
- **GitHub that couldn't be told** ends the run with an error, also on a night when all passed: an open issue may be out of date then.
- **The workflow can write issues and nothing else.** The checks run the repo's own code and aren't handed that right. A program among them that goes looking on the same machine could still find it, and could write issues with it, nothing more.
- **Only a run on main writes issues,** since they are about main. "Run workflow" pressed for another branch prints its result; it opens and closes nothing.
- **Monday's health gives no level.** GitHub shows its protection of main only to an admin, and the workflow isn't one. What it can't see there is said, not filed each week; a protection that is seen to be off would be filed. The level is for the owner's own `make health`.
- **An agent's run** of the script prints the result and writes nothing on GitHub.

**A repo without GitHub has no nightly run.** The file is there and nothing starts it. `docs/deploy.md` says how a computer's own scheduler can run the same script; it then prints the result and ends with exit code 1 when something isn't right, and opens no issue.

**What it can't see:**

- that it stopped running. Actions switched off, a plan out of minutes, or a public repo without a commit for 60 days end it in silence. That is the watchdog's, in v0.1; until then the Actions page shows the last run;
- a job GitHub itself stops (its time limit, a lost machine): no issue is opened, and GitHub marks the run red;
- a protection of main that was switched off: the owner's own `make health` sees that.

## Addition (2026-12-20, R086): where GitHub's checks don't run

With `identities.github_checks: false` in the profile:

- **`ci-runs` is "Not applicable": run by `make merge`,** with the command that stops the red marks. It no longer looks for runs that can't be there.
- **`server-side` is "Not applicable"** and says what that leaves: GitHub stops no push and no merge; `make merge`, the pre-push hook and the agent's hooks are the gate, and a person can step past all three.
- **`agent-not-admin`** with no agent account recorded is information, with what one account can't stop (section 07). With one recorded it checks as before.
- **The nightly run** doesn't happen on GitHub. `docs/deploy.md` has the way to run it from a computer's own scheduler.
- **The pre-push hook** runs its local checks and says nothing of GitHub; `push.py`'s last line names what comes next in either case.

## Addition (2026-12-21, R045, R046): auto memory off, and the wiring gap at Medium

Recorded with plan 08 T14; built in plan 08 T9 and T11 (pull requests #12, #14) and plan 06.

- **Knowledge in the wrong place: auto memory is off.** Claude Code's auto memory keeps notes on one computer, outside the repo, where no other session or person sees them. Every rendered repo switches it off in `.claude/settings.json` (`autoMemoryEnabled: false`), at every level (R045). What a session learned goes in its handoff note or the "learned" list, as before.
- **`rules.wiring-gap`, at Medium only,** lists each behaviour rule tested by its table alone, not through every way in, with the ways in that could skip it. It is information, never a failure: at Medium that is allowed (R046), and the fix is the wiring tests the `add-check` skill describes. At High the same gap fails `make verify` (section 05's addition of this date).
- The other findings plan 08 added (the facts file's limits, the `CLAUDE.md` contracts, feature plans, later actions that need a person) are in this section's plan 06 additions.

## Addition (2026-12-21, R099): the night run on the owner's computer

This replaces "A repo without GitHub has no nightly run" in the plan 06 T6 addition above, and R086's "`docs/deploy.md` has the way to run it from a computer's own scheduler": the repo sets that scheduler up itself, on one command the owner types. Nobody asked the owner about it: the agents picked all of it, with the owner's word that the rest of the work should go on ("none asked", R099).

- **`make nightly-on`** (`tools/health/schedule.py on`) puts one entry in this user's own scheduler: on macOS a LaunchAgent in `~/Library/LaunchAgents`, loaded with `launchctl bootstrap gui/<uid>` (`launchctl load` where that fails); on Linux one line of the user's crontab, marked `# rekha-nightly <label>`, with every other line left exactly as it was (a crontab that can't be read is never written). The label is the folder's name and a short hash of its path, so two folders never share one. On Windows nothing is installed: it prints how to set the same run up in the Task Scheduler and ends with exit code 2. Turning it on twice leaves one entry.
- **Which repo.** One night run for a repo, whichever of its folders turns it on: it belongs to the repo's main folder (the first `git worktree list` names), so an agent's worktree sees the same one, and a second `make nightly-on` from another folder replaces the entry instead of adding one.
- **When.** Every night at 02:23, local time. Mondays it adds `--weekly` (the audit at Low, and `make health`), and so does the next run when Monday's weekly part didn't run, or none has yet. A Mac asleep at 02:23 runs it when it wakes; a computer switched off waits for the next night; cron skips a night it missed. One run at a time.
- **Where.** Never in the owner's folder. A git worktree of its own at `.rekha/nightly/<name>-<hash>-night`, which git ignores (the new `.gitignore` line, and a `.gitignore` of its own inside `.rekha/nightly/` for repos made before it). Each night it is checked out, with no branch, at `origin/main` as just fetched (only that remote-tracking branch moves; when the fetch fails, the run says it used the last one fetched), or at this computer's `main` without a remote, and what the last run left there is cleaned away (ignored files, the installed packages, stay). Every git command of the refresh runs in the copy, and only once git, stopped from looking above the night folder (`GIT_CEILING_DIRECTORIES`), finds the copy itself there: a copy that lost its `.git` file is made again, never refreshed by a git that walked up into the owner's folder. No variable that points git at another repo, index or setting (`GIT_DIR`, `GIT_INDEX_FILE`, `GIT_CONFIG_*` and the like, from the owner's shell or a hook) reaches any command it runs, and a copy that is a link is taken away itself, never followed or read through. The owner's branches, their working tree and their uncommitted work are never touched. Only the copy's own entry in the repo's list of worktrees is ever removed (never `git worktree prune`, which takes every missing one). There it runs `tools/setup.py --no-hooks` (git's hooks are shared by all of a repo's folders and stay as the owner's folder installed them: hooks run by the copy's Python would break once the copy is gone), then `uv run python -P tools/health/nightly.py`, and stops the copy's own database after. The copy's database and Docker project come from its folder's name (`tools/worktree_env.py`), never from the environment `make` exports for the owner's folder; every docker command names that project and the copy's folder, and the steps run without the owner's `COMPOSE_*` and `APP_*` variables. A run the scheduler stops (a logout, `make nightly-off`) stops what it started and is recorded as broke off.
- **What it records.** The output goes to `.rekha/nightly/logs/` (the last 7 are kept) and the result to `.rekha/nightly/last.json`: passed; not right (with the lines `nightly.py` said); couldn't run, when Docker isn't running or the copy's setup failed (neither a pass nor a failure, as R081; a failed setup is also told to GitHub as `nightly-setup`, as the workflow does); or broke off (stopped after 3 hours, or an error).
- **Issues.** On GitHub with `gh` signed in as the owner, the run opens and closes the same `rekha-nightly` issues as the workflow: `nightly.py` now takes a checkout with no branch at the exact commit of main (GitHub's when there is a remote, else this computer's) as main. Without GitHub nothing is filed and the result stays on the computer.
- **`make nightly-status`** says, in plain words, whether it is on, when it runs next, and how the last run went, with its log; and what isn't right: the scheduler no longer holds the entry, `uv` is no longer where it was found, or the copy is gone (then: run `make nightly-on` again).
- **`make health`** lists `jobs.night-run` as information, never part of a level, and reads only `.rekha/nightly` (never the scheduler): where nothing else runs every check at night (GitHub's checks don't run here, or no GitHub), that the night run is off with `make nightly-on` as the fix; when it is on, wherever the repo is, the last run's result; and "it stopped running" when the last run, or the turning on with no run since, is more than two days old. A copy that is gone is said at once; a run that is going is said as going, not as one to look into. A computer that is off or asleep every night looks the same; the words say so.
- **`make nightly-off`** takes out exactly what `make nightly-on` put in (the entry, and the record of it), the night copy and the copy's own database, and the database only when Docker says the copy made it (as `make db-reset` checks): one another folder made is left, and the words say so; the logs stay. Twice is no error. On and off wait for a run that is going: they say so and change nothing.
- **Who.** On and off change the computer outside the repo, so they are the owner's, like `make db-reset`: they need a terminal, the script refuses a coding agent by the same test (its variables, the programs above it), loaded from the script's own repo (they take no `--root`), and refuses when that test can't be loaded; `.claude/settings.json` denies agents `make nightly-on`, `make nightly-off`, the script by its path (`health/schedule.py`), as a module (`health.schedule`), or with `on` or `off` after it (`schedule.py on`, `schedule.py off`, either last on the line), run through `run_path`, and `launchctl`, `crontab`, `LaunchAgents`; another file named `schedule.py` (a product's own) and the script's tests stay open and edits in `~/Library/LaunchAgents`. `make nightly-status` is open to anyone. The init skill's report, and the health skill where it is off, offer the owner the command to type.
- **What the entry holds.** Only paths and the command: `uv` by the absolute path found when it was turned on (a scheduler's PATH is short), the Python version, the copy's own `schedule.py`, and the PATH of that moment (absolute folders only, and none inside the repo or its worktrees, an activated environment or the pinned pnpm's), so Docker and Node are found. No other variable of the owner's shell goes in, so no key or token does. A folder whose path holds a control character is refused. A crontab's other lines stay byte for byte. If `uv` moves, status and health say so: turn it on again.
- **What it runs as.** Whatever reaches `main`, and whatever is written into the night copy, runs on this computer every night, unattended, as the owner: with their `gh` login and SSH keys, and outside the agent's deny rules (only a Claude Code session reads `.claude/settings.json`), so a change merged to `main` is code the owner's computer runs that night. The scheduler starts the copy's own `tools/health/schedule.py`, which only then brings the copy back to `main`, and ignored files in the copy (`.venv`, `node_modules`) stay from one night to the next: so anything written into `.rekha/nightly/` (by an agent too, by its full path from another folder) runs that night as well.

**What it can't see:** a computer that is never on at night (health says "it stopped running" after two days, and can't tell why); Docker Desktop that is never open at night ("couldn't run" each night); a login keychain or SSH agent the scheduler can't reach (the fetch fails, and the run says it used main as last fetched); an entry the owner removed by hand while `.rekha/nightly/installed.json` stays (status sees it; health only by the age of the last run). No real scheduler was used in the tests: they run against a HOME and stand-ins for `launchctl` and `crontab` of their own.

## Addition (2026-12-21, R100): the readiness score, for a repo Rekha didn't set up

`rekha health --repo <path>` (section 02's addition of this date) gives a repo Rekha didn't set up the same kind of answer as `make health`: one level, scores by area, and a worst-first list where each finding says what is wrong, where, and its one fix. It reads files and nothing else, so a level here says what is set up, not that it works. The plan is `docs/plans/v0.1/readiness.md`; all of it is the agents' picks (R100).

**The levels, read from the files git holds.** The same rule as `make health`: a level is reached when nothing at it or below fails or couldn't be checked and a check at it passed.

| Level | Here it means |
|---|---|
| 1 Guarded | Agent instructions with something in them once their `@` imports are read (`AGENTS.md`, `CLAUDE.md` or `.claude/CLAUDE.md`), and Claude Code reads them (an `AGENTS.md` alone it doesn't); `.claude/settings.json`'s `Read(…)` deny rules cover both `.env` and `.env.*`, and it has a PreToolUse hook with a command; a commit-time check is committed (pre-commit, husky, lefthook, `.githooks/`, or husky's or simple-git-hooks' settings in `package.json`); a GitHub workflow whose `on:` key names `pull_request` (`pull_request_target` alone runs the base branch's code, so it doesn't count), or another CI's file; no environment file in git, `.gitignore` keeps `.env` out, and no secret-looking value (a private key, a token of a known shape) is in a tracked file |
| 2 Verified (wired) | One test command (a `test`, `verify` or `check` target of `make`, `just` or `task`, a real `test` script in `package.json`, pytest's settings, tox or nox, or `go test ./...` and `cargo test`, which a Go or Rust repo has by itself); a pull-request CI step runs the tests (a test runner such as `pytest`, `vitest`, `jest`, `mocha`, `tox`, `rspec`; a `test`, `tests`, `verify` or `check` target or script of `make`, `just`, `npm`, `pnpm`, `yarn` or `bun`; or a language's own, such as `go test`, `cargo test`, `mvn verify`; wrappers such as `uv run`, `npx`, `python -m` and `docker compose run` are looked through, with their options; a program is known by its file's name, so `vendor/bin/phpunit` counts; `echo test` and `test -f` aren't tests; a step it can't read makes it "couldn't be checked", never a fail; a reusable workflow of the repo's own is followed one level, one in another repo is "couldn't be checked"); each manifest has its lockfile beside it or above it (a `go.mod` that requires nothing needs none); the matching pack's checks |
| 3 Current | `AGENTS.md`, `CLAUDE.md` and `.claude/CLAUDE.md` under 100 lines, and every path they name in backticks exists (except what a build or an install makes, or the root `.gitignore` ignores); a README; a decision log (a `decisions`, `adr` or `decision-records` folder, `DECISIONS.md`); Renovate (any of its files, or its key in `package.json`) or Dependabot |
| 4 | Not checked |

**Always said at the top ("This score doesn't cover"):** whether the tests and checks pass and the hooks stop what they must (nothing is run); whether GitHub protects `main` (no network: the repo's Settings › Branches); whether the lockfiles match the manifests, and known holes in the packages; whether the docs are still true; secrets in older commits, in files git ignores, past the first 1 MiB of a file, or of a shape the scan doesn't know. And, when it happens: that the secret scan stopped short, or that the score ran out of time.

**Stacks.** Core names a stack from its manifests (`package.json`, `pyproject.toml` with `[project]`, `go.mod`, `Cargo.toml`, `Gemfile`, `composer.json` and the like, at most two folders down, never in `node_modules`, `vendor`, `third_party`, `fixtures`, `testdata` or `examples`) and knows each manifest's lockfiles. Everything else stack-specific is a pack's (section 06's addition of this date). A stack no matching pack covers is named, with what that leaves unchecked: its lint and type settings, its test runner's settings, its module boundaries, and known holes in its packages. It doesn't lower the level.

**What these mean:**

- **`unknown`, "couldn't be checked":** git's index is in a form the reader can't take (split or sparse, or past its limits: 256 MiB, 2 million entries, a path over 4096 bytes); then whether an environment file or a secret in the folder is in git is unknown, and it holds level 1 back. The secret scan cut short by its limits, and every check the 60-second budget left undone, are "couldn't be checked" too, and said at the top. So are a CI step the score can't read (a script it can't see into, a line over 10,000 characters) when no step is known to test, a workflow `on:` it can't read (an `*alias`), the instructions' `@` imports past 200 files or 4 MiB, a root `.gitignore` of more than 5,000 different lines, and a `.git` file that names a folder that isn't there.
- **A path from the index that would leave the repo** (empty, absolute, with an empty, `.` or `..` part, or a part Windows or macOS would read as `.git`: any case, dots, spaces or a `:stream` after it, the characters macOS leaves out such as a zero-width joiner, a short name `git~1`) is skipped and never read, and said as information. That is git's own `verify_path` with its Windows and macOS forms on everywhere. Git never writes one.
- **Not a git repo:** the folder's own files are read as if they were committed (without `node_modules`, `.venv`, builds), and that is said as information.
- **Not environment files here:** `.env.example`, `.sample`, `.template` and `.dist` copies, which hold names and no values, and documents (`.envs/README.md`); direnv's `.envrc` is information, since it more often loads settings than holds them (`make health` counts every `.env…`, `.envrc` included, as a Rekha repo needs none; that stays). Every other name `make health` counts is counted, `prod.env` and `.envs/.production/…` included.
- **Kept quick, whatever the repo holds:** no check does work that grows faster than what it reads. The secret scan reads each file's first 1 MiB, at most 20,000 files and 200 MiB, and keeps none of it; `@` imports are read once each, nearest first; the instructions' paths (at most 500, 20 said one by one) are looked up in the sorted file list; `.gitignore` is read once; a pack's patterns look only where they point. Past 60 s no check starts, and each check with a loop asks the time at every file, line or name it reads, so the score runs on by at most one of those (second review, 22 Dec). On Rekha's own repo it takes under a second.

**What it can't see:** anything only running the code would show; a secret of a shape it doesn't know, in an older commit, or in a file git ignores; a `.gitignore` rule in a sub-folder or a global ignore file (only the root `.gitignore` is read); which CI file really runs (a workflow's triggers are read, not its conditions or required checks), and the triggers of a CI that isn't GitHub's; what a script a step runs does (`./ci.sh`: "couldn't be checked").
