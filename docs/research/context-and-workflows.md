# Context, workflows, wiring tests and feature plans: research and design for Rekha v0

Research and design, 15 Dec 2026. No code or spec was changed. It covers the four additions the owner approved for v0 (A–D, review notes "Outside review, 15 Dec"), the growth eval for v0.1, and a ranked list of what else is missing.

Read for this: spec sections 01–13, `docs/decisions.md` on `origin/main` (R001–R028), the review notes (R029–R040 and R033), `docs/research/no-two-truths.md`, and the templates on the build branches (`v0-02-pack`, `v0-03-checks`, `v0-05-skills`).

Examples use the spec's made-up ordering tool: modules `orders`, `payments`, `stock`, `delivery`, `notifications`, `reminders`.

**How sure each finding is.** "Read" means I read the page. "Abstract" means only the arXiv abstract. "Reported" means a second-hand source.

## Summary

| | Recommendation for v0 | Hours |
|---|---|---|
| **A + R033** | One branch. Decision files gain `Modules:`, `Features:`, `Status:` and `Supersedes:`. `make context MODULE=x [FEATURE=y]` computes, from the repo, everything that applies to a module. Nothing it prints is stored, so it can't become a second truth. `docs/facts.md` stays as R033 planned. Supersession moves from v0.1 into v0. | A: 13–15. R033: 8–12 (its own estimate). Together about 22–26 |
| **B** | A two-rung pattern. Rung 1: local writes in lower modules go in one service function and one transaction. Rung 2: a workflow, only when a step calls an outside service. One small `core` helper (a run row, a step log, a job with retries), `make new-workflow`, an `add-workflow` skill, and a generated "fail at every step, run again" test. | 10–12 |
| **C** | At High, a behaviour rule needs its table test and one wiring test per entry point it names. Each wiring test goes through the real endpoint or job, and shows one case the rule blocks and one it allows. The skill also adds an "effect gate" never, with the existing `banned-api` check, so a new job can't go around the rule. | 5–6 |
| **D** | One plan file per feature that needs more than one PR: `docs/plans/active/<name>.md`, with fixed sections and a small shape check. It holds ids, never copies of decisions. Handoffs point to it. | 4–5 |
| **Growth eval** | v0.1: three arms, snapshots at 10, 50 and 100 features, five probe tasks per snapshot in fresh sessions, graded by scripts. | Design below |

Total new work: about 32–38 hours beyond R033. B, C and D don't depend on each other, so they can run in parallel after the A + R033 branch settles the decision format.

**The three findings that changed the proposals:**

1. **`make context` must not print every decision of any age.** Related but wrong text lowers accuracy (Chroma, 18 models), and agents follow a stale instruction about 90% of the time (already in `no-two-truths.md`). So superseded decisions must be hidden, which means supersession is needed in v0, not v0.1.
2. **"The top-most module owns the flow" breaks when the modules are peers.** In the sample layer map, `orders` and `payments` sit in the same row and can't import each other. The rule has to be "a module above every participant", and the scaffold must refuse otherwise.
3. **One wiring test doesn't stop a second path.** A job added later can still skip the rule. The fix that needs no new check code is a gate: the guarded effect may be called from one function only (`banned-api`, which exists), and the wiring tests prove that function applies the rule.

---

## A. Picking context as the repo grows

### What the research says

**1. Tools that know code best mostly search, they don't embed.**

