# Does what Rekha writes hold in an app of 100 features?

Measured 1 and 2 Jan 2027, all in the cloud with Opus 5.6 (step 7 of [the plan](../plans/v0.1/next-steps.md), R130). Two questions: do the checks still answer fast, and do agents still get a change right everywhere?

A shop's back office that agents built with Rekha (22 features, 45 screens) was grown by a script that copies a real module, under new names, 26 times: 100 features, 331 screens, each with its table, API, tests, pages and demo rows (`evals/probes/growth/`). The machine has 4 cores and 15 GB.

## The checks

| | 22 features | 100 features before | 100 features now |
|---|---|---|---|
| `make verify` (limit: 10 minutes) | 236 s, now 80 s | 616 s | 199 s |
| Its quick steps | | 157 s | 71 s |
| Its back end tests | | 285 s | 75 s |
| Its front end tests | | 173 s | 43 s |
| A push that changes both halves (aim: a minute) | | not measured | 92 s |
| A commit | | | 25 s |
| `make context` | | | under 1 s, 43 lines; 63 with a module |
| `make setup`, everything already downloaded | | | 18 s |
| All browser tests | 222 s, 356 tests | | 21 minutes, 2,514 tests |
| The browser tests of two screens | | not possible | 52 s, 12 tests |

**What grew faster than the app, and what was done:**

- The quick steps ran one after another. They run side by side now, as many as the machine's memory and cores carry, and each one's output stays whole.
- The back end tests were split over several databases at night only. `make verify` does it too.
- Three tests opened every screen in a slow way: one waited a fixed time for each state, one signed in anew for every screen, one filled the demo data for each test.
- The browser tests were all or nothing. `make e2e SCREENS=orders,order` runs what every screen must hold, for the screens named.

**On GitHub** the browser tests had 30 minutes, and a runner with two cores would have needed about that for this app (worked out, not run), so the limit is 90 now.

**Still over the aim:** a push takes 92 s, not a minute. Most of it is the front end's tests, which open all 331 screens. An app of 100 features has far fewer screens than this one, since the copied module has eleven.

## The agents

Three agents worked at the same time, each on a copy of the grown shop, and a fourth put their work together. The jobs are those of [the 45-screen test](large-app-screens.md): two lists made one, with the old pages gone; customers with the same name told apart everywhere; a list of six wishes.

| Job | Tokens | Time |
|---|---|---|
| Two lists made one | 290,000 | 53 min |
| Customers told apart | 291,000 | 37 min |
| Six wishes | 360,000 | 54 min |
| The join | 314,000 | 33 min (at 45 screens: 282,000 and 28 min) |

**The joined app is right.** `make verify` passes. A browser walked it as the owner and as staff, from every link, and opened up to three pages of each of 60 and 39 kinds: no dead link, no failed request, the old pages' addresses lead to the new ones, and each of 509 customer names stands with its phone or address. The join had traps: two wishes lead to pages that another branch removed, and two add lists of names that a third branch changes everywhere. All were met.

**What cost the agents time** was the same for the first three: the whole browser run takes longer than one command may, and nothing ran it for only the changed screens. The fourth had `SCREENS=` and ran the tests in parts. It met one more fault: naming rule tests and flow tests together ran both at once, and the flow that signs out ended the others' session. The rules now run after, as in a whole run.

## What it can't show

One run for each job, on one app, grown by copies: a hundred features that people wrote would differ more from each other. The menu is far longer than a real one. The demo data stays small, so nothing here says how the app itself answers with many rows.
