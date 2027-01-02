---
name: add-check
description: "Use when the owner gives a new rule (a \"never\"), or corrects the same thing a second time. It turns the correction into a check that is proven to catch it."
---

# Add a check

A correction made twice becomes a check, not another line of prose.

### 1. Say the rule back
One sentence, a "never" or an "always", in the owner's words. Two rules are done one at a time.

### 2. Pick its check

| Capability | Kind of rule | Parameters |
|---|---|---|
| `boundary` | Never import across a line | `from`, `to` (modules) |
| `banned-api` | Never call or use X outside Y | `pattern`, `allowed` |
| `generated-path` | Never edit certain files (generated) | `glob` |
| `immutable-path` | Never edit certain files | `glob` |
| `immutable-record` | Never change or delete a record | `table` (`module.Model`) |
| `scoped-data` | Never show one organisation's data to another | `models` |
| `pii-guard` | Never log or send personal data | `patterns`, `places` |
| `ask-gate` | Never do X without the owner | `commands`, `paths` |
| `rule-test` | A behaviour rule | `module` |

- **`banned-api`:** give what code holds: the web address (`graph.example.com`), the package as code imports it (`stripe`), the function (`requests.post`), the setting (`PAY_API_KEY`). One rule names one thing: a service reached by an address and by its SDK takes two.
- **`rule-test`:** the check is the rule's own table test, `test_<slug>_table` (`test_r_never_<number>_table` for a never) in the module's tests, run over cases that start `blocked`, `allowed` and `boundary`.
- **`ask-gate`:** a change to one of its paths needs a decision that quotes the owner and names the file; its commands are refused by the guard, so only the owner runs them.
- **A rule that guards something outside** (a message, a payment) also gets a `banned-api` rule: the adapter is used only in `backend/modules/<module>/gateway.ts`. Then every way in goes through one place.
- **`scoped-data`:** Where the repo scopes data by organisation (the organisation rule in `docs/rules.md`, if this repo has one):
  - A link between two tables of organisations is `sameOrganisation(t, t.customerId, customers)`, never `.references(...)`: Postgres then refuses a link to another organisation's row.
  - A unique key names the organisation first: `unique().on(t.organisationId, t.number)`; so does an upsert's `target`.
  - Inside `unscoped("why", ...)` a new row needs its `organisationId` written out.
  - To work for every organisation in turn (a nightly job): read the ids in `unscoped`, then one `scoped(id, ...)` for each, so one that fails doesn't stop the others.

If nothing fits, it is `prose-only` with a `reason`: written down, and nothing fails when it is broken. Say so to the owner.

### 3. Write it down and render
1. Add the never to `.rekha/profile.json` under `nevers`: `id` (the next `R-NEVER-<n>`), `text`, `capability`, `params`.
2. `make decision NAME=<short-name> MODULES=<module or repo> RULES=R-NEVER-<n>`, with the owner's words quoted.
3. `rekha render --profile .rekha/profile.json` writes the check's settings, a planted test that breaks the rule on purpose, and prints the entry for `docs/rules.md`: add it there. Without `rekha` on PATH, ask the owner to open the repo with the Rekha plugin on.
4. `make verify`. The planted test proves the check catches the rule being broken.

## A rule that waits

A rule about code that isn't written yet (a model, a table test) is pending: nothing checks it. When that code exists, `make rule-activate RULE=<id> TARGET=<module or module.Model>` switches it on. A pending rule's module that gets a new way in (a route, a job, a later action) fails `make verify` until you switch the rule on or write `- Entry points: none apply yet (checked: <every way in>)` on its entry.

Where something is at stake (`docs/facts.md`), a behaviour rule also has a test through each way in, for `blocked`, `allowed` and `boundary`, named `wired <rule id> <way in> <case>`, with the address written out in its call and nothing imported from `logic.ts`; or a `- Not applicable: <way in> (<reason>)` line.

A rule never goes back to pending. To retire one, remove it from the profile with a decision that names it on its `- Rules:` line.

## An exception, not a rule

A package inside its waiting time, an advisory or a scanner hit is excused in `.rekha/exceptions.toml`, with `rule`, `target`, `reason`, `written`, `expires` (at most 90 days later) and the `decision` that quotes the owner.
