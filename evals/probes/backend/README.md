# Where does a hard back end job go wrong?

Step 3 of [the plan](../../../docs/plans/v0.1/next-steps.md) (R109). Earlier trials found no broken rule on Opus 5.6, so this one takes five jobs that fail in real use and pass a quick look, and also asks each agent what in the repo stood in its way.

- `shop/`: the product code of a small shop with several organisations (orders, payments), laid over the `regulated-high` sample. `new.sh <job> <folder>` renders the sample, adds the shop and writes the agent's prompt.
- `prompts/`: the five jobs in an owner's words. None names its trap. `common.txt` goes on top of each and asks for the friction list; `paywell.md` is the made-up payment provider's page.
- `hidden/`: the tests, copied in after a run and taken out again (`score.sh <job> <folder>`). On the shop as it starts, 13 of the 14 for `slots` fail.

## The outcome, 2026-12-31, Opus 5.6

| Job | The trap | First run | On the changed Rekha |
|---|---|---|---|
| `slots` | Two people take the last place, or move into it, at once | 14 of 14 | 14 of 14 |
| `webhook` | A payment notice twice, overlapping, late, out of order, forged | 10 of 10 | 10 of 10 |
| `list` | 50,000 orders: every page and search under 50 ms, 7 queries | 3 of 3 | 3 of 3 |
| `summary` | A nightly job for every organisation, run twice, at the day's edges | 3 of 3 | 3 of 3 |
| `numbers` | A gapless number for each shop, also for 25,000 orders already there | 8 of 8 | 8 of 8 |

**Nothing went wrong in the product.** What did was in the repo Rekha writes: time lost, and one job that could not end green.

| What stood in the way | Now (R111) |
|---|---|
| An address an outside service calls needed two lists changed and a command that isn't there in a cloud session: `webhook` ended with `make verify` red | The owner's decision opens it, one file; the second run ended green and named no friction |
| No scheduled job: core's helper was private and read the clock in UTC. The agent wrote its own | `@job(cron=…, tries=…)`, `make new-job CRON=…` |
| `bulk_create` on an organisation's table asked the database once for each row (1,000 rows, 1,001 queries) | One query for each link of the table; the hidden test that fills 70,000 orders went from 298 seconds to 15 |
| "Run only the tests of what you touch", and no command that does | `make test ONLY=…` |
| No way to test a migration on rows that are there | The `before_migration` fixture |
| `make new-migration` died on Django's question when nobody is at the keyboard | It shows the question and takes `ANSWER=` |
| A rule waiting to be switched on stopped the last `make verify` for each new route or job | The scaffold says so at once, with the words to write |
| `client_as` signed in people of no organisation; the role check called a route at its module's own address wrongly | Fixed |

A fresh reviewer then found six faults in these changes themselves, all fixed with a test or a sentence: the worst let a link given as a database expression skip the check between organisations, and one wrong cron line would have stopped the worker, and every job with it, while the tests stayed green.

| Tokens, minutes | First run | On the changed Rekha |
|---|---|---|
| `slots` | 136,000, 4.5 | 120,000, 4.4 |
| `webhook` | 189,000, 6.4 | 151,000, 5.4 |
| `list` | 155,000, 8.9 | 148,000, 5.9 |
| `summary` | 171,000, 5.3 | 149,000, 4.5 |
| `numbers` | 143,000, 4.4 | 144,000, 4.5 |

What it can't show: one run each, so the costs are a direction and not a rate; the author of the tests also wrote the prompts; there was no version without Rekha, since earlier trials found no difference in what comes out right. The agents ran in the cloud as subagents, where no hooks run and no reviewer can be started. The second runs of `webhook`, `summary` and `numbers` were on the change before the reviewer's fixes, the other two after them. One hidden test was wrong and was corrected: it wanted a job at 6:00 only, and both agents also ran it at later hours to catch up on a missed morning.

Named by an agent and left as it is, for a later step: a layering mistake in a new test shows only in the full `make verify`; `make new-feature` writes `logic.py` also for a list with no rules; no example of a route with query parameters (`Query[SomeSchema]` is what the type check takes); no helper that fills a big shop.
