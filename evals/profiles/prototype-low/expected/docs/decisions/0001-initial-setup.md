# 0001 · Initial setup
- Date: 2026-12-20
- Modules: repo
- The owner's words: the "never" rules from the interview, quoted below
- What changed: Rekha set up this repo from `.rekha/profile.json` (stage prototype, strictness low); R-NEVER-1, R-NEVER-2, R-NEVER-3 added to docs/rules.md, with Rekha's defaults.

## The owner's "never" rules

- R-NEVER-1: "Never call the slot-calendar service outside the bookings module"
- R-NEVER-2: "Never promise a collection time the shop hasn't confirmed"
- R-NEVER-3: "Never take a booking for a time that has passed"

## Switching these rules on

- Those that wait for code are switched on under this decision (`make rule-activate`), with no new yes, while they match their fingerprint here.
- Fingerprint of R-NEVER-3: `db91bc6874759275a1667ca9514de427fdf57a5d1bdada5ef8ed9e03c890832a`