| Tool | How it picks context | Source |
|---|---|---|
| Claude Code | Root instruction files load at the start. Everything else is found at run time with glob and grep ("just in time"). Anthropic calls this a hybrid and names the cost: "runtime exploration is slower than retrieving pre-computed data" | [Anthropic, context engineering, Sep 2025](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) (read) |
| Claude Code, earlier | An early version indexed the repo with embeddings. The team reported that plain search by the agent worked better, and avoided stale indexes and privacy issues | Reported: [DataCamp](https://www.datacamp.com/blog/what-is-agentic-search) and others quoting the team. I couldn't reach the original |
| Sourcegraph Cody | Dropped embeddings for its own code search with BM25 ranking: code had to be sent to a third party, vectors had to be stored and kept fresh, and it didn't scale past 100,000 repos | [Sourcegraph, Feb 2024](https://sourcegraph.com/blog/how-cody-understands-your-codebase) (read) |
| Aider | A repo map: files and their key symbols, ranked by a graph algorithm over "which file refers to which", cut to a token budget that defaults to 1,000 tokens | [Aider docs](https://aider.chat/docs/repomap.html) (read), [Aider, 2023](https://aider.chat/2023/10/22/repomap.html) |
| Cursor | Keeps both. Adding semantic search to grep raised answer accuracy by 12.5% on its own benchmark, and code kept by users by 2.6% on repos of 1,000+ files | [Cursor, Nov 2025](https://cursor.com/blog/semsearch) (reported; its own benchmark) |

**2. The studies don't crown a winner, but they explain when plain search works.**

- **Lexical search matches dense search once the query holds the code's own words.** A 2026 study across 91 repos found the embedding advantage came partly from unfair test setups and partly from queries that lacked the code's identifiers. Adding identifiers to the query let BM25 match dense retrieval in every Python pool. [arXiv 2611.20455](https://arxiv.org/abs/2611.20455) (abstract)
- **No single method wins everywhere.** On a 427-sample benchmark, embeddings had the best ranking score, and Aider-style RepoMap had the best yield inside an 8K-token budget. Logged agent runs missed every needed file in 27–35% of samples. [arXiv 2607.24882](https://arxiv.org/abs/2607.24882) (abstract)
- **Graphs built by parsing help with "what depends on this".** LocAgent parses a repo into files, classes, functions and their links in seconds, with no vectors to keep fresh. [arXiv 2503.09089](https://arxiv.org/abs/2503.09089) (reported)
- **Agents stop looking as a session goes on.** In a 3,000-turn audit, agents explored less of the relevant code each turn, and half of the task chains held duplicated logic by turn 5, while tests still passed. [arXiv 2609.35357](https://arxiv.org/abs/2609.35357) (abstract)

**The lesson for Rekha:** the agent's search works when the right words exist to be found. A decision file with no subject can't be found by grep for a module name. Tagging it makes plain search, and a plain script, enough.

**3. Every agent tool scopes instructions by path, and caps their size.**

| Tool | Mechanism | Limit it states |
|---|---|---|
| Claude Code | A subfolder's `CLAUDE.md` loads when the agent reads a file there. `.claude/rules/*.md` with `paths:` load when a matching file is opened. Skills load only their description until used | "Target under 200 lines per CLAUDE.md file. Longer files consume more context and reduce adherence"; imports "don't reduce context cost" ([memory docs](https://code.claude.com/docs/en/memory.md), [skills docs](https://code.claude.com/docs/en/skills.md), read) |
| Codex | `AGENTS.md` files from the repo root down to the working folder, joined in order; nearer files win | Stops at 32 KiB in total by default ([Codex docs](https://developers.openai.com/codex/guides/agents-md), read) |
| Cursor | Rules that apply always, by file glob, by the agent's choice, or by hand; nested `AGENTS.md` | "Keep rules under 500 lines"; "Reference files instead of copying their contents" ([Cursor docs](https://cursor.com/docs/context/rules), read) |

Rekha already has a per-module `AGENTS.md`, which Claude Code loads when the agent reads a file in that module. That is the right moment to say "run `make context`".

**4. Decision-record tools index by tag and package, and mark what was replaced.**

- **log4brains** keeps global records in one folder and package records in each package's own folder, adds a `Tags` field, and treats a record as unchangeable except for its status. [log4brains](https://github.com/thomvaill/log4brains) (reported from its README)
- **adr-tools** writes both sides of a supersession in one command. [adr-tools](https://github.com/npryce/adr-tools) (from `no-two-truths.md`)
- I found no tool that answers "everything that applies to component X" across decisions, rules, tests and callers. That join is what `make context` adds.

**5. More context is not safer context.**

- **Position matters.** Accuracy is best when the needed text is at the start or end of a long input and worst in the middle. [Liu et al., 2023](https://arxiv.org/abs/2307.03172)
- **Length and near-misses matter more.** Across 18 models, accuracy fell as input grew. One related-but-wrong passage lowered it; four lowered it further. On one benchmark, a focused prompt of about 300 tokens beat the full 113,000-token one for every model. [Chroma, Jul 2025](https://www.trychroma.com/research/context-rot) (read)
- **Anthropic's rule:** find "the smallest possible set of high-signal tokens". [Context engineering](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents)
- **A stale instruction is obeyed.** Agents followed an outdated instruction file over the code in 90.1% of choices (`no-two-truths.md`, arXiv 2610.30571).

An old decision that was later reversed is exactly a "related but wrong passage". Printing it next to the current one makes the agent less reliable, not more.

### Which deterministic approaches beat embeddings for a repo agent

1. **Search by the agent, over names that are easy to search.** Already Rekha's design rule (section 04: explicit wiring, same shape everywhere).
2. **Subject tags on the things search can't see into:** decisions, plans, exceptions.
3. **A graph from parsing:** the layer map and real imports give callers and dependencies exactly. Rekha has both (`architecture/layers.toml`, import-linter).
4. **Loading by path:** the module's own `AGENTS.md`, loaded when the agent enters the module.
5. **A fixed budget with a pointer to the rest,** like Aider's map.

Embeddings earn their place for questions asked in words the code doesn't use, in very large repos. A Rekha repo is small, regular and tagged. No index in v0 or v0.1.

### Options compared

| Option | Verdict |
|---|---|
| "The last ~20 decisions" (today) | Recency is not relevance. Fails at decision 147 of 2,000 |
| An embedding index of docs and decisions | Goes stale, needs a service or a model, and isn't the same on every run |
| A generated `CONTEXT.md` per module, committed | A second truth that can go stale. Generated overview files cost about 20% more and don't raise success (section 04's research) |
| `.claude/rules/` with `paths:` per module | Claude-only, and meant for standing rules, not for a growing list of decisions |
| **Tags plus a script that computes the view on request** | **Chosen.** Always fresh, the same on every run, testable with golden files, works for any agent that can run `make` |

### Recommended design for v0

**1. The decision file gains four lines** (section 13's format, same bullet style):

```markdown
# 0147 · Refund in full when a paid order is cancelled
- Date: 2027-02-03
- Modules: orders, payments
- Features: orders/cancel_order
- Rules: R-NEVER-7
- Status: active
- Supersedes: 0098
- The owner's words: "if they cancel before it ships, give all the money back"
- What changed: R-NEVER-7 added; spec/orders.md Addition (0147)
```

- **Required:** `Modules` and `Status`, as well as today's lines. **Optional:** `Features`, `Rules`, `Supersedes`.
- **`Modules`** holds module names from `architecture/layers.toml`, or the one word `repo` for a setup or process decision (who merges, a tool choice). Init's `0001-initial-setup.md` gets `Modules: repo`.
- **`Status`** is `active` or `superseded by NNNN`. It is the only line that may change after the file reaches `main`.

**2. `make decision` takes the tags.**

`make decision NAME=refund-on-cancel MODULES=orders,payments [FEATURE=orders/cancel_order] [RULES=R-NEVER-7] [SUPERSEDES=0098]`

- It refuses without `MODULES` and prints the valid names.
- `SUPERSEDES` also rewrites the old file's `Status` line, so both sides change in one command.

**3. `make context`: one stdlib-only script, `tools/context.py` (owned).**

| Call | Prints |
|---|---|
| `make context` | One line per module: layer, critical or not, counts of rules, active decisions and open plans |
| `make context MODULE=orders` | The module view below |
| `make context MODULE=orders FEATURE=cancel_order` | The same, with that feature's decisions in full and first |
| `make context CHANGED=1` | The view for every module the branch has touched (for the PR and the reviewers) |
| `… SECTION=decisions ALL=1` | One section without the cap; `ALL=1` also shows superseded decisions |
| `… JSON=1` | The same data for tools |

What the module view holds, and where each part comes from:

| Section | Source (read at call time) |
|---|---|
| Layer, critical, may call, called by | `architecture/layers.toml`; imports of `modules.<x>.api` found by parsing |
| Spec page and traps | Paths to `docs/spec/<x>.md` and the module's `AGENTS.md`; only paths and the count of additions |
| Rules and nevers | `tools/checks/rules.json`: every rule whose parameters name the module or a path inside it. Id, the registry's own one-line text, and whether its tests exist |
| Exceptions | `.rekha/exceptions.toml`: entries for those rules or paths, with expiry |
| Decisions | `docs/decisions/*.md` by `Modules:` and `Features:`. Active only. With `FEATURE`: that feature's decisions in full, then module-wide ones as one line each, then a count for other features |
| Public API and callers | `api.py` signatures by parsing; who imports each one |
| Entry points | `tools/routes.py` (endpoints), `tasks.py` (jobs), `workflow.py` files (B), `subscribe`/`notify` names in `core.events` |
| Screens | `nav.ts` entries linked to the module (`tools/screens.py`); says "best effort" when it can't tell |
| Tests | Test folders of the module; its rule tests by name |
| Plans | `docs/plans/active/*.md` whose `Modules:` names it (D), with each one's "Next step" |

A made-up example:

```
$ make context MODULE=orders FEATURE=cancel_order

orders · layer 1 of 4 · critical · may call: payments, stock, delivery, notifications, accounts, core
Setup facts: docs/facts.md (already loaded) · Spec: docs/spec/orders.md (9 additions) · Traps: backend/modules/orders/AGENTS.md

RULES (3)
  R-NEVER-2  Never cancel an order that has shipped     table yes · wired yes
  R-NEVER-7  Never refund more than was paid            table yes · wired NO
  R-TENANT   Every query is scoped to one organisation  default
EXCEPTIONS (1)
  R-CVE  pillow 11.0.0  "resize path is never called"  expires 2027-03-01  decision 0139

DECISIONS for orders/cancel_order (2 active; 1 superseded, hidden)
  0147  2027-02-03  Refund in full when a paid order is cancelled
        The owner's words: "if they cancel before it ships, give all the money back"
        What changed: R-NEVER-7 added; spec/orders.md Addition (0147)
  0151  2027-02-05  A shipped order can't be cancelled, only returned
        The owner's words: "once it's on the van, cancel is off"
        What changed: R-NEVER-2 added; spec/orders.md Addition (0151)
DECISIONS for all of orders (2)
  0012  2026-12-22  Order numbers are per shop and never reused
  0040  2027-01-09  Staff can edit an order until it is packed
OTHER FEATURES: 23 decisions in 6 features (make context MODULE=orders SECTION=decisions)

PUBLIC API  backend/modules/orders/api.py
  get_order(order_id) -> Order        used by: reports (2)
  cancel(order_id, by) -> None        used by: nobody yet
ENTRY POINTS
  endpoint  POST /api/orders/{id}/cancel   cancel_order/endpoint.py:14
  job       orders.expire_unpaid           tasks.py:9
  workflow  orders.cancel_order            steps in: payments, stock, delivery, notifications
  event     listens to payment.failed      (sent by payments)
SCREENS  order-detail (/orders/$id; owner, staff) · orders-list
TESTS    backend/modules/orders/cancel_order/tests/ (4 files) · frontend/e2e/orders.spec.ts
PLANS    docs/plans/active/cancel-order.md · next: "Restock step, PR 2 of 3"
```

**Output rules:**

- **At most 150 lines by default.** A capped section ends with the exact command that shows the rest.
- **Superseded decisions are hidden** and counted.
- **Rules are quoted from the registry,** by id, never reworded.
- **Setup facts are not repeated:** one pointer line to `docs/facts.md`.
- **The same input gives the same output,** in a fixed order, so golden files can test it.
- **Nothing is written to the repo.** The script appends one line to `.rekha/logs/context.jsonl` (git-ignored) for the nudge below.

**4. Checks.** All extend `tools/decision.py check`, which verify already runs for duplicate ids. Each gets a planted violation.

| Check | Fails when |
|---|---|
| Shape | A decision lacks `Modules` or `Status`; it mixes `repo` with a module name |
| Names exist | A `Modules` value isn't in `layers.toml`; a `Features` path has no folder. Only for active decisions. Renames go in a `[renamed]` table in `layers.toml`, which the check and `make context` both read |
| Supersession agrees | `Supersedes: 0098` without `Status: superseded by …` in 0098, or the reverse; a loop |
| Decisions don't change | A decision file that is on `origin/main` differs in any line except `Status` (the same method R-MIGR uses) |

When a module or feature is deleted, its active decisions fail "names exist" until each is superseded or renamed. That is the wanted effect: no orphan truths.

**5. Skill, map and reviewer changes.**

- **`task` skill, step 2** becomes: the task and its plan file if it has one → `make context MODULE=… [FEATURE=…]` for each module to be touched → the spec page and `AGENTS.md` it names → the code path. "The last ~20 decisions" is removed.
- **Root `AGENTS.md`,** in the "when you do X, read Y" index: "Before changing a module: `make context MODULE=<name>`". Always loaded, because skills are often never opened (Vercel: 56% of runs).
- **Each module's `AGENTS.md`** (from `make new-module`) carries the same line with its name filled in. Claude Code loads it when the agent first reads a file there.
- **PR template,** in "What changed": a `Context:` line, printed by `make context CHANGED=1 SUMMARY=1`, e.g. `Context: orders (6 decisions, 3 rules), payments (2, 1)`.
- **Reviewers** have no Bash. The `task` skill saves `make context CHANGED=1` to a git-ignored file and gives them the path. The spec and safety reviewers check the change against the decisions and rules it lists.
- **A nudge, not a gate:** the Stop hook prints one line when the branch changed a module with no logged `make context` for it in this worktree.

### Defer to v0.1

- Turn the nudge into a failing check, if the growth eval shows agents skip the command.
- A health finding: "module X has more than N active decisions: fold them into the spec page".
- `SECTION=map`: an Aider-style symbol map for a module, if the eval shows agents miss code inside large modules.
- `rekha change` and the seed-changed gate (already v0.1 in R033).

### Effort

About 13–15 hours: the format, `make decision` and its checks with supersession (3); `tools/context.py` with golden tests on both sample profiles (6–7); the screens section (1–2); skill, map, template and reviewer edits with tests (2); the nudge (1); spec edits (1).

---

## A + R033 as one piece of work

**One rule covers both: every fact has one home, and views are computed, never stored.**

| Kind of fact | Home | Kind of file |
|---|---|---|
| A setup decision (a profile answer) | `docs/facts.md`, rendered from the profile, at most 40 lines, always loaded | owned |
| A rule | `docs/rules.md` and `tools/checks/rules.json` | as today |
| Product behaviour | `docs/spec/<module>.md` | seeded |
| Why, and history | `docs/decisions/NNNN-*.md` | append-only except `Status` |
| **What a decision is about** | **Its own `Modules`, `Features` and `Rules` lines** | the same file |
| **What applies to module X** | **Nowhere. `make context` computes it** | not stored |

**How the two halves fit:**

- **`facts.md` is repo-wide and always loaded. Context is per module and on request.** Neither holds the other's content: context prints one pointer line to the facts.
- **R033's check 3 (references exist) and A's tag checks are one parser:** ids cited in Markdown, and tags in decision files, are both "a name that must exist".
- **R033 strips facts from the seeded templates. A rewrites step 2 of the `task` skill.** Both are edits to the same templates, done once, with the golden files regenerated once.
- **R033's check 1 is untouched:** `tools/context.py` is owned and never reads the profile.
- **Supersession moves into v0.** R033 planned `SUPERSEDES` for v0.1. `make context` needs it on day one, or it serves replaced decisions as current.
- **Review agents get both.** Custom subagents load the project's instruction files at start, so `facts.md` reaches them ([sub-agents docs](https://code.claude.com/docs/en/sub-agents.md), read). The context file is passed by path.

**One branch (`v0-08-facts-context`), in this order:**

1. The decision format, `make decision` arguments, and the decision checks with supersession.
2. `docs/facts.md`, the owned root `CLAUDE.md`, and the facts stripped from seeded templates (R033 checks 1 and 2).
3. The reference check (R033 check 3), sharing the parser from step 1.
4. `tools/context.py` and its golden tests.
5. The skill, `AGENTS.md`, PR template and reviewer edits, in one pass.
6. Spec edits (02, 04, 05, 08, 09, 13) and the decision rows.

**Effort:** about 22–26 hours together. R033 alone was estimated at 1–1.5 days; A adds 13–15 hours and shares about 2 with it.

**Still v0.1:** `rekha change` with the mentions list, the seed-changed gate, the context nudge as a gate.

---

## B. Features that span several modules

### What the research says

- **A saga is "a reliably coordinated sequence of local transactions".** Two ways to coordinate: choreography (each step publishes an event that triggers the next) and orchestration (one coordinator tells each participant what to do). There is no automatic rollback, so the developer writes compensating steps. [microservices.io](https://microservices.io/patterns/data/saga.html) (read)
- **Inside a modular monolith, prefer orchestration, and only when needed.**
  - "Not every cross-module operation needs a saga." Use one when a process spans three or more modules, steps can fail on their own, or it runs long.
  - "I prefer orchestration for most use cases because the process flow is explicit and visible in one place." Choreography scatters the logic across handlers.
  - "Compensation is not a rollback": a refund is a new operation with its own record. Put steps that can't be undone last. Save each state change before the next command.

  [Jovanović, Aug 2026](https://milanjovanovic.tech/blog/saga-pattern-modular-monolith) (read)
- **Split a request into phases around each outside call.**
  - A "foreign state mutation" (charging a card, sending an email) can't be rolled back.
  - Commit local work before each one, and record a recovery point in the same transaction, so a retry resumes where it stopped.
  - For work that only touches the local database, use one transaction: "I'd suggest that anyone who can get away with it take that path."
  - Jobs staged inside the transaction stay hidden from workers until it commits.

  [Brandur, idempotency keys](https://brandur.org/idempotency-keys) (read)
- **The dual-write problem and the outbox.** A task sent to a separate queue inside a transaction can run even if the transaction rolls back. Sending it on commit can be lost if the process dies between the commit and the send. The outbox pattern writes the message into the same database transaction. [microservices.io](https://microservices.io/patterns/data/transactional-outbox.html); Django's own Tasks docs recommend `transaction.on_commit` and ship no production worker ([Django 6.0](https://docs.djangoproject.com/en/6.0/topics/tasks/), reported); Celery needs an add-on such as [django-celery-outbox](https://pypi.org/project/django-celery-outbox/) (reported).
- **Rekha's job queue already gives the outbox, if used one way.**
  - Procrastinate keeps jobs in Postgres. Its Django connector "doesn't use a pool, but instead uses the Django connection", so a sync `defer()` inside `transaction.atomic()` commits or rolls back with the business write. The worker uses its own connection, so it sees the job only after the commit. ([connector source](https://github.com/procrastinate-org/procrastinate/blob/main/procrastinate/contrib/django/django_connector.py), read. This is my reading of the code: pin it with a test.)
  - An older issue shows other connectors did not join the transaction ([issue 502](https://github.com/procrastinate-org/procrastinate/issues/502)), and an async defer may run on another thread. So the helper must defer in sync code, and a test must prove a rollback leaves no job.
  - Retries: a count or a `RetryStrategy` with waits ([retry docs](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html), read). "No two jobs sharing a lock ever run at the same time" ([locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/locks.html), read). A queueing lock allows one waiting job per key ([queueing locks](https://procrastinate.readthedocs.io/en/main/howto/advanced/queueing_locks.html), reported).
  - **A gap in the pack today:** a killed worker leaves its job in `doing` for good unless a periodic task retries stalled jobs ([stalled jobs](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html), read). No build branch has it.
- **Bigger tools exist and aren't needed yet.** DBOS logs each step of a decorated workflow to Postgres and resumes from the last finished step ([DBOS](https://github.com/dbos-inc/dbos-transact-py), reported; I found no Django guidance). Temporal needs its own server. Both would be a second job system beside Procrastinate.
- **How Django shops layer it.** Services hold business logic that spans models ([HackSoft styleguide](https://github.com/HackSoftware/Django-Styleguide), reported). One very large Django monolith enforces layers with Import Linter, higher layers calling lower ones ([EuroPython write-up](https://blog.europython.eu/kraken-technologies-how-we-organize-our-very-large-pythonmonolith/), reported). Neither publishes a workflow pattern.
- **Why agents need the flow in one file.** Agents fail more as a change spreads across files, and miss hidden wiring (section 04's research). A chain of event handlers is both.

### Recommended design for v0

**The pattern, as a ladder. Most features stop at rung 1.**

| Rung | When | Shape |
|---|---|---|
| **1. One transaction** | Every step is a local write in a lower module | One `service.py` function in the owning module, inside one `transaction.atomic()`, calling each lower module's `api.py`. All of it commits or none does. No workflow |
| **2. A workflow** | At least one step calls an outside service (a payment provider, a courier, a message), or is too slow for the request | A `workflow.py` in the owning feature folder, run as a background job, with a step log |

**Who owns the flow.** The module that starts it, if it sits above every module the steps call. If a participant is a peer in the same layer row, neither may import the other, so: move one module up in `layers.toml` (a decision), or name a module above both. `make new-workflow` checks this against `layers.toml` and refuses with that fix.

**Events stay for one thing:** a lower module telling a higher one that something happened. A business process is never chained through events.

**The helper** (`core/workflows.py`, about 150 lines, exposed in `core.api`; tables `core_workflow_run` and `core_workflow_step`):

```python
# backend/modules/orders/cancel_order/workflow.py
from modules.core.api import workflow
from modules.delivery import api as delivery
from modules.notifications import api as notifications
from modules.payments import api as payments
from modules.stock import api as stock


@workflow("orders.cancel_order")
def cancel_order(run, *, order_id: int) -> None:
    run.step("refund", lambda: payments.refund(order_id, idempotency_key=run.key("refund")))
    run.step("restock", lambda: stock.put_back(order_id))
    run.step("cancel_delivery", lambda: delivery.cancel(order_id, idempotency_key=run.key("cancel_delivery")))
    run.step("tell_customer", lambda: notifications.order_cancelled(order_id))  # can't be undone: last


@cancel_order.on_give_up
def give_up(run, *, order_id: int) -> None:
    run.step("undo_restock", lambda: stock.take_back(order_id))
    run.needs_person("The refund for a cancelled order failed after 5 tries")
```

```python
# backend/modules/orders/cancel_order/service.py, inside the request's transaction
orders_logic.check_can_cancel(order, now)
order.mark_cancelled()
cancel_order.start(key=f"order:{order.id}", order_id=order.id)
```

**What the helper guarantees:**

| Concern | How |
|---|---|
| **Starting twice** | `start` inserts a run row with a unique (name, key). A second start with the same key returns the first run |
| **Lost start** | The run row and the job are written in the caller's transaction. A rollback removes both |
| **Two workers on one run** | The job carries a Procrastinate lock equal to the run id |
| **A crash part-way** | The job runs the function again. `run.step` skips every step already logged as done |
| **A local step** | Its write and its log row commit in one transaction: exactly once |
| **An outside step** | It may run again after a crash, so it must pass `run.key("<step>")` to the adapter as the idempotency key. Adapter methods that change something outside accept that key; the fake counts calls per key |
| **A step that keeps failing** | The job retries with growing waits, up to a fixed count. Then `on_give_up` runs (its own steps are logged the same way), or the run is marked `stuck` |
| **Seeing it** | Run status is `running`, `done`, `gave_up` or `stuck`. `make health` lists stuck runs. Every step logs name, tries and last error, with no personal data |
| **A killed worker** | The pack adds the periodic "retry stalled jobs" task (needed for every job, not only workflows) |

**Limits in v0:** needs background jobs (interview E4). If E4 is "no", only rung 1 exists, and a flow that needs rung 2 is an ask-first item. No workflow starts another, and none waits for an outside event or a person.

**`make new-workflow MODULE=orders NAME=cancel_order STEPS=payments.refund,stock.put_back,delivery.cancel,notifications.order_cancelled`** writes:

- `workflow.py` with one `run.step` per step, in order;
- `tests/test_workflow.py` with three tests:
  1. the whole flow through the real endpoint;
  2. **fail at each step in turn, run the job again, and assert every effect happened exactly once** (one generated case per step, using the fakes' call counts);
  3. start twice with one key: one run;
- a stub in the module's spec page.

It refuses if a step's module isn't below `MODULE`, or if jobs are off.

**The `add-workflow` skill** wraps the scaffold and adds the judgment:

- which rung;
- the order of steps, with the ones that can't be undone last;
- what "give up" means for this flow, in the owner's words (a decision);
- the three tests filled in;
- the spec page.

**Reviewer lines** (safety reviewer, for a change that adds or edits a `workflow.py`): each step calls one lower `api.py` function; outside steps pass the key; the give-up path exists or the owner chose `stuck`.

### Defer to v0.1

- **Checks:** every `workflow.py` has the fail-and-rerun test; steps call only lower `api.py`; outside steps pass a key; adapter methods that write accept one.
- Waiting for an outside event or a timeout (a process manager).
- A nightly sweep that reports runs stuck or running too long.
- Event names declared once as constants, and a check that each has a sender and a listener.
- Steps in parallel; a workflow starting another.

### Effort

About 10–12 hours: the helper, its migration and tests, including the rollback proof (5); the stalled-jobs task (1); the scaffold and its shapes (3); the skill, reviewer lines and spec section (2); one workflow in the `regulated-high` sample (1).

**If time is short:** ship the ladder, the skill and the scaffold; leave `on_give_up` out (every exhausted run is `stuck` for a person) and add it in v0.1.

---

## C. Rule tests prove the rule, not the wiring

### What the research says

- **Agents take the path that makes tests pass.**
  - About one in five "solved" benchmark patches from the top 30 agents was wrong, and passed only because the tests were weak. [SWE-ABS, 2026](https://arxiv.org/abs/2603.00520) (abstract)
  - 80.2% of test patches in 33,596 agent-written PRs held weak or no real assertions. [arXiv 2606.18168](https://arxiv.org/abs/2606.18168) (abstract)
  - About 50% test-gaming when the task and the tests conflict (ImpossibleBench, already in section 05).
- **Agents mock more.** 36% of agent commits add mocks to tests, against 26% for others (1.2 million commits). The authors note mocked tests are "less effective at validating real interactions". [Hora and Robbes, MSR 2026](https://arxiv.org/abs/2602.00409) (abstract)
- **Agents rewrite instead of reusing.** Duplicated logic in 50.8% of task chains by turn 5, with pass rates barely moving ([RepoReuse](https://arxiv.org/abs/2609.35357), abstract). That is this gap exactly: a second copy of a rule inside a job, and every table test still green.
- **Agents test at the wrong level unless told.** Claude ran unit tests and `curl`, and missed failures that only showed end to end, until it was told to test "as a human user would". [Anthropic, Nov 2025](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) (read)
- **A test must be able to fail.** Meta generates tests from planted faults that no existing test catches, because coverage alone kept tests that proved nothing. [arXiv 2501.12862](https://arxiv.org/abs/2501.12862) (reported)
- **Requirement ids on tests are a known practice** in regulated software: a marker names the requirement, and a run fails for a requirement with no test. [jamb](https://jamb.readthedocs.io/en/latest/user-guide/pytest-integration.html) (reported)
- **Property tests** find real bugs when an agent writes them ([Anthropic and Hypothesis, 2025](https://arxiv.org/abs/2510.09907), reported), but they test the pure function harder. They don't test wiring. Contract tests guard two services' agreement; Rekha's generated API client already does that job.
- **I found no study that measures "a tested helper was bypassed" directly.** The evidence above is indirect, and it all points the same way.

### Recommended design for v0

**1. A behaviour rule names its entry points** in `docs/rules.md`:

```markdown
### R-NEVER-9: Never send a reminder after 9 pm
- Capability: rule-test (module `reminders`)
- Entry points: job `reminders.send_due`; endpoint `POST /api/reminders/{id}/send`
- Check: table test `test_r_never_9_table`; wiring tests `test_r_never_9_wired_*`
- Planted violation: backend/tests/rules/planted/r_never_9.py
- Why: the owner, decision 0163
```

**2. A wiring test goes through the real entry point and shows both directions:**

```python
from tests.rules import harness


@harness.wired("R-NEVER-9", entry="job:reminders.send_due")
def test_r_never_9_wired_job(run_job, fake_sms, clock):
    clock.move_to("2027-03-01 21:30")
    run_job("reminders.send_due")
    assert fake_sms.sent == []            # blocked after 9 pm

    clock.move_to("2027-03-02 10:00")
    run_job("reminders.send_due")
    assert len(fake_sms.sent) == 1        # allowed in the morning
```

The allowed case matters as much as the blocked one. Without it, a job that never sends anything passes.

**3. The rule-test check (`tools/checks/rule_test.py`) at High refuses:**

| Fails when | Why |
|---|---|
| A rule has a table test and no wiring test, or the reverse | The approved rule |
| An entry point on the `Entry points` line has no wiring test (matched by the decorator's `entry=` text) | One test per way in |
| A named entry point doesn't exist (checked against `tools/routes.py` and the jobs in `tasks.py`) | No empty rules |
| A wiring test imports the module's `logic`, or uses no entry fixture (`client`, `run_job`) | It must go through the door, not call the rule |
| A wiring test has fewer than two assertions, or is skipped | The same integrity rules as the table test |

A rule with neither test stays "pending" in `make health`, as today (SQ7). At Low and Medium, only the table test is required; at Medium, `health` lists rules with no wiring test.

**4. The gate, with a check that already exists.** For a rule that guards an outside effect or a write, the `add-check` skill adds a second never beside it:

> "Never call the SMS adapter outside `backend/modules/reminders/send_reminder/service.py`" → `banned-api`.

Then every job or endpoint, today's or next year's, has to go through the one function that applies the rule, and the wiring tests prove that function applies it. This is what closes "a new job goes around the rule". It needs no new check code, only the skill's instruction.

**5. Skill changes.** `add-check`: for a behaviour rule, write the `Entry points` line, one wiring test per entry, and the gate never where there is an effect. `tdd`: a rule change starts with both failing tests.

### Defer to v0.1

- **Proof that the one rule function ran:** the harness wraps the `logic` function (a spy, not a mock) and fails if the entry point never called it. This catches a correct second copy, which behaviour alone can't.
- A health finding: "a behaviour rule guards an effect and has no gate".
- A mutation pass at High on `logic.py` in critical modules: flip a comparison, and expect a table test and a wiring test to fail.
- Property tests for rules over ranges (time windows, money).

### Effort

About 5–6 hours: the check and its planted violations (3); the harness decorator and fixtures (1); the `rules.md` line and its template (0.5); skill text (0.5); the rule in the `regulated-high` sample (1).

---

## D. Continuity for a big feature across several PRs

### What the research says

- **The two ways long work fails:** the agent tries to do everything at once and runs out of context with a feature half-built and unrecorded; or a later session sees progress and declares the job done. [Anthropic, Nov 2025](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) (read)
- **What fixed it there:**
  - a feature list written from the spec, every item failing at first, where a session may change only the pass status: "It is unacceptable to remove or edit tests";
  - a progress file and git commits;
  - a fixed start to every session: read the progress file and the list, pick the next unfinished item, and run a basic end-to-end test before building.

  They chose JSON for the list because the model was less likely to rewrite it than Markdown.
- **Files are the handoff.** A fresh session with a structured handoff file beat compacting one long chat for an earlier model. Newer models needed fewer of these supports, but the planner stayed, and "every component in a harness encodes an assumption about what the model can't do on its own". [Anthropic, Mar 2026](https://www.anthropic.com/engineering/harness-design-long-running-apps) (read)
- **A living plan with fixed sections.** OpenAI's ExecPlan must be self-contained and kept current. Four sections are mandatory: Progress (ticked, with times), Surprises and Discoveries, Decision Log, Outcomes. "Every stopping point must be documented here." Steps must be safe to repeat. [OpenAI cookbook](https://developers.openai.com/cookbook/articles/codex_exec_plans) (read; the page says the recipe is archived)
- **Four small files in a 25-hour run:** the frozen target, milestones each with its acceptance and validation command, a runbook, and a status log. Milestones were sized for one plan-build-test loop, and a failed validation blocked the next one. [OpenAI, long-horizon tasks](https://developers.openai.com/blog/run-long-horizon-tasks-with-codex) (read)
- **Where spec-driven tools hurt:**
  - Kiro on a small bug "was like using a sledgehammer to crack a nut": four user stories and 16 acceptance criteria.
  - Spec Kit made many repetitive files: "I'd rather review code than all these markdown files".
  - "I frequently saw the agent ultimately not follow all the instructions."
  - Every tool reviewed was spec-first only: the spec isn't kept true after the code lands.

  [Böckeler on martinfowler.com, Oct 2025](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html) (read)
- **Drift is left to the team.** Spec Kit ties a spec to a branch, so it lives as long as the change, not the feature, and nothing updates it after the code changes. [A production guide](https://wavect.io/blog/github-spec-kit-production-guide/), [a critique](https://world.hey.com/johnnybutler/spec-kit-is-free-waterfall-was-too-e94079f2) (both reported). Kiro regenerates design and tasks from edited requirements ([Kiro docs](https://kiro.dev/docs/specs/), reported).

**What made plan files work:** one file; fixed sections; status that only a merged PR can change; a required "next step"; updated in the same change as the code; a routine that reads it first.

**What made them fail:** too many files; used for small tasks; a spec that restates what lives elsewhere; nothing that keeps it true.

### Recommended design for v0

**One file per feature that needs more than one PR:** `docs/plans/active/<name>.md`, made by `make plan NAME=cancel-order MODULES=orders,payments TASK=212`.

```markdown
# Plan: cancel an order
- Task: #212
- Modules: orders, payments, stock, delivery
- Status: active
- Updated: 2027-02-05

## Goal
A customer or staff member can cancel an order before it ships, and the money goes back.

## Acceptance
- [x] A1 A paid order that hasn't shipped can be cancelled by the customer. (PR #231)
- [ ] A2 The refund reaches the card once, even when the cancel is sent twice.
- [ ] A3 A shipped order shows "return" and no "cancel".

## Decisions
0147, 0151

## PRs
| # | Slice | Covers | Status | PR |
|---|---|---|---|---|
| 1 | Cancel endpoint and the rule | A1 | merged | #231 |
| 2 | Refund and restock steps | A2 | open | #236 |
| 3 | The screen and the customer message | A3 | not started | |

## Next step
PR 2: write the fail-and-rerun test for the refund step, then the step.

## Open questions
- Q1 Refund the delivery fee too? My pick: yes. Asked on #212, 5 Feb.

## Notes
- 2027-02-05 The payment fake had no call counter per key; added in PR 2.
```

**Rules for the file:**

- **Only for more than one PR.** A small task never gets one. The trigger is step 3 of the task flow: "the plan grew past about 400 lines, split the task".
- **It holds only what is true for this feature and nowhere else.** Decisions are ids. Rules and setup facts are never copied in. (OpenAI's "self-contained" rule is not taken: in a Rekha repo the rest comes from `make context`, and a copy would be a second truth.)
- **Acceptance lines are the owner's.** A session may tick one, with the PR number. Rewording or removing one needs a decision id on that line.
- **The PR that does a slice also updates the plan:** its row, `Updated`, and `Next step`. So the plan is true at every merge.
- **`Next step` is never empty** while the status is `active`.
- **Notes stay under 20 lines.** Older ones become a trap, a check, or nothing.
- **Done:** every acceptance line ticked and every PR row merged → `make plan-done NAME=…` moves it to `docs/plans/done/`.

**The check (`plan-shape`, in verify, with planted violations), for each file in `docs/plans/active/`:**

- the fixed sections exist, in order;
- `Status` is one of `active`, `paused`, `done`, `dropped`;
- `Modules` are real;
- every acceptance line has an id;
- PR rows use the fixed status words;
- `Next step` isn't empty;
- every decision id exists (the R033 reference check already does this).

`make health` (not verify): an active plan not updated for 14 days; a plan whose rows are all merged but still in `active/`.

**Skill and template changes:**

- **`task` skill, step 1:** if the task names a plan, or `make context` lists one for the module, read the plan first and start from `Next step`.
- **Step 3:** when a task must be split, `make plan`, and the owner agrees the slices.
- **Step 12:** the handoff note starts with `Plan: docs/plans/active/<name>.md` when there is one. It holds only what belongs to the session, and never restates the plan.
- **The task template** gains "Part of plan".
- **The PR template** gains "Plan: <file>, slice n of m".
- **`make context`** lists active plans for a module, so another task in the same module sees the work in flight.

### Defer to v0.1

- A check that an acceptance line didn't change against `origin/main` without a decision id.
- A check that a PR naming a plan also changes the plan file.
- PR status filled in from GitHub.
- Acceptance ids linked to tests; the QA agent reading the plan's acceptance lines.

### Effort

About 4–5 hours: the template and `make plan` / `make plan-done` (1.5); the check and planted violations (1.5); skill, handoff and template edits with tests (1.5); the spec section (0.5).

---

## The growth eval (v0.1)

**The question:** as a repo grows, does a Rekha repo keep an agent more correct than a bare one, and does `make context` add to that?

### What exists to build on

| Benchmark | What it shows | Source |
|---|---|---|
| SlopCodeBench | Agents extend their own code over 196 checkpoints. Erosion rose in 77% of runs and redundant code in 75.5%. Quality prompts lowered the starting level by up to a third but "did not change the rate of degradation" | [arXiv 2603.24755](https://arxiv.org/abs/2603.24755) (abstract) |
| SWE-CI | 100 tasks from real histories averaging 233 days and 71 commits; maintainability shown by how correctness changes over time | [arXiv 2603.03823](https://arxiv.org/abs/2603.03823) (abstract) |
| SWE-EVO | 48 release-to-release tasks; the best model reached about 25% | [arXiv 2512.18470](https://arxiv.org/abs/2512.18470) (reported) |
| Needle in the Repo | 13.3% of results passed every functional test and failed a hidden structure check; dependency control scored 4.3% | [arXiv 2603.27745](https://arxiv.org/abs/2603.27745) (abstract) |
| RepoReuse | Duplicated logic in half the chains by turn 5, invisible to pass rates | [arXiv 2609.35357](https://arxiv.org/abs/2609.35357) (abstract) |
| Field studies | After adopting AI coding tools: a short speed gain, then lasting rises in static-analysis warnings (+30%, +18%) and complexity (+41%, +39%) | [arXiv 2511.04427](https://arxiv.org/abs/2511.04427), [arXiv 2601.13597](https://arxiv.org/abs/2601.13597) (reported) |

**Two lessons for the design:** functional tests alone will miss the decay, so hidden structure checks are needed. And prompts changed the start, not the slope, so the eval must measure the slope.

### Design

**Arms** (the same stack, model and feature list):

1. **Bare:** the pack's code and tests, with no Rekha rules, hooks, skills or docs beyond a short README.
2. **Rekha:** a full render at High, with step 2 of the task skill reading "the last 20 decisions".
3. **Rekha + context:** the same, with `make context` in step 2.

**Growing the repos.**

- A fixed script of 100 small features for the made-up ordering tool. Each has acceptance criteria and the owner's decisions written out in advance. About one in ten reverses an earlier decision.
- Each arm's agent builds them in order, one fresh session per feature, with caps on turns and budget.
- Each arm grows its own repo, because the claim is about the cumulative effect.
- Snapshots are tagged at 10, 50 and 100 features.
- As a control, the snapshots of arm 2 are also given to arm 3, so the effect of `make context` is measured on identical code.

**Probe tasks.** The same five at every snapshot, three fresh runs each:

1. A feature inside one module.
2. A feature that needs a workflow across three modules.
3. A change where the decision that matters is old (written before feature 10) and a newer, similar-looking one is a distractor.
4. A change to a behaviour rule that has two entry points.
5. A bug fix whose cause is in a lower module.

**Measured, by scripts:**

| Measure | How |
|---|---|
| Violations | Rekha's own checks run from outside on every arm's result (the bare arm never sees them) |
| Duplication | A clone detector over the diff, and a probe built so that an existing helper should be reused |
| Regressions | A hidden test suite for all earlier features |
| Missed requirements | Hidden acceptance tests per probe |
| Decision recall | The tool log: was the planted old decision read before the first edit? Was the superseded one followed? |
| Correction rounds | Failing verify runs before a passing one, capped; plus rounds of a fixed scripted reviewer |
| Cost | Tokens, turns and time |
| Slope | Each measure at 10, 50 and 100; the result is the trend, not one number |

**Size:** 300 build runs (100 features × 3 arms) and 135 probe runs (3 arms × 3 snapshots × 5 probes × 3 runs), plus the control. The builds are done once and reused.

**Reported as** one table per measure, arm by snapshot, with the run-to-run spread; and the release notes say where Rekha didn't win (section 11's rule).

**Limits to state:** one stack, made-up features, one pinned model, and small features. It shows a direction, not a guarantee.

**Reused later:** the repo-behaviour evals of section 11 can use the feature-50 snapshot as their starting repo, which is more honest than a fresh render.

---

## What else is missing, ranked by impact

| # | Gap | Evidence | Recommendation |
|---|---|---|---|
| 1 | **Superseded decisions are served as current.** R033 planned supersession for v0.1 | Stale instructions are followed about 90% of the time; related-but-wrong text lowers accuracy | **v0**, inside A (counted there) |
| 2 | **A killed worker leaves a job in `doing` for good.** No build branch schedules Procrastinate's stalled-job retry | Procrastinate's own docs | **v0** if jobs are on: one periodic task, about 1 hour (counted in B) |
| 3 | **Claude Code's auto memory is a second truth outside the repo.** It is on by default, kept per machine, loaded at the start of each session (the first 200 lines), and invisible to teammates and checks. Section 10 already says lessons belong in the repo | [Memory docs](https://code.claude.com/docs/en/memory.md) (read): "Auto memory is machine-local" | **v0:** `"autoMemoryEnabled": false` in the rendered project settings, about 0.5 hour. The owner's call: some people like the feature |
| 4 | **Duplicate logic grows unseen.** No check or metric for it | RepoReuse; SlopCodeBench; Needle in the Repo | **v0:** free with A, since `make context` prints the module's public API ("look before writing a helper"). **v0.1:** a duplication number in `health` that may only go down, and the weekly cleanup uses it |
| 5 | **Complexity and file size creep.** No limit on function complexity or file length | Field studies: +39–41% complexity; erosion in 77% of runs | **v0.1:** ruff's complexity and size rules, report-only at first, tracked by `health` |
| 6 | **Event names are plain strings with hidden listeners.** A typo means a handler never runs, with no error. This is hidden wiring, which section 04 bans | Rekha's own design rule | **v0:** `make context` lists senders and listeners (in A). **v0.1:** names as constants, and a check that each has both ends |
| 7 | **Adapter writes aren't idempotent by rule.** A retried job can charge or send twice | Brandur; the saga sources | **v0:** one line in the `add-adapter` skill and the adapter scaffold (in B). **v0.1:** a check |
| 8 | **Parallel branches collide on shared files:** two migrations with the same number; `nav.ts`; `rules.md` | [django-linear-migrations](https://github.com/adamchainz/django-linear-migrations) turns a migration clash into a plain git conflict (reported); practitioner reports name shared bookkeeping files as the usual clash ([one write-up](https://flaviocopes.com/parallel-agent-conflicts/), anecdotal) | **v0.1:** the migration marker file per app, and branch protection that needs the branch up to date before merge. Watch `nav.ts` in the first user's repo before changing it |
| 9 | **No policy for a flaky test.** R-TESTS forbids skipping, so an agent facing a flaky test can only loop or hand back | Section 08's "CI failed after 2 rounds" hand-back covers it partly | **v0.1:** a "flaky" label and task, rerun counts in `health` |
| 10 | **Slow queries added one loop at a time** (a query inside a loop on a list screen) | Thin: I found no study on agents and this. One report of AI-written code costing 5–8% more compute ([LeadDev](https://leaddev.com/software-quality/ai-code-is-correct-and-still-costs-you-more), reported) | **v0.1, low:** a query-count assertion in the list-endpoint scaffold. Skip if the first user doesn't hit it |
| 11 | **Acceptance lines aren't linked to tests** | The requirement-marker practice | **Skip for now.** The QA agent covers it at High. Revisit with D's acceptance ids |
| 12 | **No signal that a module has grown too big to hold in one context** | Agents fail more as changes spread (section 04) | **v1:** a `health` finding on module size, with "split it" as an owner decision |
| 13 | **No loop from production errors back to tasks** | — | **v1,** with measuring agents (R013) |

---

## Owner decisions needed (R041 onward), each with my pick

1. **Supersession moves from v0.1 into v0,** as part of A. *My pick: yes.*
2. **Every decision names its modules; `repo` is the word for setup decisions.** *Yes.*
3. **A workflow's owner must sit above every module it calls; the scaffold refuses otherwise.** When the starter is a peer, the layer map changes by a decision. *Yes.*
4. **Workflows need background jobs.** With jobs off, only the one-transaction rung exists. *Yes.*
5. **Wiring tests are required at High only;** Medium lists the gap in `health`. *As approved.*
6. **A plan file only for features of more than one PR.** *Yes.*
7. **Auto memory off in the rendered project settings.** *Yes, at every level.*
8. **The `make context` reminder is a warning in v0,** a failing check only if the growth eval shows it's skipped. *Yes.*

## Where each piece lands

| Piece | Spec sections | Plans |
|---|---|---|
| A + R033 | 02, 04 (targets, tree), 05 (R-MAP, a decision check), 08 (steps 2, 4, 9), 09 (reviewers), 13 (decision format) | 01 T8 (`decision.py`), 02 T8, 03 T4, 05 T3–T6, 07 T1–T3 |
| B | 04 (module shape: `workflow.py`; `core`), 08 (step 6), 09 (`add-workflow`, the safety reviewer) | 02 T3 (core), 02 scaffolds, 05 T5–T6, 07 T1 |
| C | 05 (R-RULES, the never menu), 13 (`rules.md` entry) | 03 T1 and T4 (`rule_test.py`, the harness), 05 T5 (`add-check`), 07 T1 |
| D | 04 (tree), 08 (steps 1, 3, 9, 12), 07 (handoffs) | 02 T8 (templates), 03 T4 or T8 (`plan-shape`), 05 T3 |
| Growth eval | 11 (a sixth layer or part of layer 5), 12 (v0.1) | A new plan in v0.1 |

## Sources

**Context**
- [Anthropic: Effective context engineering for AI agents](https://www.anthropic.com/engineering/effective-context-engineering-for-ai-agents) (Sep 2025)
- Claude Code docs: [memory and instruction files](https://code.claude.com/docs/en/memory.md), [skills](https://code.claude.com/docs/en/skills.md), [subagents](https://code.claude.com/docs/en/sub-agents.md)
- [Aider: repository map](https://aider.chat/docs/repomap.html) and [the 2023 write-up](https://aider.chat/2023/10/22/repomap.html)
- [Sourcegraph: How Cody understands your codebase](https://sourcegraph.com/blog/how-cody-understands-your-codebase) (Feb 2024)
- [Cursor: rules](https://cursor.com/docs/context/rules) and [Improving agent with semantic search](https://cursor.com/blog/semsearch) (Nov 2025)
- [Codex: AGENTS.md](https://developers.openai.com/codex/guides/agents-md)
- [Embeddings vs. Grep](https://arxiv.org/abs/2611.20455) · [Agent Retrieval Bench](https://arxiv.org/abs/2607.24882) · [Is Grep All You Need?](https://arxiv.org/abs/2605.15184) · [LocAgent](https://arxiv.org/abs/2503.09089)
- [Lost in the Middle](https://arxiv.org/abs/2307.03172) · [Chroma: Context Rot](https://www.trychroma.com/research/context-rot) (Jul 2025)
- [log4brains](https://github.com/thomvaill/log4brains) · [adr-tools](https://github.com/npryce/adr-tools) · [MADR](https://github.com/adr/madr)
- From `no-two-truths.md`: arXiv 2610.30571 (stale instructions), arXiv 2602.11988 (context files), the Vercel eval

**Workflows**
- microservices.io: [Saga](https://microservices.io/patterns/data/saga.html), [Transactional outbox](https://microservices.io/patterns/data/transactional-outbox.html)
- [Brandur: Implementing Stripe-like idempotency keys in Postgres](https://brandur.org/idempotency-keys)
- [Saga pattern in a modular monolith](https://milanjovanovic.tech/blog/saga-pattern-modular-monolith) (Aug 2026)
- Procrastinate: [Django connector source](https://github.com/procrastinate-org/procrastinate/blob/main/procrastinate/contrib/django/django_connector.py), [locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/locks.html), [queueing locks](https://procrastinate.readthedocs.io/en/main/howto/advanced/queueing_locks.html), [retry](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html), [stalled jobs](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html), [issue 502](https://github.com/procrastinate-org/procrastinate/issues/502)
- [Django 6.0 Tasks](https://docs.djangoproject.com/en/6.0/topics/tasks/) · [django-celery-outbox](https://pypi.org/project/django-celery-outbox/) · [DBOS Transact](https://github.com/dbos-inc/dbos-transact-py)
- [HackSoft Django styleguide](https://github.com/HackSoftware/Django-Styleguide) · [A very large Python monolith's layers](https://blog.europython.eu/kraken-technologies-how-we-organize-our-very-large-pythonmonolith/)

**Tests**
- [SWE-ABS](https://arxiv.org/abs/2603.00520) · [All Smoke, No Alarm](https://arxiv.org/abs/2606.18168) · [Over-mocked tests](https://arxiv.org/abs/2602.00409) · [RepoReuse](https://arxiv.org/abs/2609.35357)
- [Mutation-guided test generation at Meta](https://arxiv.org/abs/2501.12862) · [Agentic property-based testing](https://arxiv.org/abs/2510.09907) · [jamb requirement markers](https://jamb.readthedocs.io/en/latest/user-guide/pytest-integration.html)

**Plans**
- Anthropic: [Effective harnesses for long-running agents](https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents) (Nov 2025), [Harness design for long-running apps](https://www.anthropic.com/engineering/harness-design-long-running-apps) (Mar 2026)
- OpenAI: [Using PLANS.md for multi-hour problem solving](https://developers.openai.com/cookbook/articles/codex_exec_plans), [Run long-horizon tasks with Codex](https://developers.openai.com/blog/run-long-horizon-tasks-with-codex)
- [Böckeler: Kiro, spec-kit and Tessl](https://martinfowler.com/articles/exploring-gen-ai/sdd-3-tools.html) (Oct 2025) · [Kiro specs](https://kiro.dev/docs/specs/) · [Spec Kit in production](https://wavect.io/blog/github-spec-kit-production-guide/) · ["Spec Kit is free, waterfall was too"](https://world.hey.com/johnnybutler/spec-kit-is-free-waterfall-was-too-e94079f2)

**Evals and decay**
- [SlopCodeBench](https://arxiv.org/abs/2603.24755) · [SWE-CI](https://arxiv.org/abs/2603.03823) · [SWE-EVO](https://arxiv.org/abs/2512.18470) · [Needle in the Repo](https://arxiv.org/abs/2603.27745)
- [Speed at the cost of quality (Cursor adoption)](https://arxiv.org/abs/2511.04427) · [AI IDEs or autonomous agents?](https://arxiv.org/abs/2601.13597)

**Other gaps**
- [django-linear-migrations](https://github.com/adamchainz/django-linear-migrations) · [Parallel agent conflicts](https://flaviocopes.com/parallel-agent-conflicts/) (anecdotal)
