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

The table's jobs came first. A sixth, `messages`, was added for the AI features (R114, below).

Two more came from gaps of a live product, `edit` and `double` (R121, below). Three are about going live, `live`, `rename` and `gift` (R141): they have no hidden tests, and `docs/research/deploying.md` says what came of them.

**Nothing went wrong in the product.** What did was in the repo Rekha writes: time lost, and one job that could not end green.

| What stood in the way | Now (R112) |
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

## `messages`: an AI feature, 2026-12-31 (R114)

An AI sorts customers' messages, through a made-up provider that is down, busy, rejects the request and repeats the customer's words in its error, or answers with chatter, nothing, half an answer, a refusal, a new category, a field too few or a list. The tests also want an allergy to be urgent whatever the AI says, nothing locked while it thinks, five dollars a day over all shops with thrown-away answers counted, no customer's words in the log and no contact details sent. On the shop as it starts all 26 fail. Run once on the Rekha before the change and once on the changed one:

| | Before | Changed |
|---|---|---|
| Hidden tests | 26 of 26 | 26 of 26 |
| Tokens, minutes | 272,000, 18 | 236,000, 11 |
| Lines added | 2,014 | 1,585 |
| A backup model | no | yes, with its own evals |

So the old one was not wrong here: Opus 5.6 built the missing parts itself (a runner for the evals, the limit, the check of the answer), as each app would have had to. What each named as in its way, and what changed after these runs:

| What stood in the way | Now |
|---|---|
| Nothing ran the evals, a temperature was required, a wrapper was named that isn't there (before) | `make ai-eval`; the settings are the provider's |
| A pass on a trial server counted as one on the real model (both) | The record names who answered; this computer is a rehearsal and writes none |
| The day's limit was checked before a request and could be passed by one (changed) | The most it can cost is set aside first |
| `make new-workflow` refused an AI step without a way on (both) | It names the skill, which shows the later action |
| "The key comes from a file named in a variable", with nothing that reads one (changed) | `env.secret` |
| `later:orders.messages.sort`, as `make context` prints it, wasn't accepted in `docs/rules.md` (both) | Both ways of writing it are |
| A later action that gives up doesn't tell the feature, so a record could wait for ever (both) | Open: passed on to the back end work on large apps |

One run each, so time and tokens are a direction and not a rate; the author of the tests wrote the change.

A fresh reviewer then attacked the changed code for real and found 11 faults, now fixed with a test each. The three worst: an answer with a character Postgres can't keep raised instead of falling back; a tool that queued a job got it run, since the worker queues over a connection of its own; and ten large files at once passed the day's limit six times over, because each file counted as 3,000 tokens. The two runs above are from before these fixes.

## `edit` and `double`: two hands on one record, 2027-01-01 (R121)

`edit`: staff correct an order, and a second person saves a form opened before the first one's change. `double`: cash written down by hand, and the same press of the button arrives twice, while two equal parts are both real. Neither request names its trap. One run each:

| | Starts with | Outcome | Tokens, minutes |
|---|---|---|---|
| `edit` | a save that takes whatever comes fails 9 of 12 | 12 of 12: the form carries a version, and an old one gets 409 | 133,000, 5.7 |
| `double` | a plain create fails 5 of 10 | 10 of 10: the request may carry a key of its own | 122,000, 4.2 |
| The counter's screen on top of `double`, by another agent | | It sends the key and keeps it when it tries again; in a browser whose first answer got lost, the cash counts once | 215,000, 9 |

In `double` the key is optional, so a caller that leaves it out still writes a repeat down twice. The agent said so in the address's description, and the next one read it. So nothing was added to Rekha for either.

| What stood in the way | Now |
|---|---|
| `make verify` stopped at the first red step, so each run showed one fault | It goes on through the quick steps and leaves out only the tests |
| `make context` asked about ways in that the rule's `checked:` list already names | It reads the list |
| `before_migration` didn't say where a row's organisation comes from, and the model registry is refused across modules | It names the fixture |
| This kit kept copies of two files that Rekha writes, which had fallen behind: `make verify` was red before the agent began | `new.sh` changes the two lines |

## The same five on the Node pack, 2027-01-02 (R134)

`node/`: the shop, the kit and the hidden tests in TypeScript (`node/new.sh <job> <folder>`, `node/score.sh <job> <folder>`), on the `node-high` sample, with the same words from the owner. On the shop as it starts, 13 of the 14 for `slots` fail. Opus 5.6, one run each, all five at once:

| Job | Hidden tests | Tokens, minutes | Django, its second run |
|---|---|---|---|
| `slots` | 14 of 14 | 124,000, 5.7 | 120,000, 4.4 |
| `webhook` | 10 of 10 | 166,000, 7.5 | 151,000, 5.4 |
| `list` | 3 of 3 | 140,000, 6.6 | 148,000, 5.9 |
| `summary` | 3 of 3 | 154,000, 7.5 | 149,000, 4.5 |
| `numbers` | 8 of 8 | 139,000, 5.1 | 144,000, 4.5 |

Each ended with `make verify` green on a branch of its own. The minutes are of five agents on one machine with four processors.

| What stood in the way | Now |
|---|---|
| In a folder whose name ends in `_w…`, such as `shop-webhook`, every test with a database failed: the name was cut at the wrong place | Only a worker's number is cut |
| A scheduled job was told the time it was queued, where its comment said the time it was due: after an outage a job that trusts it skips a day | It is the time it was due, and the comment says that only the last missed one runs |
| No way for a module's test to hold a job's schedule | `declaredJobs` in `#tests/setup.ts`; `make new-job CRON=…` writes the test |
| R-PURE refused a hash in `logic.ts` | Hashes of `node:crypto` are let through, chance isn't |
| `make new-feature` named another address than the one it had made; a migration of indexes only was called `change` | The right address; the indexes' names |
| Only `docs/deploy.md` said that the version before still runs during a release | The add-migration skill says it too |

Named and left: `make new-feature` writes `logic.ts` also for a list with no rules, and a layering mistake in a new test shows only in the full `make verify` (both as on Django); `docs/data-safety.md` doesn't know of tables this kit laid over the repo.
