# Several changes in a row behind the screens of a large app, with Opus 5.6

Measured 31 Dec 2026 and 1 Jan 2027, all in the cloud (R122). The question is the owner's: in their larger app a change didn't reach everything connected to it, which "was not true" of the trials that said all is well, so "that means we are missing something", and "did we miss the same thing in backend as well?" The earlier trial ([large-app.md](large-app.md)) gave single jobs. This one gives changes one after another, each to a new agent that knows only what the repo says, and then counts the places. Only counts and neutral descriptions are here.

## Result

**Nothing failed without Rekha, so there was no failure for Rekha's parts to fix.** The app is private, about 105,000 lines of Django in some twenty modules, with made-up data. Rekha was not in it.

Five changes in a row. The app's own instruction page and agent settings were taken out; its documents, tests and import checks stayed:

| Change | What it must reach | Hidden tests failing before it | Places right after it | Files touched |
|---|---|---|---|---|
| 1. A new rule: a site that is closed stops everything | 63 places: screens, jobs, messages, imports, reports, the AI's tools | 47 of 117 | 63 of 63 | 90 |
| 2. One status becomes two | 48: lists, counts, filters, exports, texts, old rows | 47 of 79 | 48 of 48 | 67 |
| 3. A field moves to another record, the old one goes | 20: every reader and writer, and the rows that are there | 20 of 20 | 20 of 20 | 67 |
| 4. A whole feature is taken out | 28: pages, jobs, events, settings, tables, and what stays | 20 of 28 | 28 of 28 | 159 |
| 5. A new report that must honour changes 1 to 4, which its request doesn't mention | 25: numbers, edges and roles | 25 of 25 | 25 of 25 | 16 |

After each change the places of the earlier ones were counted again: all still right, apart from tests of the feature that change 4 took out.

**With less to go on, the same.** In a second copy the documents, tests, comments and import checks were gone as well. Changes 1 and 2 again reached all 111 places, and change 2 broke nothing of change 1.

**With a request worded as people word them, the same.** Three short ones on the grown app, each naming one page only: a time changed, a word renamed, a name corrected. Each agent found the other places by itself: every screen with the word, every kind of message, and three guides that an older change had left wrong. These three were judged by reading the changes, not by hidden tests.

**What was left over** after change 4: two definitions nothing uses (the app already had 177) and two sentences of a document that name a function that is gone. No job still scheduled, no event without a listener, no template nobody opens.

**The app's own older tests** on the result of all five: 7,997 pass and 22 fail. Of those, 21 only look for the instruction files that were taken out. The last is a search in which two entries score the same, in code none of the changes touched, and passes when run alone.

## Why it was true for the owner all the same

The code in which the owner saw the trouble was written by Opus 5.5: since November 701 commits name it and 35 name Opus 5.6, all of those from December. The trial of the screens found the same ([large-app-screens.md](large-app-screens.md)). That fits a better model as the reason and doesn't prove it: Opus 5.5 was not run on these changes.

## What it means for the lighter Rekha

- **No removed part comes back.** One would if it had caught a miss, and there was none to catch. So the slimmer Rekha is justified on what was measured here.
- **What a big app needs is held by checks already there,** not by the parts that went: a rule names its ways in and fails when a new one has no test, and modules meet only through their `api.py`.
- **What was added** came from probes in Rekha's own shop and from what agents said stood in their way (R121): a feature hears when a later action gives up; a table whose own `objects` hides rows is refused; one `make verify` names everything its quick steps find.

## What it can't show

One run per cell and one model. The author of the hidden tests also wrote the requests, so a kind of place nobody thought of would be missed by both. The requests were clear; the owner's own days have many small ones, often half said. Hooks and the reviewer were not in play. The same five changes with Rekha fitted in were not run, since there was nothing for it to repair: whether it makes them cheaper or dearer isn't known. Change 1 took over two hours and change 4 almost two, mostly test runs.
