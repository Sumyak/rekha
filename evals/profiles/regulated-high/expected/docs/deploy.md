---
last_verified: 2026-12-20
---
# Deploying

No host is chosen yet, so no pipeline is written. Everything here holds on any host that runs containers.

## What a host runs

One image (`Dockerfile`) for the API and the built React app, on one domain, with Postgres 17:

| What | Command | |
|---|---|---|
| Release step | `python backend/manage.py release` | Once for each release, before the new version starts. When it fails, the version that runs stays |
| The app | the image's own | Listens on `PORT`. It is healthy when `/api/health` answers 200, under any host name, also without HTTPS. It doesn't before the release step has run |
| The worker | `python backend/manage.py run_worker` | A service that always runs and has no address. It may run the release step too: two at once wait in line |

`make try-image` builds the image and runs all of this here. Run it after a change to the `Dockerfile`, to how the app starts, or to its settings.

The host must also:

- give the site HTTPS, and say so in `X-Forwarded-Proto`, as most do;
- wait 40 seconds between telling the app or the worker to stop and killing it;
- pass on each visitor's address. By default the app believes the last one in `X-Forwarded-For`. Look up how this host's proxy does it, and set `CLIENT_IP_HEADER` or `PROXY_COUNT` where that differs: with a wrong one nobody can sign in, or all visitors count as one for the limit on sign-in tries, and one of them can lock everybody out. Once live, type a wrong password 12 times, and sign in from another network;
- reach the database at its direct address, never through a pooler that gives each transaction another connection;
- start the app and the worker again whenever it ends, without giving up after some tries: the worker ends when the database is away;
- back the database up every day.

## Choosing a host and going live

1. Ask the owner what they have or prefer, then recommend one. Read the host's documentation as it is today: what you remember of its products, prices and files is likely out of date. It needs to run a container and a second one that never sleeps from this `Dockerfile`, a command before each release, and Postgres with backups. Record the choice (`make decision`).
2. Write the owner's steps, and the files that this host wants, if any, as its documentation has them now. The steps go into this page in place of "No host is chosen yet". If the host has an official plugin or connector for agents, use it to read and to plan.
3. What touches the live site is the owner's: the account, the keys, the values of the settings, the first release. Give them each step as a click or a command, with what they should see. No key that can change the live site belongs in this repo or where an agent can read it.
4. The owner makes sure that a backup can't be deleted with the key that runs the site, and brings one back once, as a try.
5. There is no demo data on the live site. In the app's shell there, this makes the first login and prints its password once: `python backend/manage.py add_person --email <email> --role owner --organisation "<name>" --new-organisation`. With `--email <email> --new-password` somebody who forgot theirs gets a new one.
6. Once people use it, the owner runs `/rekha:change` and says that the product is live: what agents may do by themselves depends on it.

## A release, and going back

While a release goes on, the old version and the new one run side by side on the same database. Then the owner may go back: that is the image before, released again; the database stays as the new version left it. So every change fits the version before it. When the code goes back on `main` too, its migrations stay: one that was there never changes, and a new one takes away what it added.

What that asks of a change:

- **Database:** add in one release, and take away or rename in a later one, when no version in use needs the old. A new required column has a default in the database (`db_default`): Django's own `default` is only in the new version's code, so the old version would fail on every new row.
- **API:** an open page still calls the old version's addresses. Keep them, and what they answer, for one release more.
- **Jobs:** a job that waits may be done by either version. An older worker doesn't know a new later action and leaves it to a person (`no_handler`; `make later` lists it, and its retry runs it): release what does the action first, and what asks for it in the next release.

## More than one server

Run as many of the app as you need, behind the host's load balancer: sessions, files, jobs and the count of wrong passwords are in the database, nothing is kept in a server. More workers are fine too. Keep the connections they hold together well below the database's `max_connections` (each app server one for every thread, 8 as the `Dockerfile` has it; the worker a few).

One app with separate modules is the plan, not many small services: those add network failures, versions that must fit each other and data in several places. A module that needs a bigger or another machine gets that first as its own copy of this image. Split one out only when that was measured and isn't enough, and as the owner's decision.


## When a worker dies

