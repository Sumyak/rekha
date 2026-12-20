Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render.

## Product
Corner Shop Orders. What it is, and for whom: `docs/product.md`.

## Decides
- The owner decides what the product does; reach them in the session. Spec gaps that add or change behaviour: ask, with your pick. Work comes from GitHub issues. Reports: plain words, no file paths (`For the record:` aside), code or jargon.
- When instructions disagree: a rule in `docs/rules.md` or a fact here beats a skill or an `AGENTS.md` line; a current decision beats an older spec line; anything else, ask the owner.

## Merge
A person merges every PR. Agents never merge, and never approve their own PR. No GitHub repository is recorded.

## Stage
Pilot. Done means what you build is on when it ships: no new switch, nothing off by default. AI prompts: on once live after a recorded eval.

## Level
High. Critical modules (extra review): `orders`, `payments`.

## Ask first
Never without the owner's yes, recorded as a decision: Deleting anything; an outside service the owner hasn't named; a new migration that does more than add tables or columns; new dependencies; anything users receive (wording, legal, consent and price text), but not a screen's other text (labels, headings, buttons, errors, status); sign-in and permissions; payments; production settings.

## Reviewers
- `spec-reviewer`: Every PR.
- `safety-reviewer`: A critical module changed; also its plans, before building.
- `migration-reviewer`: A migration.
- `security-reviewer`: Dependencies, sign-in, permissions, secrets, outside input; also every critical-module change.

## Limits
Questions: at most 3 questions per task, each with your pick; past that, your pick (Defaulted in the PR). Approvals are never counted. CI: hand back after 2 rounds of fixes. Size: about 400 changed lines per PR (generated aside), or split it. Screenshots: 390 px (phone), then 1280 px (desktop), always both.

## Production data
Not available yet: no agent reads it. Ask the owner instead.

## Never
- `R-NEVER-1`: Never call the payment provider outside payments
- `R-NEVER-2`: Never change a signed agreement
- `R-NEVER-3`: Never send an order reminder after 9 pm
- `R-SECRETS`: Never read `.env` files or print secrets
- `R-GIT`: No force-push, no `--no-verify`, no commits to main
All of them, with their checks: `docs/rules.md`.
