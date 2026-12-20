# 0001 · Initial setup
- Date: 2026-12-20
- Modules: repo
- The owner's words: the "never" rules from the interview, quoted below
- What changed: Rekha set up this repo from `.rekha/profile.json` (stage pilot, strictness high); R-NEVER-1, R-NEVER-2, R-NEVER-3 added to docs/rules.md, with Rekha's defaults.

## The owner's "never" rules

- R-NEVER-1: "Never call the payment provider outside payments"
- R-NEVER-2: "Never change a signed agreement"
- R-NEVER-3: "Never send an order reminder after 9 pm"

## Switching these rules on

- Those that wait for code are switched on under this decision (`make rule-activate`), with no new yes, while they match their fingerprint here.
- Fingerprint of R-NEVER-2: `46e6614d618fa259b501d17cb617c9069752f6c71d982b40d21ec4e46ac8b40c`
- Fingerprint of R-NEVER-3: `e39b2609b5269e7977557221e8441d99e6a8b5d48df2828dbf2534ce4187b054`
