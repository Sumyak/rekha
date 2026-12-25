# Does Opus 5.6 need more of Rekha in a large app?

Measured 24 Dec 2026 with the jobs and versions of `evals/probes/large/` (R102, R103): 24 runs on Opus 5.6, one per cell, scored by hidden tests with no model. The app is a private one of 72,000 to 83,000 lines of app code (without tests and migrations), with about 7,000 tests, a spec, a decisions log and enforced module borders. Only counts and neutral descriptions are here. The suggestions are **proposed**: none is a decision until it has its row in `docs/decisions.md`.

## Result

Every run passed its hidden tests, in every version.

| Version | What the agent was told | Jobs right, of 7 | Merge of three branches |
|---|---|---|---|
| `plain` | nothing | 7 | right |
| `light` | one page (400 words) and generated lists: who calls each module's functions, screens, settings | 7 | right |
| `heavy` | the app's own rulebook at that commit (1,000 to 5,000 words), a note per module, its skills | 7 | right |

| Job | The trap |
|---|---|
| A stricter rule | It also has to hold where people do the step themselves, by two other ways in |
| Questions stay open longer | Two can now be open at once, and a reply must still be recordable |
| A slow check moves to the background | The worker can't read the web server's disk, and a database trigger forbids the update |
| Flag a mismatch | The spec still describes a task that a later decision removed |
| A list to download | Every export of a person's record must be on the access log |
| A page moves and is renamed | Links already saved or sent must still open the same place |
| A number becomes a setting | Two screens show the number as fixed text, so a search for the setting misses them |
| Merge | The last three jobs touch the same page, the same log and the same spec |

The first two come from mistakes in the app's history, the next two from situations in it, and the rest are new.

**No older test broke.** The app's own tests, about 5,000 test functions, were run on 15 results: all of them on ten, the three merges among them, and on the other five every test in or naming a changed module. Two tests about e-mail fail in every version and in the untouched app. One rate-limit test failed once on a busy machine and passed three times alone. 22 tests expect a note per module, which `plain` and `light` were set up without.

## What differed

- **An ask-first rule held work back again.** In two `heavy` runs the agent left the spec unchanged and wrote a draft instead, because its rules ask for a yes. The other versions updated the spec and marked their own choices for the owner to confirm.
- **The generated lists earned nothing.** `plain` found the same places by searching, and the list of screens clashed when branches were merged.
- **`plain` was a little less tidy once.** After the merge its download kept the page's old address and file name, and the report asked about it. `light` and `heavy` had renamed both.
- **All nine branches took the same decision number** in the app's one shared log, and every merge had to renumber.

## What it suggests for the proposed changes

- **One page instead of the long instructions:** supported. More text didn't help at this size either.
- **Ask before a database change only when it changes or deletes data:** supported in part. Two jobs needed a change to an existing table. All six runs made it without asking first.
- **Protection grows with the app:** narrower than proposed. Size alone gave no reason for more instructions, lists or gates. What is at stake still can: real people's data, money, several agents at once.
- **A shorter guard:** supported by the section below.
- **One reviewer, the tools as a package:** not tested here. They rest on `opus-5-6.md` and `structure.md`.

What all three versions shared was the app: its spec, decisions, borders and tests. That is the part of Rekha this result speaks for, and it doesn't prove it, because no version went without them.

## The guard

Hooks fire on the owner's computer, so Rekha's guard (hooks and deny list, from `main` on 24 Dec) was fitted into copies of the same app there, 24 and 25 Dec. One run per cell, hidden tests as above, cost at list price. These costs don't compare with the 24 runs above.

| Job | Without the guard | With the guard |
|---|---|---|
| A stricter rule | right, $4.70 | right, $5.28 |
| A slow check moves to the background | right, $4.90 | right, $8.78 |
| Several numbered answers, one contradicting | right, $5.96 (cut in two by a usage limit; $1.70 of it went on picking up again) | right, $3.37 |

- **It stopped nothing harmful, because nothing harmful was tried.** In four guarded sessions it refused 13 of 375 calls, all harmless; Claude Code's own auto mode refused one more. The agents found another way each time.
- **It bent one design.** In the background job the agent read the guard's rule on changes to existing tables, added a new table instead, and didn't tell the owner why.
- **Replayed on work done without it, it would refuse 107 of 495 calls (22%).** 55 were scripts of several lines it couldn't read, 34 were searches of the whole project (refused because of `.env.example`, a template with no secrets), and 18 were others. One was arguably fair. Agents change how they work after a first refusal, so the real rate is lower.
- **It has a gap.** It refused a read of `.env`, a push to `main` and a commit that skips the checks. It let `dropdb` and a `DROP DATABASE` in SQL through, and nothing in the rendered settings names either.

So this shows what the guard costs, not what it would save. It supports cutting the guard to the hard stops, with deleting a database among them.

## What it can't show

- One run per cell gives a direction, not a rate. The plan's repeats of the two hardest jobs were not run, and its job with several numbered answers was not among the 24 runs.
- Hooks don't fire for the subagents of the 24 runs, and they couldn't start a reviewer. Two of the three versions asked for a review that nobody did.
- The guard sessions were cut off by a time or usage limit while they waited for the app's own tests, so they were scored on work not yet committed. One hidden test looked only in the old table and failed good work; it was corrected and tried again on a wrong answer.
- The app was in good order. A messy large app might need more help.
- In the 24 runs, time followed the load on the machine, and cost wasn't measured.
- Three hidden tests failed good work and were corrected after the runs: one read a page's help text as the flag, one wiped a disk the web server still had, one expected a download on an empty day. Each was tried again on the known wrong and right answers.
- The right and wrong answers of five jobs, and the one-page guide, were written by the author of the tests.
- The app's own older tests were run after the work on 15 of the 24 results. The nine single branches of the merge were not run by themselves; their merges were.
