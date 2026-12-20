Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render.

## Product
Shelf Booking. What it is, and for whom: `docs/product.md`.

## Decides
- The owner decides what the product does; reach them in the session. Spec gaps that add or change behaviour: decide, labelled as an agent default (spec page, PR); a gap is never a question. Work comes from GitHub issues. Reports: plain words, no file paths (`For the record:` aside), code or jargon.
- When instructions disagree: a rule in `docs/rules.md` or a fact here beats a skill or an `AGENTS.md` line; a current decision beats an older spec line; anything else, ask the owner.

## Merge
An agent merges after every check and review passes, only with `python3 tools/guard/wrappers/merge.py <pr> --decision <id>`, with the owner's grant (a decision that names `merge.py`); never the raw merge command. No GitHub repository is recorded.

## Stage
Prototype. Done means what you build is on when it ships: no new switch, nothing off by default.

## Level
Low. No critical modules.

## Ask first
Never without the owner's yes, recorded as a decision: Deleting anything; an outside service the owner hasn't named.

## Reviewers
- `spec-reviewer`: Every PR.

## Limits
No questions on spec gaps (Decides); approvals are asked whatever the count. CI: hand back after 2 rounds of fixes. Size: about 400 changed lines per PR (generated aside), or split it. Screenshots: 390 px (phone), then 1280 px (desktop), always both.

## Production data
Not available yet: no agent reads it. Ask the owner instead.

## Never
- `R-NEVER-1`: Never call the slot-calendar service outside the bookings module
- `R-NEVER-2`: Never promise a collection time the shop hasn't confirmed
- `R-NEVER-3`: Never take a booking for a time that has passed
- `R-SECRETS`: Never read `.env` files or print secrets
- `R-GIT`: No force-push, no `--no-verify`, no commits to main
All of them, with their checks: `docs/rules.md`.
