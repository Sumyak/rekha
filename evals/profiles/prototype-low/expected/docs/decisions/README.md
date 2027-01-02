---
last_verified: 2026-12-20
---
# Decisions

One file per decision the owner made: the date, the modules it is about, their words quoted exactly, and what changed because of it. Rules, spec additions, commits and PRs cite the id.

- **A new decision:** `make decision NAME=refund-on-cancel MODULES=orders,payments` writes `NNNN-refund-on-cancel.md` with the next free id and its tag lines, and prints its path. Never type an id by hand. The id also counts the decisions on every branch this clone has (fetched ones too) and in its worktrees. Optional: `FEATURE=orders/cancel_order`, `RULES=R-NEVER-7`, `SUPERSEDES=0098`, `TITLE="…"`.
- **`MODULES`** names modules from `architecture/layers.toml`, or is the one word `repo` for one about the repo or a step on the ask-first list: `make decision NAME=<short-name> MODULES=repo`. Without `MODULES` nothing is written, and the valid names are printed.
- **Fill it in:** the owner's words in quotes, word for word, on one line; and what changed (a rule in `docs/rules.md`, a dated "Addition (NNNN)" on the spec page, the code).
- **Two branches took the same id:** `make verify-fast` fails. The branch merged later takes a new id with `make decision`, moves its text there and deletes the old file.
- **A yes to a step on the ask-first list** (`docs/facts.md`) is a decision too, with `MODULES=repo` or the module it is about: ask in plain words, then quote the reply and name the file or command it covers on `- What changed:`; `make verify` looks for it there. It covers the change it comes with: once merged, a later change to the same file needs a new one.
- **An address of the API that people who aren't signed in may call** (an outside service's notifications) is the owner's decision: `- What changed:` starts with open to anyone: `<operation id>` (or has it after a semicolon), once for each address, and the checks let that one through. Say in it what guards the address instead, like a signature.
- **An address of the API that reads across organisations** (a head office's totals, where organisations share the app) is the owner's decision too: `- What changed:` starts with reads across organisations: `<operation id>` (or has it after a semicolon), once for each address. Say in it who sees what, and give it a test that nobody else gets it.
- **A decision is never edited once merged:** `make verify` fails on it (R-MAP). To change one, write a new decision with `SUPERSEDES=<id>`.

## Supersedes

`- Supersedes: 0098` means the older decision no longer applies in any part. A decision that only narrows an earlier one doesn't supersede it; both stay current and `make context` prints both. A replaced decision never comes back: to return to it, write a new decision that quotes its words. Ids only point backwards, so a loop can't be written.

Nothing is written in the older file: its status ("current", or "replaced by 0147") comes from the newer ones. A replaced decision is no yes to anything any more.

`make verify` fails when a required line is missing, `repo` is mixed with module names, `- Supersedes:` names a missing, newer or the same id, or (at `make verify`) a current decision names a module that isn't in `architecture/layers.toml`. A module renamed later keeps its decisions through the `[renamed]` table there. It also fails on what nothing would read: a decision file that is a link, a file named almost like a decision (`0098-Refund.md`), an id written with another number of zeros, and a line that looks like `- Supersedes:` but isn't written exactly so, at the start of a line.

The shape (`Date`, `Modules`, `The owner's words` and `What changed` are required; `Features`, `Rules` and `Supersedes` only when they apply):

```markdown
# 0147 · Refund in full when a paid order is cancelled
- Date: 2027-02-03
- Modules: orders, payments
- Features: orders/cancel_order
- Rules: R-NEVER-7
- Supersedes: 0098
- The owner's words: "if they cancel before it ships, give all the money back"
- What changed: R-NEVER-7 added; docs/spec/orders.md Addition (0147)
```
