# Setup facts

Written from `.rekha/profile.json`, never by hand. To change an answer, the owner runs `/rekha:change`, or you run `rekha change` on their words (both come with Rekha's plugin).

## Decides

- The owner decides what the product does; reach them in the session. Spec gaps that add or change behaviour: ask, with your pick. Work comes from GitHub issues. Reports: plain words, no code or jargon.
- The owner merges every pull request; an agent never does.
- Stage: pilot. What you build is on when it ships: no new switch, nothing off by default.

## Ask first, and wait for a yes

- a change that alters or deletes data already stored (adding a table, a column, an index or a protection needs no question)
- new spending, or a new outside service that gets people's data
- messages to real people, and their wording
- a change to a setup answer, like one on this page

## The owner does these, never an agent

- merging
- anything on the live system
- deleting a database

## At stake

**What is at stake now:** real people's data, health or children's data, modules where a mistake is costly (`orders`, `payments`). So every behaviour rule is also tested through each way in, new package releases wait 7 days, and packages are never built from source.

## Never
- `R-NEVER-1`: Never call the payment provider outside payments
- `R-NEVER-2`: Never change a signed agreement
- `R-NEVER-3`: Never send an order reminder after 9 pm
- `R-SECRETS`: Never read `.env` files or print secrets
- `R-GIT`: No force-push, no `--no-verify`, no commits to main
All of them, with their checks: `docs/rules.md`.
