# Does the lighter Rekha give working screens?

The owner asked on 2026-12-31 whether the small app of the earlier trials was sure "both for front end and back end". It wasn't: every job there said "backend only for now". This trial builds the same shop from its first commit with its screens, and tests them in a real browser.

- `build.py` writes the starting shop twice: `rekha`, as Rekha writes it, and `blank`, the same starter code without Rekha's instructions, guard, rule checks and docs.
- `prompts/`: three jobs in a row, in the owner's words. `after.txt` goes under each. The third holds the owner's real past trouble, a change that reaches one page and misses the ones connected to it: a word renamed on every screen while the till's API keeps it, a page that moves while the old address stays saved on phones, a mark beside a customer's name wherever one of their orders shows, and new prices that change orders, the home page and the reports.
- `hidden/screens.spec.ts`: 25 browser tests with only the words and addresses the prompts gave (`SHOP_SESSION=1..3`, `SHOP_OLD_ORDER=/orders/{id}`), copied into `frontend/e2e/` after a run and taken out again. The server is scored with `../opus56/hidden/life.py`.
- `hidden/together.spec.ts`: 9 harder ones, written after both shops had passed the 25: mostly two people working at the same moment. The last 2 in the file came with R111.
- `hidden/first-flow.spec.ts`: 12 tests for the three screens of an earlier app (a first feature in a shop with owner, staff and customer).

## The outcome, 2026-12-31, Opus 5.6

| | With Rekha | Starter code only |
|---|---|---|
| The jobs' hidden browser tests | 25 of 25 | 25 of 25 |
| The hidden server tests | 35 of 35 | 35 of 35 |
| The harder ones | 6 of 9 | 3 of 9 |
| Tokens, three jobs | 847,000 | 649,000 |
| Time, three jobs | 46 minutes | 37 minutes |

- **Every connected place followed in both shops:** no screen kept the old word, the old address still opened, and a new price reached the list, the order, the home page and the reports without a reload. Neither needed Rekha's instructions for it.
- **Only the Rekha shop was safe when two people worked at once.** In the other one, staff who saved an order's lines while the owner changed prices brought the old price back with no word; an order was marked paid at a total nobody had seen; and a double press on "Change prices" said that 0 orders had changed. One run each: a direction, not a rate.
- **Three faults were Rekha's own,** in the starter code both shops share, and are fixed (R110):
  - Somebody who opened a saved address while signed out landed on the home page after signing in.
  - Screens weren't refreshed when somebody came back to them. Both developers had switched that on for their own screens, against the starter code's default.
  - On a phone, one long name in a form with a `fieldset` made the whole page scroll sideways. It was the one failure of the 12 tests on the earlier app.

  With the fixes the Rekha shop passes 7 of the 9, and the earlier app's failing test passes.
- **The two left, in both shops:** a screen somebody keeps looking at doesn't change by itself when another person changes the order. It is right again when they come back to it, open another screen or press a button. **Since changed (R111):** an open screen now asks again every 30 seconds. With that in the Rekha shop, all 9 pass, and the 25 and the 35 still do.
- **A refresh brought its own trap,** found before it was merged: the pattern a new screen starts from showed the error page after any failed look-up, so one dropped connection wiped an open list. It now keeps what was shown and says that it may be out of date. Two more tests hold this: a lost connection, and somebody else's change while lines are being typed.

What it can't show: each shop was built once; the author of the tests also wrote the prompts; both shops use Rekha's starter code, so neither is a project without it. The runs were in the cloud as subagents, where the guard's hooks don't run, and neither developer could start a fresh reviewer.

Several first failures were the tests' own (words run together in a table row, the sign-in limit reached by the tests, the app's own name read as a page's): each was looked at by hand, corrected, and run again on the shops it concerned.