Later actions recover on their own: every 10 minutes the worker retries the jobs a dead worker left running, and queues a job again for any waiting action that lost its own. An action that failed its last try, or whose provider takes no idempotency key and may have acted (`outcome_unknown`), waits for a person: `make later` lists them, and says how to settle each one. Check the provider first, then mark the action done (it happened) or retry it (it didn't; an `outcome_unknown` one needs the "checked" flag too). In production, run the same command in the worker's service: `python backend/manage.py later_actions`, with `--done <id>`, or `--retry <id>` and `--checked`.

## Know when it is down

Give an uptime checker (many are free) these two addresses, and the owner's email to write to: nobody else says that the live site stopped.

- `/api/health` fails when the app or its database is down. It suits the host's own check of a new release too.
- `/api/health/jobs` fails when no worker is running (`no worker`) or a job waits more than 15 minutes past its time (`late`: the worker is busy, or stuck). The app itself looks fine then. A release stops the worker for a moment, so have the checker write only when it failed for 5 minutes. Don't give this one to the host's check of the app: restarting the app doesn't help.

## Uploaded files

They are in the database, and so in its backups, up to 20 MB each (`FILE_MAX_BYTES` in `backend/config/settings/base.py`). With many or large files the database grows and its backups slow down: then the owner chooses a file service, and its storage class goes into `STORAGES` there. Features stay as they are; the files already kept are copied over once.

## The nightly run

On GitHub, `.github/workflows/nightly.yml` runs every check on `main` each night (`make verify-full`) and the audit of the packages, and on Mondays `make health` too. What isn't right becomes an issue labelled `rekha-nightly`, one for each of these; it closes when the same check passes again. An issue says which check it was and how to run it again; what the check printed is in the run's log on the Actions page. In a public repo everybody can read both, so no check may print a real secret or a real person's details. It needs GitHub Actions switched on, and in a private repo it uses the plan's minutes. `make health` says when it has stopped running; GitHub itself doesn't.

**When GitHub Actions can't run it** (`docs/facts.md` › Decides says when GitHub's checks don't run on this repository), or without GitHub, the owner's own computer runs it. `make nightly-on`, run by the owner in a terminal (it refuses an agent), has the computer's own scheduler (launchd on macOS, the user's crontab on Linux) run `tools/health/nightly.py` every night at 02:23, and with `--weekly` on Mondays (or the next night, when Monday's was missed). It runs in a copy of its own on `main`, in `.rekha/nightly/` (git ignores it), brought to `main` each night; your own folder, branches and unfinished work are never touched. A Mac asleep at 02:23 runs it when it wakes; a computer switched off waits for the next night, and on Linux a missed night is skipped. It needs Docker open: when Docker is off, or the copy's setup fails, it records "couldn't run", which is neither a pass nor a failure. Where the repo is on GitHub and `gh` is signed in, it opens and closes the same `rekha-nightly` issues. Without GitHub no issue is opened: the result stays on the computer (the last 7 logs, in `.rekha/nightly/logs`). `make nightly-status` says whether it is on, when it runs next and how the last run went, and `make health` says it too, with "it stopped running" when the last run is more than two days old. `make nightly-off` takes out exactly what `make nightly-on` put in. The scheduler's entry holds only paths and the command, never a key. Whatever reaches `main`, and whatever is written into the night copy, runs on this computer every night, unattended, as you: with your `gh` login and SSH keys, and outside the agent's deny rules (only a Claude Code session reads `.claude/settings.json`), so a change merged to `main` is code your computer runs that night. The scheduler starts the copy's own `tools/health/schedule.py`, which only then brings the copy back to `main`, and ignored files in the copy (`.venv`, `node_modules`) stay from one night to the next: so anything written into `.rekha/nightly/` (by an agent too, by its full path from another folder) runs that night as well. Windows isn't set up for you: `make nightly-on` prints how to do it in the Task Scheduler. To do it by hand anywhere, have a scheduler run `uv run python tools/health/nightly.py` (with `--weekly` once a week) in an up-to-date copy of this repo on `main`, with `make setup` done there. Until the owner turns it on, nothing runs at night in such a repo.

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
| `CLIENT_IP_HEADER` | The header in which the host's proxy gives the visitor's address, if it has one of its own |
| `PROXY_COUNT` | How many proxies of the host's add to `X-Forwarded-For`; 1 by default |
| `PORT` | The port the app listens on; most hosts set it themselves |
| `WEB_CONCURRENCY` | How many processes each app server has, with 4 threads each; 2 by default |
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
