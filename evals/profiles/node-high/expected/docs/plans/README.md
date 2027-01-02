---
last_verified: 2026-12-20
---
# Feature plans

A feature that takes more than one PR gets one plan file in `docs/plans/active/`. A one-PR task has none: the task holds its goal and acceptance, and an interrupted one gets a handoff note (below). `tools/plan.py` writes, checks, resumes and finishes plans; `make verify` runs its check.

## The commands

- `make plan NAME=cancel-order MODULES=orders,payments [FEATURES=orders/cancel_order] [TASK=212]` writes `docs/plans/active/cancel-order.md`. Name the module that owns the work first. Then write over every `(to write …)`: the check fails while one is left.
- `make plan-clarify NAME=cancel-order [PR=236]`: the clarify step, before building (below).
- `make plan-resume [NAME=cancel-order]`: where a fresh session starts (below).
- `make plan-done NAME=cancel-order` moves the file to `docs/plans/done/` once every acceptance item is `passing` or `dropped`.
- `make context` lists the open handoff notes.

## The file

```markdown
# Plan: cancel an order
- Task: #212
- Status: active
- Modules: orders, payments
- Features: orders/cancel_order
- Last verified commit: 3f2a9c1 (checked: A1; to recheck by hand: none)
- Next step: PR 2: write the interruption test for the refund, then the refund action.

## Goal
A customer or staff member can cancel an order before it ships, and the money goes back.

## Acceptance
| Id | Item | Status | Evidence |
|---|---|---|---|
| A1 | A paid order that hasn't shipped can be cancelled by the customer | passing | test: backend/modules/orders/cancel_order/endpoint.test.ts::a customer cancels a paid order · pr: 231 |
| A2 | The refund reaches the card once, even when cancel is sent twice | not started | |

## Slices
| # | Slice | Covers | Status | PR |
|---|---|---|---|---|
| 1 | The cancel endpoint and its rule | A1 | merged | 231 |
| 2 | The refund | A2 | open | 236 |

## Open questions
| Id | Kind | Module | Point | Pick | Files | Status |
|---|---|---|---|---|---|---|
| Q1 | gap | orders | Can staff cancel after packing? | No: only before packing | | agent default |
| Q2 | approval | orders | A migration that drops the old status column | Drop it, its data is copied | backend/modules/orders/migrations/0004_drop_old_status.sql | asked |

## Notes
```

- **Header:** the six lines, in this order. `Status` is `active` or `paused` here. No `Decisions:` line: a decision's own `- Features:` and `- Modules:` lines are its one home, and `make plan-resume` finds them.
- **Acceptance:** an item's status is `not started`, `failing`, `passing` or `dropped`. A `passing` item names its evidence: `test:` a test's file, `::` and its full name (re-run by resume), `e2e:` a browser test or `file:` a file to read (both rechecked by hand); `pr:` says where, and proves nothing alone. A `dropped` item names the owner's decision: `decision: 0042`. Evidence items are apart with ` · `.
- **Limits:** at most 120 lines, and 20 lines of Notes. Ids, never copies.
- **`Last verified commit`:** never stamped by a tool. `make plan-resume` prints the line; put it in the plan in the PR that updates the rows. After a slice is merged, record a commit on `main` (the merge commit): a branch's own commits can vanish when it is squash-merged.

## The clarify step

Before building, list what the spec doesn't answer under Open questions, then run `make plan-clarify`. What the spec states, and turning it into checkable acceptance items, is never a question.

- **`gap`:** a real gap that adds or changes behaviour, with your pick. At most 5 a feature. `docs/facts.md` › Decides says what happens to them. **Ask:** they go to the owner in one batch, each with your pick. **Decide:** each pick is written on its module's spec page as "Current behaviour (agent default, YYYY-MM-DD, PR #n): …" (that needs `PR=`, the draft PR), and the command prints the **Picks made for you** lines for the PR. An agent default grants nothing and gives way to any owner decision.
- **`purpose`:** only when it blocks choosing the module that owns the work: the task, the spec pages and `make context` leave you unsure which module that is, and the answer would change your pick. Then it is a point on the module you put first in `Modules`, only while its spec page says `Purpose: unknown`, and one of the 5. An unknown purpose alone is no question (every module starts `unknown`), and another module's never is.
- **`approval`:** an action on `docs/facts.md` › Ask first, with the exact files (or command) it needs. All of a feature's approvals are asked together, once, at the start, apart from any question, under ask and decide alike, even when the spec answers everything else. An approval is never defaulted, inferred or counted in the 5, and its row can't say `agent default`. The owner's yes is one decision naming every file on `- What changed:`; then the row says `granted <id>`, and the check refuses an id whose decision doesn't name the row's files.

A point's status is `open`, `asked`, `answered` or `agent default`; an approval's is `open`, `asked`, `refused` or `granted <id>`.

## Resuming

`make plan-resume` prints, in order:
1. the header and `Next step`; the current decisions about the plan's features, in full; the current decisions about its modules that name no feature, one line each; the open questions;
2. what changed since `Last verified commit` (`git diff --stat`). When git no longer has that commit (a squash merge, a shallow clone) it says so and goes on: the evidence run is the baseline then;
3. the evidence run: every `test:` of a `passing` item, run exactly through `tools/verify.py --evidence` with the unit tests' database. A test that was skipped, not collected or not found never counts as a pass;
4. four groups: **Verified automatically** (every proof was a test, and it passed), **Requires recheck** (browser tests and files: not run here), **Failed** (claimed passing, and its test failed or wasn't found, or it names no `test:`, `e2e:` or `file:`; the command exits 1) and **Pending**;
5. `Continue from:` the first failed item, else the first that isn't finished;
6. on a clean, committed tree with nothing failed and a plan that passes its shape check, the `Last verified commit` line to record.

## Handoff notes

A session that stops before its work is done leaves `docs/handoffs/<date>-<branch or task>.md`, starting with four lines:

```markdown
- Task: #215
- Branch: order-notes
- Status: open
- Next step: the notes screen
```

For a planned feature it points to the plan and never restates it. `Status: done` notes are history; open ones are checked for their four lines.

## One home for each kind of information

| Kind of information | Its one home |
|---|---|
| A setup fact | `docs/facts.md` |
| A rule, and whether it is active | `.rekha/profile.json` for the owner's nevers; `docs/rules.md` for its entry; `tools/checks/rules.json` is rebuilt from them |
| What the product does | `docs/spec/<module>.md` |
| Why, and the owner's words | `docs/decisions/` |
| What applies to a module; the impact of a change | Nowhere: `make context` computes it |
| A multi-PR feature's acceptance state, slices and next step | `docs/plans/active/<name>.md` |
| A one-PR task's goal and acceptance | The task |
| What one session did and learned; an interrupted one-PR task's next step | `docs/handoffs/` (it points to the plan, never restates it) |
| A trap | The module's `AGENTS.md` |
