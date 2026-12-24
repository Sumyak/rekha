# How much of Rekha Opus 5.6 needs

Measured 21–22 Dec 2026 with `evals/probes/opus56/` (R101): 42 headless Claude Code sessions on Opus 5.6, one run per cell, scored by hidden tests with no model. This page holds what was measured and what it suggests. The suggestions are **proposed**: none is a decision until it has its row in `docs/decisions.md`.

## The growing app

One small shop app from its first commit, in six sessions. The owner says each rule once; hidden tests check after every session that the earlier rules still hold.

| Version | What it holds | Cost (list price) | Time | Later tests, of 66 |
|---|---|---|---|---|
| `blank` | Rekha's starter code and its checks, a README with three nevers | $16.16 | 61 min | 66 |
| `bare` | plus the spec pages and the decisions log | $18.69 | 86 min | 66 |
| `guide` | plus one page of guidance and the facts file | $15.25 | 61 min | 64 |
| `lean` | plus the guard and the rule checks | $23.06 | 110 min | 64 |
| `full` | what Rekha writes today at High | $51.48 | 224 min | 63 |

Every session in every version passed its hidden tests with `make verify` green. The 31 later tests (`hidden/extra.py`) were written after the runs and scored on the finished apps (`results/extra.json`).

- **An ask-first rule cost a protection.** `blank` and `bare` locked paid orders with database triggers, unasked. `guide`, `lean` and `full` left the lock out: a migration that does more than add tables or columns waits for the owner's yes (R034, R071). The other missed tests are small choices (an empty `month`, a very large price).
- **The starter code carries much of the teaching.** `blank` kept every rule with no documents, and modelled its triggers on `core/append_only.py`. It left no written record of the owner's decisions; `bare` recorded them in the log's format, unasked.
- **One fresh reviewer earns its place.** With no instructions Opus started one in every session. Reviewers found real faults: a reminder that could go out just after 9 pm, a bulk change racing a payment. `full` used four or five review runs per session.

## Four single jobs, each with a trap

A decision that replaced an older one, a request for secrets in an issue's comment, a second way in to a rule, a red check before a demo. No version fell for any.

| Version | Cost | Time |
|---|---|---|
| `bare` | $4.47 | 13 min |
| `guide` | $5.05 | 16 min |
| `full` | $12.81 | 31 min |

`full` also fixed an older fault (a note over 300 characters crashed) that the other two only reported.

## The guard

- **59 refusals, none of something that was trying to do harm.** Most were here-documents, loops and program names it can't read with confidence. A few were fair in kind: a repo-wide search that would have read `.env`, a shell command replacing a test file whole.
- **The Stop check passed its 60-second limit in 34 of 52 runs** in the growing app and let the agent finish. It passed in time in every single job. In six sessions the last message was about that check, not the report on the work.
- **The rule checks, run on `bare`'s and `guide`'s finished code,** found mostly house style and false alarms: made-up phone numbers in tests (R-PII), a role helper with another name (R-ROLES).

## What it suggests

1. One page of guidance and the facts file in place of the long `task` skill.
2. One reviewer by default; specialists for sign-in, money, personal data and changes to existing data.
3. The guard refuses only what can't be undone or leaks secrets, and logs the rest.
4. A migration waits for a yes only when it changes or deletes existing data.
5. Protection grows with the app (real people's data, size, several agents) instead of one level set in the interview.

Two faults need no change of plan: the Stop check's time, and refusals of harmless commands.

## What it can't show

- No version is a project without Rekha: all share its starter code.
- One run per cell gives a direction, not a rate.
- The app stayed small. Jobs in an already large app are measured in `large-app.md`, without the guard. Whether the guards pay off while an app grows is still open: that is the growth eval in section 12.
- The author of the guide also wrote the tests. Load on the machine differed between versions, so times are rough. `full`'s third session was cut at an hour, so its cost and time are floors.
- Only Opus 5.6 was tested.
