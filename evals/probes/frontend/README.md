# Where does a hard screen job go wrong?

Step 4 of [the plan](../../../docs/plans/v0.1/next-steps.md) (R109), after [the screens of the small shop](../screens/README.md). Three jobs that fail in real use and pass a quick look, on the shop of [the back end trial](../backend/README.md), and each agent also names what in the repo stood in its way.

- `new.sh <job> <folder>` renders that shop and writes the agent's prompt. `prompts/`: the three jobs in an owner's words. None names its trap.
- `hidden/`: the browser tests, copied in after a run and taken out again (`score.sh <job> <folder>`).

## The outcome, 2026-12-31, Opus 5.6

| Job | The trap | Hidden browser tests | Tokens, minutes |
|---|---|---|---|
| `find` | A list over 50,000 orders: search while typing, a status, pages, and Back to the same place | 12 of 12 | 285,000, 14 |
| `take` | An order typed while the wifi drops: never lost, never placed twice | 13 of 13 | 356,000, 21 |
| `refund` | Two owners give money back on one order at once; staff can't | 17 of 17 | 301,000, 14 |

**Nothing went wrong in the product.** What did was in the repo Rekha writes.

| What stood in the way | Now (R113) |
|---|---|
| **The screen map had no place for the page of one thing** (`/orders/$orderId`). Three agents, three ways round: a hidden tab of the list; a route file whose name starts with `_page.`, which every check skipped, with a new field in the map; a screen filtered out of the menu by hand, there and in the browser tests | It is a screen with `under`, the screen it is reached from. No menu shows it, the server, the guards, the breadcrumbs and the browser tests know it, and a file name can't hide it any more |
| `make new-screen` couldn't choose an address (`/orders/new`) or make that page | `AT=`, `UNDER=` |
| `orders.tsx` became the frame around `orders.$orderId.tsx`, so an order's address showed the list, and had to be renamed | The scaffold writes `orders.index.tsx` and renames one that is there; a check names one made by hand |
| The link to an entity pointed at its list | The page of one thing gets the helper, with its number: `orderLink(order.id)` |
| The states test couldn't say "there is no such order" | On that page, empty is a 404 |
| A heading "Order 12" read as a label written by hand | The scaffold's heading is the map's label and the number |
| Back went to the top of the list | It returns to the place |
| No choice field: two agents wrote the same one | `Select`, beside `Input` |
| No example of search parameters: Ninja's `Query(...)` as a default fails the type check | One line in the `add-module` skill: `filters: Query[OrderFilters]` |

Found while building this: with a link in it, a screen's own test failed for want of a router. The tests' `render` now has one.

What it can't show: one run each, so the costs are a direction and not a rate; the author of the tests also wrote the prompts; there was no version without Rekha; the agents ran in the cloud as subagents, where no hooks run and no reviewer can be started. And the shop is small: the owner's own trouble, pages left dangling in an app that had grown, needs a large one. One hidden test was wrong and was corrected: it chose a pickup time that was in the shop already and not the one it had made, so `take` first scored 12.

Open: two folders with the same last name share a database and ports, so two runs of one job at once need folders with different names (`new.sh take /tmp/a/take1`, `/tmp/b/take2`).

Named by an agent and left as it is: `make verify` doesn't run the browser tests, and `AGENTS.md` lists `make e2e` without saying when; the demo data has no orders; `tools/checks/run.py all` run by hand, outside `make`, finds another pnpm.
