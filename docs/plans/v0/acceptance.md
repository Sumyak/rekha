# Rekha v0: the acceptance record

> **History.** v0 was built from these plans, then cut to the lighter Rekha (R104, R106, 26 Dec 2026). What holds now is in `docs/spec/`; where a plan differs, the spec wins. The plans stay as the record of what was tried.

Plan 07 T7. What was run, on what, and what came out; what wasn't run, and why. Written on 2026-12-21, on `main` at 74ad7c9 (pull request #45); the commits that come with this record change only documents and `tests/test_docs.py`.

**Where v0 stands:** built, and still being tried out. Steps 1, 3 and 6 are recorded below from local runs. Steps 2 and 7 make paid model calls and wait for the owner's yes. Steps 4 and 5 need the owner and a second person: a dry run of step 4 passed, and the real run is still to come. Until step 4 is done the README's status line stays as it is.

| Step | v0 test (overview, "v0 is done when") | Result |
|---|---|---|
| 1 | 1: the samples render, verify and catch every planted violation | Passed locally; no GitHub CI (below) |
| 2 | 5: the plugin's own evals | Not run: no eval cases yet, and running them makes paid calls |
| 3 | 3: each never has a check that fails on a planted violation | Passed for the never in force; two wait for their code; the `add-check` part not done yet |
| 4 | 2: `/rekha:init` for the first user's product | Pending (owner-run); a dry run passed |
| 5 | 4: a second person runs the `task` skill | Pending |
| 6 | 6: the six acceptance scenarios | Passed on 19 Dec (pull request #42); partly again in the sample run |
| 7 | 7: the with-and-without proof | Not built or run: paid calls |
| 8 | 8: production access and the guard | Production reads are off in v0; the R055 live check not run yet |
| 9 | Open questions | Listed below |

## Step 1: the samples (test 1)

**GitHub's checks don't run for this owner.** The account's billing is blocked, and the owner won't pay for GitHub ("girhub billing not gonna sort, gonna use the same state"; "no money", R086), so Actions don't run there. Paid model calls, the evals among them, wait for the owner's yes. Rekha's own repository has no `ci.yml` either: plan 07 T4 and T5 (its `samples`, `unit` and `guards` jobs) aren't built, and `.github/workflows/` holds only `evals.yml`. So this step is recorded from the local runs written in the pull requests' bodies.

| Run | Where | Result |
|---|---|---|
| `make verify` (format, lint, types, every test but `-m sample`) | Pull request #45, on the tree before its last commit, which changes only `tests/samples/` | 8356 passed, 16 skipped (37 min 48 s) |
| `pytest -m "not sample" tests/samples`, ruff and pyright | Pull request #45, after its last commit | 48 passed; clean |
| `pytest -m sample tests/samples` (both sample profiles, every step) | Pull request #45 | 12 passed (37 min 9 s) |
| The guard's own tests inside a rendered `regulated-high` sample | Pull request #45 | 3952 passed |
| `make verify` | Pull request #44 (R087), on 29dfd72 | 8310 passed |

Pull request #45 merged as 74ad7c9 on 2026-12-20.

**Per profile,** as the sample run proves it (`tests/samples/steps.py`, `IN_FORCE` and `RESTING`; `test_sample_repo` asserts that nothing is unproven, that the proven list is exactly `IN_FORCE`, and that health reaches level 3):

| Profile | Rules in force | Proofs needed and shown | Resting (wait for their code, listed by `health`) | Health |
|---|---|---|---|---|
| `regulated-high` | 35: R-A11Y, R-AI, R-ASK, R-CLOCK, R-COOLDOWN, R-CVE, R-DEPS, R-DONE, R-ENV, R-GEN, R-GIT, R-GUARDS, R-LAYERS, R-LINKS, R-LOCK, R-LOGS, R-MAP, R-MERGE, R-MIGR, R-NAV, R-PII, R-PR, R-PURE, R-ROLES, R-ROLESPLIT, R-RULES, R-SAST, R-SECRETS, R-STAGE, R-STATES, R-TENANT, R-TESTS, R-TODO, R-TOKENS, R-NEVER-1 | 40 (a rule may need more than one: a planted test and a guard case, or two capabilities) | R-APPEND, R-NEVER-2, R-NEVER-3 | Level 3 |
| `prototype-low` | 21: R-A11Y, R-COOLDOWN, R-CVE, R-DEPS, R-DONE, R-GEN, R-GIT, R-LINKS, R-LOCK, R-MAP, R-MIGR, R-NAV, R-PR, R-ROLES, R-ROLESPLIT, R-RULES, R-SAST, R-SECRETS, R-TESTS, R-TODO, R-NEVER-1 | 23 | R-NEVER-2 (prose only), R-NEVER-3 | Level 3 |

Level 3 is the highest `health` has in v0: level 4 (ready for unattended) is v0.1. GitHub's side (branch protection, code owners on the server) is "not applicable" in a sample, which has no remote.

## Step 2: the plugin's evals (test 5)

**Not run.** `evals.yml` is there (started by hand or weekly, never on a pull request; model, judge, 3 runs per case and the 0.8 threshold pinned), but it has no cases to run: plan 07 T6, the first three cases, isn't built. Running them calls a model, which costs money, and waits for the owner's yes.

## Step 3: each never, with its planted result (test 3)

The nevers in the `regulated-high` profile (`evals/profiles/regulated-high/profile.json`):

| Rule | Kind of check | Planted result in the sample run |
|---|---|---|
| R-NEVER-1 "Never call the payment provider outside payments" | `banned-api` | In force. Its planted violation (`backend/tests/rules/planted/r_never_1.py`) is caught: "R-NEVER-1 banned-api planted" is in the proven list |
| R-NEVER-2 "Never change a signed agreement" | `immutable-record` (`orders.SignedAgreement`) | Pending: the model isn't written, so there is nothing to plant yet. `health` lists it; once the model exists `make verify` fails until it is switched on |
| R-NEVER-3 "Never send an order reminder after 9 pm" | `rule-test` (module `orders`) | Pending in the sample as rendered. The `plan08` step, in a copy, writes a route, the table test and the wiring tests, switches it on with `make rule-activate` (decision 0001), sees `make verify` pass, then takes the `boundary` case away and sees it fail by name (`test_a_rule_is_switched_on_and_fails_by_name_without_its_proof`) |

The `prototype-low` sample has the same shape: R-NEVER-1 (`banned-api`) caught, R-NEVER-2 prose only, R-NEVER-3 pending and switched on in the `plan08` step's copy.

**"Add one new never of each menu kind with `add-check` in a scratch render": not done yet.** `add-check` is a skill an agent follows, and nothing runs it without AI. The nearest proof, all in `make verify`: `tests/checks/test_variants.py` renders the `all-nevers` profile, one never of each of the nine menu kinds and one prose-only never, and checks that each is recorded, is active or pending as its kind says, and has a planted test in the shape its kind needs; it runs the `banned-api` and `pii-guard` planted tests there. Scenario 2 changes a `banned-api` never the way the skill says (step 6).

## Step 4: `/rekha:init` for the first user (test 2, owner-run)

**Pending.** The owner hasn't run `/rekha:init` for the first user's product yet, so nothing is recorded for "verify passed first time", the time the questions took, or what the owner marks "missed" or "not reached yet". No transcript is saved yet (`evals/transcripts/`).

**A dry run** of the first user's answers on 21 Dec 2026, without the interview's chat: rendered, `make setup` and `make verify` all passed with no hand fixes. 3952 guard tests, 317 unit tests and 85 TypeScript tests passed; `make verify` took 1065 s (from the dry run's local output, not recorded in a pull request). It found one bug: the setup listed the module map lowest layer first, while the repo reads it top to bottom, so an agent following the `init` skill would have turned the product's architecture upside down. Fixed in R087 (pull request #44).

## Step 5: a second person runs the `task` skill (test 4)

**Pending.** It needs the repo of step 4 and a second person. Nothing to record yet for: question asked, decision logged, tests first, evidence attached, pull request opened.

## Step 6: the six scenarios (plan 08 T17)

Each is a `sample` test in `tests/scenarios/`, in a repo rendered and installed for it, with no AI. Run together in pull request #42 on 19 Dec: `uv run pytest tests/scenarios -m sample`, 11 passed (15 min 36 s), each one also seen red with a deliberate break in Rekha's source (13 breaks). They are not part of the sample run (`pytest -m sample tests/samples`), and haven't been rerun since; pull requests #43 to #45 came after. The sample run's `plan08` step repeats parts of two, with the scenarios' own helpers.

| # | Scenario | Test | Profiles | In the pull request #45 sample run |
|---|---|---|---|---|
| 1 | The first behaviour rule becomes real | `test_rule_becomes_real.py` | full-high, min-low | In part: `plan08` switches a behaviour rule on and fails it by name without a proof |
| 2 | The owner changes their mind | `test_owner_changes_mind.py` | full-high (an agent merges), min-low | No |
| 3 | A critical module added after init | `test_critical_module_later.py` | full-high | No |
| 4 | Two workers race after a failure | `test_two_workers_race.py` | full-high (two tests) | No |
| 5 | A fresh agent resumes after another pull request merged | `test_resume_after_another_pr.py` | full-high, min-low | In part: `plan08`'s plan, whose claim `make plan-resume` reruns and stops believing once it fails |
| 6 | An outside service acts, and the worker dies before recording it | `test_outside_action_failure_window.py` | full-high (with and without an idempotency key) | No |

Simulated in them: time (database timestamps moved back), the payment gateway (the scaffold's fake) and `gh` (scenario 2). The workers, the kill, the queue and the claims are real.

## Step 7: the proof (plan 08 T15)

**Not built and not run.** It runs coding agents on two control tasks and three probe tasks, with and without plan 08's parts: 30 runs to start, 42 at most (R090). Those are paid model calls, and wait for the owner's yes. Until it runs, no addition of plan 08 has a keep, simplify or inconclusive call, and v0 test 7 stays open. No decision has moved it to v0.1.

## Step 8: production access and the guard

- **Plan 09 T12's attack review: not done.** Plan 09, the production reader, moved to v0.1 whole (R064). In v0 production reads are off at every level (R057): the old reader refuses to run, and nothing replaces it. So v0 test 8 holds in the sense that nothing reads production; the reader and its attack review come with v0.1.
- **R055's live check:** `docs/research/admin-bypass-live-check.md` is there, with its steps, and says "Status: NOT YET RUN". It needs the owner's GitHub account and the agent's on a throwaway repository. Its results section is empty.
- **The Claude Code versions the transcript fixtures were recorded on (R056):** 2.1.329 and 2.1.337 (in the terminal), `core/guard/tests/fixtures/transcripts/claude-code-2.1.329.jsonl` and `claude-code-2.1.337-terminal.jsonl`. `core/guard/transcript.py` also names shapes measured on 2.1.332 and on 2.1.2xx and 2.1.3xx, without a recorded fixture.

## Step 9: open questions

**The overview's spec questions (SQ1–SQ22, `00-overview.md`).** The plans were written on each recommendation, so nothing was blocked, but no owner answer to any of them is recorded in `docs/decisions.md`. They stay open for the owner's yes:

| # | Topic | Status |
|---|---|---|
| SQ1 | The profile's module list | Still open; built on the recommendation |
| SQ2 | Exact pins in `pack.toml` | Still open; built on the recommendation |
| SQ3 | The render writes no lockfiles | Still open; built on the recommendation |
| SQ4 | `rekha check preflight` and `profile` | Still open; built on the recommendation |
| SQ5 | `rekha interview next / answer / playback / confirm` | Still open; built on the recommendation (the interview was later shortened by R069) |
| SQ6 | Detailed questions defaulted, B5, E7 and F3 settable | Still open; built on the recommendation |
| SQ7 | Rules waiting for their code are pending | Still open; built on the recommendation; plan 08 T9 gave pending an end, and activation is R088 |
| SQ8 | The sample profiles' coverage | Still open; built on the recommendation |
| SQ9 | No devcontainer or watchdog in v0 | Still open; built on the recommendation |
| SQ10 | Re-render and owned files | Still open; built on the recommendation |
| SQ11 | Data-driven checks and the registry test | Still open; built on the recommendation |
| SQ12 | Formats added to section 13 | Still open; built on the recommendation |
| SQ13 | CODEOWNERS from Medium up | Still open; built on the recommendation |
| SQ14 | R-STAGE's banned flag names | Still open; built on the recommendation |
| SQ15 | No `LICENSE` rendered | Still open; built on the recommendation |
| SQ16 | `make health ONLY=dep-audit`, `.rekha/exceptions.toml` | Still open; built on the recommendation |
| SQ17 | No deploy wrapper; `prod_query.py`'s limits; `add-dep`'s numbers | Still open for the deploy wrapper and `add-dep`; the production reader part is settled by R053, R057 and R064 |
| SQ18 | The agent's token and the identities | Still open; built on the recommendation |
| SQ19 | Decision 0001 and duplicate ids | Still open; built on the recommendation |
| SQ20 | Health's score, exit code, doc age and screenshot widths | Still open; built on the recommendation |
| SQ21 | R-PURE read as R-RULES in section 13 | Still open; built on the recommendation; section 13's addition of 2026-12-21 notes it |
| SQ22 | Claude Code setting names checked against the docs | Still open; built on the recommendation |

**Plan 08's "Open for the owner" (OQ1–OQ14).** All answered by the owner on 15 Dec:

| # | Question | Answer |
|---|---|---|
| OQ1 | An ordinary push of the task branch | R054 |
| OQ2 | `enforce_admins` and the admin bypass | R055 |
| OQ3 | The acceptance scenarios | Approved, with a sixth (review notes, "Third review settled": "your picks man, main is automated, least distraction + agent native"); no row of its own in `docs/decisions.md` |
| OQ4 | Renovate's Postgres digest | R058 |
| OQ5 | Activating a rule | R088 |
| OQ6 | A very long never | R089 |
| OQ7 | The proof's size | R090 |
| OQ8 | When instructions disagree | R091 |
| OQ9 | Where the production-data choice is kept | R092 (plan 09, v0.1) |
| OQ10 | Plan 09's size | R093 (plan 09, v0.1) |
| OQ11 | Columns that can never be listed | R094 (plan 09, v0.1) |
| OQ12 | "Since the owner last looked" | R095 |
| OQ13 | Where "the owner typed it" is read | R096 (text marked as pasted doesn't count; known limit: today's transcripts mark no paste, so pasted text counts in practice) |
| OQ14 | Who records a Renovate bump | Superseded by R060, as R063 narrows it |

## Not v0: what comes after

- **v0.1, by decision:** plan 09, the production reader (R064); the design reviewer and the QA agent (PQ7); running unattended, the box and health level 4; layered rulesets (R055); `rekha change`; checks on flows; function-level gateways; the automatic break-the-rule proof and CI-posted test evidence (R050); the growth eval. Section 12's addition of 2026-12-21 has the list.
- **Waiting for the owner's yes on paid calls, still in v0:** the plugin evals (step 2, which also needs plan 07 T6's cases) and plan 08's proof (step 7, T15).
- **Add-ons after v0:** the break-in test, `/rekha:pentest` (R083), offered and never forced.
- **Not built, and no decision moves it:** Rekha's own CI workflow (plan 07 T4 and T5), which GitHub wouldn't run for this owner anyway; the local runs above stand in for it.
