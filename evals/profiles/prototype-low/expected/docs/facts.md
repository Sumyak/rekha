# Setup facts

Written from `.rekha/profile.json`, never by hand. To change an answer, the owner runs `/rekha:change`, or you run `rekha change` on their words (both come with Rekha's plugin).

## Decides

- The owner decides what the product does; reach them in the session. Spec gaps that add or change behaviour: decide, and say so on the spec page and in your report. Work comes from GitHub issues. Reports: plain words, no code or jargon.
- An agent merges its pull request once every check passed on it.
- Stage: prototype. What you build is on when it ships: no new switch, nothing off by default.

## Ask first, and wait for a yes

- a change that alters or deletes data already stored (adding a table, a column, an index or a protection needs no question)
- new spending, or a new outside service that gets people's data
- messages to real people, and their wording
- a change to a setup answer, like one on this page

## The owner does these, never an agent

- anything on the live system
- deleting a database

## At stake

**What is at stake now:** nothing yet. `make health` says when that changed and what to add.

## Never
- `R-NEVER-1`: Never call the slot-calendar service outside the bookings module
- `R-NEVER-2`: Never promise a collection time the shop hasn't confirmed
- `R-NEVER-3`: Never take a booking for a time that has passed
- `R-SECRETS`: Never read `.env` files or print secrets
- `R-GIT`: No force-push, no `--no-verify`, no commits to main
All of them, with their checks: `docs/rules.md`.
