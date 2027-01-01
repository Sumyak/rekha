# What a new repo holds of the pilot's lessons, and of what an AI product needs

Checked against the code on 31 Dec 2026 (R114, R115, R116, R117). **Held** means that a check, a scaffold or the structure does it, with a test. **Page** means that agents are only told. **Open** means that nothing does it yet. Product details are left out (R010).

## The pilot's lessons

| Lesson (`pilot-lessons.md`) | State | How |
|---|---|---|
| A rule holds in one path and breaks in another | Held | Each rule in `docs/rules.md` lists its ways in, and the check fails while one has no test; the page says to look for them |
| Tests pass, the real flow is broken | Held in part | `make e2e` signs in and walks in a real browser, with a database of its own and seeded people for each role. Which flows it walks is up to the change |
| Broken links, tabs and labels; pages left behind by a redesign | Held | One screen map, typed links, and `nav-map` fails for a page nobody can reach (R-NAV, R113); a raw address only warns (R-LINKS) |
| A change in one screen doesn't reach the others | Held in part | Shared data by key, and an open screen asks again (R110, R111); a browser test follows each kind of link to the page it names (R119). Opus 5.6 missed no screen in two large apps (`large-app-screens.md`), but nothing checks it in general |
| A change behind the screens doesn't reach every caller, job, message and report | Held in part | Opus 5.6 missed none of 184 places in five changes in a row on a large app without Rekha (`large-app-sequences.md`). A rule in `docs/rules.md` names its ways in and fails for one without a test; nothing checks any other change in general |
| The same helper copied | Held in part since R117 | `make health` lists each one, and the Monday run does too. Nothing stops a copy when it is written |
| A module reaching into another | Held | `boundary` (R-LAYERS), with no exception ever needed |
| Old tests left behind | Held | The whole suite in `make verify` |
| Tests weakened | Held in part | `test-integrity` compares with `main`: it stops a test that is skipped or marked as failing, and only warns of one deleted. A test emptied of its meaning passes, so it is for the reviewer (R-TESTS) |
| Suite too slow | Held in part | `make test ONLY=` and `make health`'s times; the size it was a problem at isn't tried |
| CI stopped and nobody saw | Held in part | `make merge` runs the checks itself, and the night run opens an issue. `make health` says when the owner's own night run stopped; nothing says it of GitHub's |
| One decision log that always clashes | Held | One file a decision, numbered by a script |
| A merge that is only green alone | Held with `make merge` | It checks the change as `main` would be with it. A merge by GitHub's button doesn't |
| Parallel work on one database | Held | A database and ports for each work folder |
| Browser tests wipe the seed data | Held | A database of their own |
| Rows and files left by deploys, dead workers and old jobs | Held since R115 | Uploads are in the database, `/api/health/jobs` fails when no worker is there, and each night old jobs, files no record holds and expired sessions are deleted |
| A job done twice, or lost with its worker | Held | Later actions: one row for each key, tried again, a person when it isn't clear |
| The feature isn't told when a later action gives up | Held where the feature asks | `@later(..., gave_up=…)`: core calls it once when no more tries come. That a feature needs one is only told |
| Two people change one record and the last one wins; a double click makes two | Tried, nothing holds it | Opus 5.6 got both right from a request that didn't name the trap, and the screen it built on the second sent the key that stops a double (`evals/probes/backend/`, jobs `edit` and `double`). One run each, so no check was added |
| Another customer's data in a query | Held | `ScopedModel` refuses a query outside its organisation (R-TENANT) |
| Personal details in logs | Held | A filter on every line, and `pii-guard` (R-PII). An address's own query isn't checked beyond emails and phone numbers |
| Who looked at a sensitive record | Held since R116, for health and children's data | Each row of a `SensitiveModel` that a request reads leaves a line, written before the answer leaves. The check finds a table that links to a sensitive one or has a telling column; any other must be marked by hand. Jobs, threads, caches, some raw SQL and the database's own console aren't seen. An app that gets health data later waits for `rekha change` (next steps, 5) |
| An endpoint open by accident | Held | Closed by default; only the owner's decision opens one (R112) |
| Things made outside the repo and forgotten | Held in part since R117 | `make health` lists each row of `docs/cleanup.md` whose day has passed. Writing the row is up to whoever makes the thing |
| Deployed, and nobody looked | Page | `docs/deploy.md`: two addresses for an uptime checker. No host is chosen, so nothing looks after a merge |
| Look before answering, find the cause, see the test fail first | Left out | The process skills went with R106: Opus 5.6 did this without them. Two questions for the one reviewer stay |
| Reads of live data, a bot, a builder that runs alone, its budgets and watchdog | Later | Section 12: off in version 0 |

## What an AI product needs

| Need | State | How |
|---|---|---|
| An answer that can be used, or none | Held | `run` gives a `Proposal` whose answer fits its shape, or a `Fallback`; the type check stops a caller who forgets it |
| AI proposes, code or a person decides | Page, and the shape of the code | The record keeps the run an answer came from; no tool can change anything |
| The provider is down, slow, busy or refuses | Held | Another try, a backup model with evals of its own, an end after three minutes |
| Another provider or model | Held | One adapter file; model, prices and settings in `live.toml` |
| A prompt change that makes things worse | Held | Versions are never edited; `make ai-eval` asks the real model at the live settings, and `ai-gate` wants its record |
| A dangerous answer | Held | A safety case that fails once keeps the version off |
| The bill | Held | A day's limit, set aside before each request; each question paid for once; cost in each run's row |
| Customers' words | Held | Not logged, not stored; contact details masked; answers emptied after 30 days, each night where there are background jobs |
| Text that gives the model orders | Held in part | Tools look up and nothing else, their arguments are checked, what they find is capped. A misleading answer is still possible: it is a proposal |
| Pictures, PDFs, recordings | Held | Sent with the text; a manual eval with its evidence where no rule can judge |
| Work that takes long | Held | Asking inside a transaction is refused; the skill shows it as a later action |
| Tests that cost nothing and need no key | Held | The fake model and `ai.scripted` |
| An answer that streams into a chat; a talk that remembers | Open | Not built until a product asks for it |
| Search by meaning | Open | The same |

## What the lighter Rekha dropped (R106)

None of the checks above went. What went is process: the risk levels, roles, typed approvals, five of six reviewers and four skills, after trials in which leaving them out broke no rule (`large-app.md`). Seven checks for house style warn where they used to stop: R-CLOCK, R-ENV, R-LOGS, R-LINKS, R-TOKENS, R-STATES and R-TODO.
