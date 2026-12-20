---
last_verified: 2026-12-20
---
# Deploying

No host is chosen yet, so no pipeline is written. The live site is one service on one domain that serves the API and the built React app (`backend/config/settings/production.py`), on Postgres 17. Background jobs run as a second service from the same image: `python backend/manage.py procrastinate worker`.
**When a worker dies.** Later actions recover on their own: every 10 minutes the worker retries the jobs a dead worker left running, and queues a job again for any waiting action that lost its own. An action that failed its last try, or whose provider takes no idempotency key and may have acted (`outcome_unknown`), waits for a person: `make later` lists them, and says how to settle each one. Check the provider first, then mark the action done (it happened) or retry it (it didn't; an `outcome_unknown` one needs the "checked" flag too). In production, run the same command in the worker's service: `python backend/manage.py later_actions`, with `--done <id>`, or `--retry <id>` and `--checked`.

**When a release adds a later action.** Release the worker first, or the two together. A worker that doesn't have an action's handler yet can't run it, so it leaves the action to a person (`no_handler`): `make later` lists it, and its retry (`--retry <id>`) runs it once the new worker is up. Nothing is lost; releasing the worker first means nobody has to do that. An action another worker is running is left to that worker; one a dead worker had already called a provider for is `outcome_unknown` instead, so check the provider before retrying it.

## The nightly run

On GitHub, `.github/workflows/nightly.yml` runs every check on `main` each night (`make verify-full`) and the audit of the packages, and on Mondays `make health` too. What isn't right becomes an issue labelled `rekha-nightly`, one for each of these; it closes when the same check passes again. An issue says which check it was and how to run it again; what the check printed is in the run's log on the Actions page. In a public repo everybody can read both, so no check may print a real secret or a real person's details. It needs GitHub Actions switched on, and in a private repo it uses the plan's minutes. Nothing notices when it stops running: look at the repo's Actions page now and then.

**When GitHub Actions can't run it** (`docs/facts.md` › Merge says when GitHub's checks don't run on this repository), or without GitHub, a computer that is on at night can: let its scheduler (`cron`, `launchd`, the Task Scheduler) run `uv run python tools/health/nightly.py` in an up-to-date folder of this repo on `main`, and the same with `--weekly` once a week. It needs Docker running and `make setup` done there, and for the issues `gh` signed in. Without GitHub no issue is opened: it prints the result and ends with exit code 1 when something isn't right, so have the scheduler keep the output. Until somebody sets that up, nothing runs at night in such a repo.

The owner sets every value in the host's settings. Never put a value in this repo, in a doc, or in a PR. Names only:

## Required in production

| Name | What it is |
|---|---|
| `SECRET_KEY` | Django's signing key: long, random, never reused from another site |
| `DATABASE_URL` | The host's Postgres address (starts with postgres:// or postgresql://) |
| `ALLOWED_HOSTS` | Comma-separated host names the site answers to |

## Optional in production

| Name | What it is |
|---|---|
| `CSRF_TRUSTED_ORIGINS` | Comma-separated origins (with https://) that may post forms; empty by default |
| `TIME_ZONE` | The product's time zone; UTC by default |
| `ENVIRONMENT` | A label for logs; `production` is set by the production settings |
| `DJANGO_SETTINGS_MODULE` | Production by default for `wsgi` and `asgi` |

## Local only (`make` sets them)

| Name | What it is |
|---|---|
| `APP_DB_NAME` | This worktree's database name, from its folder name |
| `APP_DB_PORT` | This worktree's database port |
| `APP_WEB_PORT` | This worktree's Django port; the frontend uses this one plus 1000 |
| `ADAPTERS_FAKE` | Local settings use fake outside services; production always uses the real ones |

Add a new name here in the same change that first reads it through `backend/config/env.py`.
