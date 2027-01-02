---
last_verified: 2026-12-20
---
# Deploying

No host is chosen yet, so no pipeline is written. The live site is one service on one domain that serves the API and the built React app: `pnpm install --frozen-lockfile`, `pnpm --dir frontend build` (it writes `frontend/dist`), then `node backend/config/server.ts`. To run, it needs only `frontend/dist` and what `pnpm install --frozen-lockfile --prod` installs. Node 24 runs the TypeScript as it is: the back end has no build step. The database is Postgres 17. Background jobs run as a second service from the same image: `node backend/config/worker.ts`.

Each release runs `node backend/config/migrate.ts` once, before the new version starts. The old version still runs then, so a migration leaves what it uses: drop a column in the release after the one that stopped using it.

**When a worker dies.** Later actions recover on their own: every 10 minutes the worker queues a job again for any waiting action that lost its own. An action that failed its last try, or whose provider takes no idempotency key and may have acted (`outcome_unknown`), waits for a person: `make later` lists them, and says how to settle each one. Check the provider first, then mark the action done (it happened) or retry it (it didn't; an `outcome_unknown` one needs the "checked" flag too). In production, run the same command in the worker's service: `node backend/config/later.ts`, with `--done <id>`, or `--retry <id>` and `--checked`.

**When a release adds a later action.** Release the worker first, or the two together. A worker that doesn't have an action's handler yet leaves the action to a person (`no_handler`): `make later` lists it, and its retry runs it once the new worker is up.

## Know when it is down

Give an uptime checker (many are free) these two addresses, and the owner's email to write to: nobody else says that the live site stopped.

- `/api/health` fails when the app or its database is down. It suits the host's own check of a new release too.
- `/api/health/jobs` fails when no worker is running (`no worker`) or a job waits more than 15 minutes past its time (`late`: the worker is busy, or stuck). The app itself looks fine then. A release stops the worker for a moment, so have the checker write only when it failed for 5 minutes. Don't give this one to the host's check of the app: restarting the app doesn't help.

## Uploaded files

They are in the database, and so in its backups, up to 20 MB each (`FILE_MAX_MB`). With many or large files the database grows and its backups slow down: then the owner chooses a file service, and `backend/modules/core/files.ts` is where it goes. Features stay as they are; the files already kept are copied over once.

## The nightly run

On GitHub, `.github/workflows/nightly.yml` runs every check on `main` each night (`make verify-full`) and the audit of the packages, and on Mondays `make health` too. What isn't right becomes an issue labelled `rekha-nightly`, one for each of these; it closes when the same check passes again. An issue says which check it was and how to run it again; what the check printed is in the run's log on the Actions page. In a public repo everybody can read both, so no check may print a real secret or a real person's details. It needs GitHub Actions switched on, and in a private repo it uses the plan's minutes. `make health` says when it has stopped running; GitHub itself doesn't.

**When GitHub Actions can't run it** (`docs/facts.md` › Decides says when GitHub's checks don't run on this repository), or without GitHub, the owner's own computer runs it. `make nightly-on`, run by the owner in a terminal (it refuses an agent), has the computer's own scheduler (launchd on macOS, the user's crontab on Linux) run `tools/health/nightly.py` every night at 02:23, and with `--weekly` on Mondays (or the next night, when Monday's was missed). It runs in a copy of its own on `main`, in `.rekha/nightly/` (git ignores it), brought to `main` each night; your own folder, branches and unfinished work are never touched. A Mac asleep at 02:23 runs it when it wakes; a computer switched off waits for the next night, and on Linux a missed night is skipped. It needs Docker open: when Docker is off, or the copy's setup fails, it records "couldn't run", which is neither a pass nor a failure. Where the repo is on GitHub and `gh` is signed in, it opens and closes the same `rekha-nightly` issues. Without GitHub no issue is opened: the result stays on the computer (the last 7 logs, in `.rekha/nightly/logs`). `make nightly-status` says whether it is on, when it runs next and how the last run went, and `make health` says it too, with "it stopped running" when the last run is more than two days old. `make nightly-off` takes out exactly what `make nightly-on` put in. The scheduler's entry holds only paths and the command, never a key. Whatever reaches `main`, and whatever is written into the night copy, runs on this computer every night, unattended, as you: with your `gh` login and SSH keys, and outside the agent's deny rules (only a Claude Code session reads `.claude/settings.json`), so a change merged to `main` is code your computer runs that night. The scheduler starts the copy's own `tools/health/schedule.py`, which only then brings the copy back to `main`, and ignored files in the copy (`.venv`, `node_modules`) stay from one night to the next: so anything written into `.rekha/nightly/` (by an agent too, by its full path from another folder) runs that night as well. Windows isn't set up for you: `make nightly-on` prints how to do it in the Task Scheduler. To do it by hand anywhere, have a scheduler run `uv run python tools/health/nightly.py` (with `--weekly` once a week) in an up-to-date copy of this repo on `main`, with `make setup` done there. Until the owner turns it on, nothing runs at night in such a repo.

The owner sets every value in the host's settings. Never put a value in this repo, in a doc, or in a PR. Names only:

## Required in production

| Name | What it is |
|---|---|
| `DATABASE_URL` | The host's Postgres address (starts with postgres:// or postgresql://) |

The host must give the site HTTPS, and say so in `X-Forwarded-Proto` as most do: every request that came without it is sent to the HTTPS address, and the session cookie goes over nothing else.

## Optional in production

| Name | What it is |
|---|---|
| `PORT` | The port the server listens on; most hosts set it themselves |
| `TIME_ZONE` | The product's time zone; UTC by default |
| `APP_ENV` | `production` by default where `DATABASE_URL` is set |
| `LOG_LEVEL` | `debug`, `info` (the default), `warn` or `error` |
| `DB_POOL_SIZE` | How many database connections each process may hold; 10 by default |
| `FILE_MAX_MB` | The largest upload, in MB; 20 by default |
| `API_DOCS` | `1` shows the API's description at `/api/openapi.json`; off by default |

## Local only (`make` sets them)

| Name | What it is |
|---|---|
| `APP_DB_NAME` | This worktree's database name, from its folder name |
| `APP_DB_PORT` | This worktree's database port |
| `APP_WEB_PORT` | This worktree's API port; the frontend uses this one plus 1000 |
| `ADAPTERS_FAKE` | Local runs and tests use fake outside services; production uses the real ones unless this is `1` |

Add a new name here in the same change that first reads it in `backend/config/env.ts`.
