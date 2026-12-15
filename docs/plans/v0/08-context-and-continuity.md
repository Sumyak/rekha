# Context and continuity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** As a rendered repo grows, an agent still finds what applies to its change, a decision still has one home, a flow across modules survives a crash and a second run, a behaviour rule is proven at every way in, and a feature spread over several PRs can be picked up by a fresh session. Each addition is kept only if a small with-and-without proof shows it helps.

**Architecture:** One rule covers all of it: **every fact has one home, and views are computed, never stored.** Setup facts live in one owned file (`docs/facts.md`). A decision says what it is about in its own lines; its status is derived from newer decisions, and a merged decision never changes (the guard's existing "committed files never change" rule enforces it, not a second check). `make context` is a stdlib script that joins decisions, rules, exceptions, plans and the parsed code at call time and prints three tiers under a hard cap; it writes nothing to the repo (`CHANGED=1` also leaves a git-ignored snapshot for the reviewers). Flows across modules come in three kinds with one small `core` helper and no workflow engine. Rule tests at High go through the real endpoint or job. A feature plan is one file with evidence per acceptance item and a fixed resume routine. The reminder to run `make context` is one line in each module's `AGENTS.md`, which Claude Code loads the first time the agent reads, writes or edits a file in that module: no hook.

**Tech Stack:** Python 3.13 standard library (`ast`, `tomllib`, `json`, `subprocess` for git), Jinja2, pytest and pytest-django, Procrastinate (the pinned version in `pack.toml`), Docker Compose, Renovate, `claude -p` for the proof.

**Spec:** `docs/spec/02-commands.md`, `04-repo-it-writes.md`, `05-enforcement.md`, `08-task-flow.md`, `09-skills-and-reviewers.md`, `10-health-and-cleanup.md`, `11-testing-rekha.md`, `12-roadmap.md`, `13-file-formats.md`; `review-notes.md` (the R033 section, "Outside review", R041–R050, "second pass: verified facts"); `docs/research/context-and-workflows.md`, `no-two-truths.md`, `architecture-for-agents.md`, `ui-navigation.md`, `pilot-lessons.md`. Where this plan and the research differ, the review notes decide, and the difference is listed under "Where this plan departs from the research".

## Global Constraints

- **One home per fact.** Nothing `make context` prints is stored. `docs/facts.md` is the only place a setup fact is written. Skills, reviewers and plans cite ids and paths, never copies.
- **Decisions stay immutable.** "Supersession lives on the newer decision; status is derived" (second pass, c). No `Status:` line. A decision file that is on `origin/main` may not change by one byte. One enforcement only: the guard's committed-only path rule (the hook blocks the edit; `ci.py`'s immutable check fails the PR), the same machinery R-MIGR uses.
- **History is never re-checked.** Merged decisions, `docs/plans/done/` and `docs/handoffs/` may cite a rule or a module that no longer exists. No check fails them for it, because they can't (or shouldn't) be edited; `make context` lists a current decision's dangling rule under "Unresolved" instead.
- **No universal "code wins".** When a current decision and the code or the registry disagree, the agent asks the owner with its pick. `make context` lists the disagreement under "Unresolved".
- **`make context` output is capped:** 120 lines and 8,000 characters for a module view, 150 lines for `CHANGED=1` (every reviewer reads it too). "Always disclose what was omitted; never truncate critical rules."
- **Flows:** "No workflow engine." Three kinds only. With background jobs off (E4 = no) only the one-transaction kind exists (R044). A flow's owner sits above every module it calls (R043).
- **Rule tests:** wiring tests are required at High only; Medium lists the gap in `health`; Low is unchanged (R046). The cases are R050's three: blocked, allowed, boundary.
- **A plan file only for a feature of more than one PR** (R046).
- **The `make context` reminder is a warning** in v0 (R046): the line in each module's `AGENTS.md` (T12), loaded by Claude Code on the first read, write or edit in that module. This plan adds no hook, no click, no permission prompt and no new ask-first item except R044's. No step tells an agent to write under `.rekha/` (the guard blocks agent writes to `.rekha/logs/` and asks for a click on `.rekha/**`).
- **Full CI stays.** `CHANGED=1` reports; it never selects tests for CI (second pass, e).
- **Nothing is added to the Stop hook.** New verify steps run in fast mode only when their own files changed. This plan may add at most 10 seconds to `make verify` on the `regulated-high` sample.
- **No new rule id and no new capability.** Decision, plan, reference and render-fresh checks are instance kinds of `doc-fresh` (R-MAP). Wiring tests extend `rule-test` (R-RULES). The image digest extends `dep-lock` (R-LOCK). The capability count stays 30.
- Scripts written into the repo are stdlib-only Python (R025). Made-up examples only: orders, shops, refunds, reminders. Never name the first or second user's product, company or people; never copy their code (R006, R010). No cost figures.
- Branch `v0-08-facts-context`, cut from `main` after plans 03, 04b and 05 T1–T6 are merged. Lanes below work in their own worktrees and merge into it.

## Review Focus

1. **A year is not a decision id.** `2026`, ids inside fenced code, and vendored skills are not references. → T3 `test_years_code_fences_and_vendored_files_are_not_references`.
2. **A formatter rewrites a merged decision.** No formatter, in the hook or in pre-commit, may touch `docs/decisions/`, or the immutability check would refuse honest work. → T1 `test_formatters_skip_decision_files`.
3. **Must read is longer than the cap.** It is printed whole and says so; only the other tiers are cut. → T4 `test_must_read_is_never_cut_and_says_when_over_budget`.
4. **The job queue does not join the transaction.** If a rolled-back request still left a job, or a commit lost one, the action row is still the truth. → T7 `test_rollback_leaves_no_action_and_no_job`, `test_waiting_action_without_a_job_is_picked_up_by_the_sweep`.
5. **The worker never imports the handler.** Procrastinate's worker loads each app's `tasks.py` only, so a handler in a `workflow.py`, or a subscriber nobody imported, silently never runs there. → T7 `test_the_worker_finds_a_handler_by_its_name`, `test_subscribers_are_loaded_in_every_process`.
6. **A plan claims an item passes and it no longer does.** The resume routine reports it before any new work. → T10 `test_resume_lists_a_passing_item_whose_test_now_fails_and_exits_1`.
7. **A link the parser can't prove.** A router named by string, an event name: printed with `(?)`, never as certain. → T5 `test_string_named_links_are_marked_uncertain`.
8. **History cites what is gone.** A merged decision cites a rule that a later decision removed; it can't be edited, so the reference check must not fail it. → T3 `test_history_files_are_not_checked_for_references`.

## Where this plan departs from the research

| Research (`context-and-workflows.md`) | This plan | Why |
|---|---|---|
| A `Status:` line, rewritten on the old file by `SUPERSEDES` | No `Status:` line; status is computed | Second pass (c): decisions stay immutable |
| One module view, 150 lines, with `SECTION=` | Three tiers, 120 lines, `ALL=1` only | R049; a smaller cap and fewer switches |
| `CHANGED=1` = the module view for each touched module | An impact report: files, callers, areas, tests, rules, verify level | R049, second pass (e) |
| `core/workflows.py`: run rows, step log, `run.step`, `on_give_up` | `core/later.py`: one action row, three outcomes, no step runner | Second pass (f): "No workflow engine" |
| A Stop-hook nudge | The line in each module's `AGENTS.md`; no hook | A Stop hook can't let the agent stop and speak to it in one answer (guard fact F20); Claude Code already loads a module's `CLAUDE.md` (which imports its `AGENTS.md`) the first time the agent reads, writes or edits a file there, which is earlier than any edit hook ([memory docs](https://code.claude.com/docs/en/memory.md)) |
| Events stay for "a lower module tells a higher one" | The same, and no `notify_later` | A subscriber runs inside the caller's transaction, so one that needs a reliable after-commit step records its own later action there. One mechanism, not two |
| Endpoints read from `tools/routes.py` | Parsed from each feature's `endpoint.py` | `tools/routes.py` checks the frontend route tree, not the API |
| R033 check 1: no seeded template reads answers | Instruction templates read an allow-list; product documents get consistency tests | Second pass (d): `docs/rules.md` is seeded and renders `rules` |
| A plan file with ticked acceptance lines | Acceptance rows with status and evidence, `Last verified commit`, a resume command | R050, second pass (h) |

## Plan questions (for the owner; each with a pick)

The plan is written on the pick. Overturning one changes only the task named.

| # | Question | Pick | Touches |
|---|---|---|---|
| PQ1 | R050 lists "a 3-task growth probe" under v0.1. This plan runs a small with-and-without probe in v0 (a control task and three probe tasks), at one repo size. Growth (the same probe at 10, 50 and 100 features) stays v0.1. | Yes: v0 is not called done until T15 has run and its keep-or-cut calls are recorded. | T15, plan 07 T7 |
| PQ2 | Are `backend/modules/core/{later.py,models.py,tasks.py,apps.py}` and the core migration owned, like `scoping.py` and `append_only.py` (R032)? | Yes. Their tests stay the team's. A new table in `core` then needs a decision, which is right for shared plumbing. | T7 |
| PQ3 | May a superseded decision still be used as a grant (`merge.py 31 --decision 0007` after 0012 replaced 0007)? The hook already takes only unmerged decisions as grants; the wrappers take any decision that names them, so this matters for the wrappers and `ci.py`. | No. The wrappers refuse and name the newer decision. | T1 |
| PQ4 | AGENTS.md keeps the product's name and A1's first two lines (a description, not a decision). Every other profile-derived line moves to `docs/facts.md`. | Yes. | T2 |
| PQ5 | A yes/no behaviour rule has no boundary. May its entry say `- Boundary: none (<reason>)`? | Yes; the reviewer reads the reason. | T9 |
| PQ6 | When a plan file exists, the acceptance lines live in the plan and the task says "Acceptance: see the plan". | Yes: one home. | T10, T12 |
| PQ7 | To pay for this plan: the QA agent, the design reviewer and the third plugin-eval case move to v0.1 now; four health findings wait too (listed under "What gets lighter"). | Partly. The QA agent and the design reviewer move (already first and third on the slip list). `init-playback` and the four findings stay: the probe doesn't test init, and the cuts made in review (about 7 hours) pay for them. | Plans 05, 06, 07 |
| PQ8 | The caps: 40 lines and 4,000 characters for `docs/facts.md`, 120 lines per module view, 150 for `CHANGED=1`. | As written; T4 records the real sizes and lowers the cap if the sample is far under it. | T2, T4, T5 |

## Order, lanes and hours

At most four heavy agents at once. Hours are agent hours: build, then review by a different model.

| Task | What | Build · Review | Hours (build + review) | Needs |
|---|---|---|---|---|
| T1 | Decisions: tags, derived supersession, immutability | Opus · Fable | 3 + 1 | — |
| T2 | Facts: `docs/facts.md`, owned `CLAUDE.md`, instruction and product templates | Sonnet · Opus | 6 + 1.5 | T1 |
| T3 | Freshness: render-fresh, references, registry additions | Opus · Opus (second pass) | 2.75 + 0.75 | T2 |
| T4 + T5 | `make context`: module and feature views, three tiers, the cap; and `CHANGED=1`, the impact report (one lane, one build, one review) | Opus · Fable | 8 + 2 | T1 |
| T6 | Cut: the reminder is the module `AGENTS.md` line (T12) | — | 0 | — |
| T7 | Flows: the later-action record, recovery, stalled-job retry | Opus · Fable | 5.5 + 1.5 | — |
| T8 | Flows: `make new-workflow`, three kinds, generated tests | Opus · Opus (second pass) | 3.5 + 1 | T7 |
| T9 | Rule tests at High: entry points, cases, the single caller | Opus · Fable | 3.75 + 1.25 | — |
| T10 | Feature plans: the file, the shape check, resume | Opus · Opus (second pass) | 4 + 1 | T1 |
| T11 | Auto memory off; Postgres by digest | Opus · Opus (second pass) | 1.5 + 0.5 | — |
| T12 | Skills, reviewers, AGENTS.md and templates, in one pass | Sonnet · Opus | 5 + 1.5 | T1–T10 |
| T13 | Samples, golden files, layer 2 | Opus · Opus (second pass) | 3 + 1 | T12 |
| T14 | Spec additions, decision rows, overview | Sonnet · Fable | 2.5 + 0.5 | — (final pass after T13) |
| T15 | The proof: build, run, record, keep or cut | Opus · Fable | 6 + 1.5, and 2.5 to run | T13 |
| — | Health findings, built inside plan 06 | (plan 06) | 1.5 | plan 06 T2, T5 |

**Total: about 73.5 agent hours** (54.5 build, 15 review, 2.5 to run the proof, 1.5 inside plan 06). Down from about 80 after review: the reminder hook, `notify_later`, the `retried` case, `JSON=1`, the screens lines, the `gate` column, the second immutability check and the doc-fresh `decisions`/`plans` kinds were cut, and T5 shares T4's review. The proof gains a small-task control (six runs).

**Waves:**

1. **Wave 1** (about 6 hours): T1 ∥ T7 ∥ T11 then T9 ∥ T14 (first draft).
2. **Wave 2** (about 10 hours): lane A1 T2 → T3 ∥ lane A2 T4 → T5 ∥ lane B T8 (T9 finishing) ∥ lane D T10. T15's fixture and graders are built here, in the slot T8 frees.
3. **Wave 3** (about 7 hours): everything merged into `v0-08-facts-context`; T12, then T13. Golden files are regenerated once, here.
4. **Wave 4** (about 4 hours): T15 run and record; cuts applied; T14 final pass; the PR.

About three working days with four agents.

**Shared files.** `Makefile.j2`, the three `files.toml`, `verify_steps.toml.j2`, `pack.toml` and `core/api.py.j2` are edited by several lanes. Each lane only appends; on a merge conflict keep both sides (the rule plan 03's lanes used).

**If time runs short inside this plan,** these wait for v0.1, in this order: `make plan-resume STAMP=1`; the "Potentially affected" block of `CHANGED=1` (the inferred links; changed files, Must read, direct callers, tests and the verify level stay); the `Boundary` case (T9 keeps blocked and allowed; this needs the owner's yes, since R050 names it). T1–T4, T7's record and T15 never wait.

## How a task is tested here

As in plans 02 and 03: a static test under `tests/` (render a fixture profile, assert files and text), then tests inside the rendered tree, run with `-m sample`. Fixture profiles: `min-low`, `mid-medium`, `full-high`. `tools/context.py`, `tools/plan.py` and `tools/decision.py` are also tested as plain scripts against small hand-built trees under `tests/fixtures/context/`.

---

## File structure

```
core/templates/tools/{decision.py,context.py,plan.py}            owned, stdlib only
core/templates/docs/facts.md.j2                                   owned, at most 40 lines
core/templates/docs/{decisions/README.md.j2,decisions/0001-initial-setup.md.j2,plans/README.md.j2}
core/rekha/{render.py,manifest.py}                                `role` on seeded entries; `profile_sha256`
core/guard/{decisions.py,config.py,ci.py,wrappers/_common.py}     superseded grants; merged decisions never change
packs/django-react/templates/tools/context_stack.py               what the stack knows: imports, API, routes, jobs, events, tests; the registry and exceptions
packs/django-react/templates/tools/scaffold/{new_workflow.py,shapes/workflow/*}
packs/django-react/templates/backend/modules/core/{later.py,models.py,tasks.py,apps.py,migrations/0001_initial.py,management/commands/later_actions.py}
packs/django-react/templates/backend/conftest.py                  `run_job`, beside `client_as`
packs/django-react/templates/tools/checks/{doc_fresh.py,rule_test.py,registry.py,dep_lock.py}
packs/django-react/templates/backend/tests/rules/harness.py       `wired`
packs/django-react/templates/backend/modules/{core,accounts,ai,_module}/AGENTS.md*   the context line (R046's reminder)
packs/django-react/templates/{Makefile.j2,CLAUDE.md,AGENTS.md.j2,docker-compose.yml.j2,renovate.json.j2}
adapters/claude/templates/.claude/{settings.json.j2,skills/*/SKILL.md.j2,agents/*.md.j2}
evals/probes/plan08/{grow.py,decisions.toml,fixture/,tasks/,hidden/,grade.py,run.py}
tests/{core,pack,checks,skills,render,samples,probes}/test_*.py
```

---

### Task 1: Decisions: tags, derived supersession, immutability (R041, R042)

**Build:** Opus · **Review:** Fable (can any path show a replaced decision as current, or change a merged one?)

**Files:**
- Modify: `core/templates/tools/decision.py`, `core/templates/docs/decisions/README.md.j2`, `core/templates/docs/decisions/0001-initial-setup.md.j2`, `packs/django-react/templates/Makefile.j2` (the `decision` target passes the new arguments), `packs/django-react/templates/tools/verify_steps.toml.j2` (the existing `decisions` step also runs in fast mode when `docs/decisions/**` changed), `packs/django-react/templates/architecture/layers.toml.j2` (a comment for the optional `[renamed]` table), `core/templates/tools/guard/config.toml.j2` and `core/guard/config.py` (the immutable decisions, below), `core/guard/decisions.py`, `core/guard/ci.py` and `core/guard/wrappers/_common.py` (`require_decision`, which all five wrappers call; the wrappers themselves don't change)
- Test: `tests/core/test_decision.py`, `core/guard/tests/test_wrappers.py`, `core/guard/tests/test_config.py`, `core/guard/tests/test_ci.py`

**Interfaces:**
- The file (section 13 gains the four tag lines):
  ```markdown
  # 0147 · Refund in full when a paid order is cancelled
  - Date: 2027-02-03
  - Modules: orders, payments
  - Features: orders/cancel_order
  - Rules: R-NEVER-7
  - Supersedes: 0098
  - The owner's words: "if they cancel before it ships, give all the money back"
  - What changed: R-NEVER-7 added; docs/spec/orders.md Addition (0147)
  ```
  Required: `Date`, `Modules`, `The owner's words`, `What changed`. Optional: `Features`, `Rules`, `Supersedes` (one or more ids). `Modules` holds names from `architecture/layers.toml`, or the one word `repo` for a setup, process or grant decision. The new lines sit between `Date` and `The owner's words`, so the guard's readers (`OWNER_WORDS`, `what_changed`) and `exceptions.py`'s `- Date:` reader are untouched.
- **What `Supersedes` means** (the README says it in these words): the older decision no longer applies in any part. A decision that only narrows an earlier one doesn't supersede it; both stay current and `make context` prints both. A replaced decision never comes back: to return to it, write a new decision that quotes its words. Ids only point backwards, so a loop can't be written.
- `make decision NAME=refund-on-cancel MODULES=orders,payments [FEATURE=orders/cancel_order] [RULES=R-NEVER-7] [SUPERSEDES=0098] [TITLE=…]`. Without `MODULES` it writes nothing and prints the valid names. A grant (merge, a package, a guarded file) is `MODULES=repo`, so grants never crowd a module view.
- `decision.py`: `read(path) -> Decision(id, title, date, modules, features, rules, supersedes, words, changed)`; `load_all(root) -> list[Decision]`; `status(decisions) -> dict[str, str]` (`"current"`, or `"replaced by 0147"`, or `"replaced by 0147, 0160"` when two newer decisions name it); `problems(root, *, fast: bool) -> list[Problem]`.
- `decision.py check` (the existing `decisions` verify step; it keeps its duplicate-id check) fails, in section 05's message shape under R-MAP, when:
  - a required line is missing, or `repo` is mixed with a module name;
  - `Supersedes` names a missing id, itself or a higher id;
  - *(verify level only)* a current decision names a module that doesn't exist and has no `[renamed]` entry in `layers.toml`. A feature folder that doesn't exist yet is not a failure (a multi-PR feature's decision comes before its folder): `make context` prints it with "(no folder yet)". A replaced decision is not checked.
- **Merged decisions never change,** through the guard's existing committed-only path rule, not a second git diff: `config.toml.j2`'s `[immutable]` table gains `decisions = ["docs/decisions/[0-9]*.md"]` (a plain key, not an `[[immutable.never]]` item: those are the owner's nevers, the shape `add-check` relies on), and `config.py` turns it into a `PathRule("R-MAP", …, committed_only=True)` when R-MAP is in force. So the hook blocks the edit at once and `ci.py`'s `check_immutable` fails the PR; `guard/planted.py` plants it with the other immutable rules. Fix line: "restore it (`git checkout origin/main -- <path>`) and write a new decision with `SUPERSEDES=<id>`".
- Guard: `guard.decisions.replaced(root) -> dict[str, str]` reads the `- Supersedes:` lines (stdlib, inside the guard, which imports nothing from `tools/`). `_common.require_decision` and `ci.py`, given a replaced decision as a grant, refuse: "decision 0007 was replaced by 0012. Fix: cite 0012, or ask the owner." Every guard fix line that says `make decision NAME=` now says `make decision NAME=<short-name> MODULES=repo` (`FIX_SPOKEN`, `FIX_GRANT`, `ci.py`'s `FIX_DECISION` and `FIX_DECISION_FOR`, the decisions README).

- [ ] **Step 1: Write the failing tests**

```python
def test_new_decision_writes_the_tag_lines_in_order(tmp_path): ...   # the eight lines above; optional lines absent when not given
def test_new_refuses_without_modules_and_prints_the_valid_names(): ...   # exit 2; stderr lists layers.toml names and `repo`
def test_repo_cannot_be_mixed_with_a_module_name(): ...
def test_status_is_derived_and_the_old_file_is_untouched():
    assert status(load_all(root)) == {"0098": "replaced by 0147", "0147": "current"}
    assert sha(root / "docs/decisions/0098-refund-half.md") == before
def test_a_chain_and_a_double_supersession(): ...                    # 0098 <- 0147 <- 0200: both older ones replaced; 0098 named by 0150 and 0160: "replaced by 0150, 0160"
def test_supersedes_must_name_an_older_existing_decision(): ...      # missing id, itself, a higher id: each fails naming the id (a loop can't be written)
def test_a_merged_decision_cannot_change(git_repo): ...              # core/guard/tests: the hook blocks an Edit; ci.py fails a diff that changes one byte (R-MAP)
def test_an_unmerged_decision_can_still_be_edited(git_repo): ...
def test_unknown_module_fails_only_at_verify_level(): ...            # fast passes; verify fails; a [renamed] entry passes; a missing feature folder never fails
def test_initial_setup_decision_is_tagged_repo(): assert "- Modules: repo" in rendered("docs/decisions/0001-initial-setup.md")
def test_formatters_skip_decision_files(): ...                       # the format hook maps no formatter to .md; `make fix` and pre-commit leave docs/decisions/ alone
def test_replaced_decision_is_not_a_grant(): ...                     # merge.py 12 --decision 0007 -> exit 1, names 0012
def test_guard_fix_lines_name_modules(): ...                         # no guard message says "make decision NAME=" without MODULES=
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/core/test_decision.py core/guard/tests/ -q`
- [ ] **Step 3: Implement.** The existing `test_first_id_is_0001_and_file_matches_section_13` changes its expected lines; say so in the PR.
- [ ] **Step 4: Run, expect PASS.** Also the guard's planted tests that write scratch decisions: add the `Modules` line where they build one.
- [ ] **Step 5: Review, commit.** `git commit -m "Decisions: tags, derived supersession, merged files never change (R041, R042)"`

---

### Task 2: Facts: `docs/facts.md`, owned `CLAUDE.md`, instruction and product templates (R033)

**Build:** Sonnet · **Review:** Opus (flips each answer by hand in a scratch render and diffs the tree)

**Files:**
- Create: `core/templates/docs/facts.md.j2`
- Modify: `core/files.toml`, `packs/django-react/files.toml`, `adapters/claude/files.toml` (`role` on every seeded entry; root `CLAUDE.md` becomes `owned`), `core/rekha/render.py` (`role` is an allowed key), `packs/django-react/templates/CLAUDE.md`, `packs/django-react/templates/AGENTS.md.j2`, and the eleven templates that hold profile-derived lines: `skills/{task,design,report,add-migration,add-module}/SKILL.md.j2`, `agents/{spec,safety,migration,security,design}-reviewer.md.j2`, `agents/_common.j2`
- Test: `tests/core/test_facts.py`, `tests/render/test_instruction_templates.py`, `tests/pack/test_agents_md.py`, `tests/skills/test_task_flow.py`

**Interfaces:**
- `docs/facts.md` (owned, at most 40 lines and 4,000 characters: the nevers are the owner's words, and a line cap alone doesn't bound them). First line: "Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render." Nine headings, in this order, each a stable anchor: `## Product` (the name and a pointer to `docs/product.md`), `## Decides` (C1, D1), `## Merge` (C2, with the exact wrapper command when an agent may), `## Stage` (S1 and what "switched on" means), `## Level` (strictness and the critical modules), `## Ask first`, `## Reviewers` (who runs when, at this level), `## Limits` (question budget, CI rounds, PR size, screenshot widths and order), `## Never` (the first five rules with ids, and a pointer to `docs/rules.md`).
- Root `CLAUDE.md` (owned): exactly `@AGENTS.md` and `@docs/facts.md`. AGENTS.md keeps one plain line for other agents: "Who decides, who merges, ask-first and the never list: `docs/facts.md`. Read it first."
- Every seeded entry in a `files.toml` carries `role = "instruction"` or `role = "product"`.
  - **Instruction** (AGENTS.md files, skills, review agents, the issue and PR templates, doc headers): may read only `flags`, `product_name`, `created`, `answers.A1`, `modules.layers`, `modules.first`, `modules.first_feature`, and `role_tools` (the review agents' `tools:` line, through `_common.j2`; the reviewer is always Read, Grep and Glob). Anything else fails the template lint. `role` goes on seeded `[[tree]]` entries too (`TREE_KEYS` as well as `FILE_KEYS` in `render.py`).
  - The review agents' `description:` lines lose "Run it when: {{ derived.reviewer_runs[…] }}" and say "Run it when `docs/facts.md` › Reviewers says"; the facts file is always loaded, so the main agent still knows when to call each one. `safety-reviewer` and `security-reviewer` lose their `strictness` and `modules.critical` branches the same way.
  - **Product** (documents and code seeded from answers: `docs/rules.md`, `docs/product.md`, `docs/design.md`, `0001-initial-setup.md`, the roles and screens code): may read the profile, and each has a consistency test instead: `rules.md` ids and texts equal `tools/checks/rules.json`; `product.md` holds A1 word for word on a fresh render; `0001` quotes each never.
- Skills and reviewers point: "Step 10: merge as `docs/facts.md` › Merge says." Rules are cited by id.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high", "worst-case"])   # worst-case: five long nevers, eight ask-first items
def test_facts_md_has_the_nine_headings_in_order_and_fits_40_lines_and_4000_characters(profile): ...
def test_root_claude_md_is_owned_and_imports_both():
    assert rendered("CLAUDE.md") == "@AGENTS.md\n@docs/facts.md\n" and manifest["CLAUDE.md"]["kind"] == "owned"
def test_agents_md_points_to_facts_once_and_has_no_decides_or_never_block(): ...
def test_always_loaded_files_fit_140_lines(profile): assert lines("AGENTS.md") < 100 and lines("AGENTS.md") + lines("docs/facts.md") <= 140   # doc-fresh fails AGENTS.md at 100
def test_every_seeded_entry_declares_its_role(): ...
def test_instruction_templates_read_only_the_allowed_names(): ...   # Jinja AST; the failure names the template, the line and the name
@pytest.mark.parametrize("qid", NON_CAPABILITY_ANSWERS)             # every asked answer except A0, A1 and those that set `flags` or `modules`
def test_flipping_an_answer_changes_no_instruction_file(qid): ...
def test_flipping_c2_changes_facts_and_owned_files_only(): ...      # AGENTS.md and the task skill are byte-identical
def test_product_documents_agree_with_the_profile_on_a_fresh_render(): ...
def test_task_skill_points_to_facts_for_merge_budget_rounds_and_reviewers(): ...   # replaces test_task_skill_reviewer_table_matches_the_level
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Three citations need new words: `R-APPEND` in `add-migration` and `migration-reviewer` (absent without B5) becomes "the append-only rule in `docs/rules.md`, if this repo has one".
- [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Facts: one owned file for setup facts; instruction templates hold none (R033)"`

---

### Task 3: Freshness: render-fresh, references, registry additions (R033 checks 2–4)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Modify: `core/rekha/manifest.py`, `core/rekha/render.py`, `packs/django-react/templates/tools/checks/{doc_fresh.py,registry.py}`, `packs/django-react/checks/doc_fresh.toml.j2`, `packs/django-react/templates/backend/tests/rules/test_registry.py`, `core/rules.toml` (R-MAP's text)
- Test: `tests/core/test_manifest.py`, `tests/checks/test_backend_rules.py`

**Interfaces:**
- `.rekha/manifest.json` gains a top-level `"profile_sha256"`: the SHA-256 of the profile as canonical JSON (sorted keys, no spaces, UTF-8) **without `nevers`** (the registry test covers those). `identities` stay in the hash (CODEOWNERS renders them), so init's step 10 re-renders after it writes them; a test pins that a fresh init passes `render-fresh`.
- `doc_fresh.toml`'s `[[instance]]` gains a `kind` key: `agents` (today's checks, the default, so existing files keep working), `render-fresh` and `references`. `validate()` asks for `max_lines` and `days` only on `agents`; `planted()` builds one example per kind. All three stay under R-MAP.
  - `render-fresh`: fails when `.rekha/profile.json` no longer matches the manifest's hash. Fix: `rekha render --profile .rekha/profile.json`.
  - `references`: in tracked Markdown that the manifest doesn't mark vendored, outside fenced code, and outside history and research (`docs/decisions/`, `docs/plans/done/`, `docs/handoffs/`, `docs/research/`):
    - every `R-…` id (`\bR-[A-Z][A-Z0-9]*(?:-\d+)?\b`; the family names `R-NEVER` and `R-NEVER-n` are allowed) is in `tools/checks/rules.json`;
    - every decision id has its file. An id is read only from `decision NNNN`, `decisions NNNN, NNNN`, `Addition (NNNN)`, `Addition (<date>, NNNN)`, a `docs/decisions/NNNN-` path, and the `Supersedes:` lines;
    - every `docs/facts.md#anchor` exists, and AGENTS.md names `docs/facts.md`.
  - History is left out because it can't be fixed: a merged decision that cites a rule a later decision removed is immutable (T1). `make context` lists a current decision's dangling rule under "Unresolved" instead.
- Decision and plan shapes are not doc-fresh kinds: the existing `decisions` verify step (T1) and T10's `plans` step run `decision.py check` and `plan.py check`, each printing section 05's message under R-MAP, and Rekha's own tests plant their violations. One runner per file kind, no cross-import of `tools/decision.py` into `tools/checks/`.
- R-MAP's text becomes: "AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists."
- Registry test additions: the `## Never` block of `docs/facts.md` equals the first five rules of `rules.json`; an entry's text in `docs/rules.md` equals `rules.json`.

- [ ] **Step 1: Write the failing tests**

```python
def test_manifest_records_the_profile_hash_without_nevers(): ...
def test_profile_edit_without_a_rerender_fails_render_fresh(): ...       # flip C2 by hand -> "R-MAP broken in .rekha/profile.json: the profile changed and the owned files weren't re-rendered."
def test_adding_a_never_does_not_trip_render_fresh(): ...
def test_dangling_rule_id_fails_naming_file_and_line(): ...              # drop R-NEVER-2 from rules.json; a spec page still cites it
def test_dangling_decision_id_fails(): ...
def test_years_code_fences_and_vendored_files_are_not_references(): ...  # "in 2026", a fenced `R-NEVER-5`, a vendored skill
def test_history_files_are_not_checked_for_references(): ...             # a merged decision, a done plan, a handoff citing a removed rule: no failure
def test_family_names_are_allowed(): ...                                 # "R-NEVER-<n>", "each R-NEVER rule"
def test_missing_facts_anchor_fails(): ...
def test_never_block_must_match_the_first_five_rules(): ...
def test_rules_md_text_must_match_rules_json(): ...
def test_existing_doc_fresh_files_without_kind_still_work(): ...
def test_fresh_init_passes_render_fresh_after_identities_are_written(): ...
@pytest.mark.sample
@pytest.mark.parametrize("kind", ["agents", "render-fresh", "references"])
def test_planted_doc_fresh_kinds_are_caught(kind): ...
def test_fresh_renders_cite_only_rules_they_have(profile): ...           # min-low and full-high: no instruction file cites an absent rule
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS** (static and `-m sample`).
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: render-fresh, references exist, facts and registry agree (R033)"`

---

### Task 4: `make context`: module and feature views, three tiers, the cap (R049)

**Build:** Opus · **Review:** Fable (reads ten real outputs; marks every line that isn't worth its tokens)

**Files:**
- Create: `core/templates/tools/context.py`, `packs/django-react/templates/tools/context_stack.py`, `tests/fixtures/context/{small,grown,huge}/`, golden outputs `tests/fixtures/context/*.txt`
- Modify: `core/files.toml`, `packs/django-react/files.toml`, `packs/django-react/pack.toml` (`[commands] context`), `packs/django-react/templates/Makefile.j2`
- Test: `tests/core/test_context.py`, `tests/pack/test_context_stack.py`

**Interfaces:**
- Calls, each narrower than the last:

  | Call | Prints |
  |---|---|
  | `make context` | Usage, and one line per module: layer, critical or not, counts of rules, current decisions and active plans |
  | `make context MODULE=orders` | The module view |
  | `make context MODULE=orders FEATURE=cancel_order` | The same, with that feature's decisions in full and first, and its own contracts |
  | `make context CHANGED=1` | The impact report (T5) |
  | `… ALL=1` | No cap; replaced decisions in full |

  No `JSON=1` in v0: nothing reads it (the proof's graders read transcripts). Add it when a tool needs it.

- Three tiers, always in this order. Each line is a path or an id plus one line of summary.

  | Tier | Holds | Source, read at call time |
  |---|---|---|
  | **Must read** (never cut) | Rules whose parameters name the module or a path in it, word for word from the registry, with `table` and `wired` yes or no, and at High the module's endpoints and jobs that the rule's `Entry points` line doesn't name ("not in Entry points (?)": a hint, never a failure); exceptions whose `target` path is in the module or whose decision is tagged with it, with expired ones marked "EXPIRED: the check is red again" (other exceptions show only in the no-argument overview); **Unresolved**: a current decision citing a rule the registry lacks, and any `docs/parked.md` line naming one of this module's decisions; current decisions (the feature's in full, module-wide ones as one line each; a feature with no folder yet says so); contracts: `api.py` signatures, and with `FEATURE` its `schemas.py` | `docs/rules.md` through the pack's registry parser and `.rekha/exceptions.toml` through the pack's `exceptions.load`, both reached via `context_stack` (core's `context.py` imports nothing from `tools/checks/`); `tools/checks/rules.json`; `docs/decisions/` (T1's `status()`); `docs/parked.md`; parsed `api.py` |
  | **Likely affected** | Callers of each public function; endpoints (the prefix from `config/api.py`'s `add_router` line, the route from the feature's `endpoint.py`); jobs and later actions; flows; events sent and heard; tests; active plans with their next step; modules it may call and is called by; a pointer to `make screens NAME=…` when the module has screens | `context_stack.module_facts()`, `architecture/layers.toml`, `docs/plans/active/` |
  | **Further reading** | The spec page with its count of additions; the module's `AGENTS.md`; replaced decisions by id only; counts for other features; finished plans | paths and counts only |

- The last block always starts `Left out:` and names what was cut with the command that shows it, or says `Left out: nothing.`
- Cap: 120 lines and 8,000 characters. Tiers two and three are cut first, longest list first. Must read is never cut; if it alone passes the cap, the first line says "Must read is N lines: over the budget of 120."
- The owner's words and a rule's text are never shortened. Other summaries end at 160 characters.
- `repo` decisions (setup, process, grants) never appear in a module view: one pointer line says "Setup facts: `docs/facts.md` (already loaded)".
- `context_stack.module_facts(root, module) -> dict` with `api` (name, signature, line, callers as `{path, line, sure}`), `endpoints`, `jobs`, `flows`, `events`, `tests`, `has_screens`; and `context_stack.rules(root)`, `context_stack.exceptions(root, today)`. A link from a parsed import or decorator has `sure: true`; one from a name in a string has `sure: false` and prints with `(?)`. Screens are not inferred here: `make screens NAME=` already answers that, from the screen map.
- It writes nothing (no log: the proof reads the transcripts). Only `CHANGED=1` leaves a file, for the reviewers (T5).
- Same input, same output, in a fixed order. `TODAY=` sets the date for expiry in tests.

  ```
  $ make context MODULE=orders FEATURE=cancel_order

  orders · layer 2 of 5 · critical · may call: payments, stock, notifications, accounts, core · called by: reports
  Setup facts: docs/facts.md (already loaded)

  MUST READ
  Rules (2 for this module; 24 repo-wide: docs/rules.md)
    R-NEVER-2  Never cancel an order that has shipped        table yes · wired yes
    R-NEVER-7  Never refund more than was paid               table yes · wired NO
               not in Entry points (?): job orders.expire_unpaid
  Exceptions (1)
    R-CVE  pillow 11.0.0  "resize path is never called"  EXPIRED 2027-03-01: the check is red again  decision 0139
  Unresolved (1): ask the owner, don't pick
    0151 cites R-NEVER-4, which docs/rules.md doesn't have
  Decisions for orders/cancel_order (2 current)
    0151  2027-02-05  A shipped order can't be cancelled, only returned
          The owner's words: "once it's on the van, cancel is off"
          What changed: R-NEVER-2 added; docs/spec/orders.md Addition (0151)
    0147  2027-02-03  Refund in full when a paid order is cancelled   (replaces 0098)
          The owner's words: "if they cancel before it ships, give all the money back"
          What changed: R-NEVER-7 added; docs/spec/orders.md Addition (0147)
  Decisions for all of orders (2 current)
    0040  2027-01-09  Staff can edit an order until it is packed
    0012  2026-12-22  Order numbers are per shop and never reused
  Contracts
    backend/modules/orders/api.py                    cancel(order_id, by) -> None · get_order(order_id) -> Order
    backend/modules/orders/cancel_order/schemas.py   request and response shapes: change them, then make api

  LIKELY AFFECTED
    callers    get_order: backend/modules/reports/daily/service.py:18, :44
    endpoint   POST /api/orders/{id}/cancel          backend/modules/orders/cancel_order/endpoint.py:14
    flow       orders.cancel_order (external)        backend/modules/orders/cancel_order/workflow.py
    job        orders.expire_unpaid                  backend/modules/orders/tasks.py:9
    event      hears payment.failed                  sent by payments
    screens    make screens NAME=<screen> lists a screen's links
    tests      backend/modules/orders/cancel_order/tests/ (4 files)
    plan       docs/plans/active/cancel-order.md     next: "PR 2: the interruption test for the refund"

  FURTHER READING
    docs/spec/orders.md (9 additions) · backend/modules/orders/AGENTS.md (traps)
    replaced decisions: 0098, 0031, 0007

  Left out: 23 decisions of 6 other features; the text of 3 replaced decisions. All of it: make context MODULE=orders ALL=1
  ```

- [ ] **Step 1: Write the failing tests**

```python
def test_module_view_matches_the_golden_file(grown): ...                  # byte for byte, twice in a row
def test_three_tiers_in_order_with_paths_and_one_line_summaries(): ...
def test_replaced_decisions_are_named_by_id_only_and_counted(): ...       # text hidden (R041); ALL=1 prints it
def test_feature_view_prints_its_decisions_in_full_and_first(): ...
def test_repo_decisions_never_appear_in_a_module_view(): ...
def test_rules_come_word_for_word_from_the_registry(): ...
def test_expired_exception_is_in_must_read_and_marked_expired(): ...      # TODAY=2027-03-02
def test_registry_mismatch_and_parked_question_are_unresolved(): ...      # the block says "ask the owner, don't pick"
def test_default_output_is_at_most_120_lines_and_8000_characters(huge): ...   # 200 decisions, 30 callers
def test_must_read_is_never_cut_and_says_when_over_budget(huge): ...
def test_every_cut_is_disclosed_with_the_command_that_shows_it(): ...     # "Left out: nothing." when whole
def test_owner_words_and_rule_text_are_never_shortened(): ...
def test_nothing_is_written(git_repo): ...                                 # git status and .rekha/ are unchanged after a module view
def test_unknown_module_fails_with_the_valid_names(): ...
def test_runs_under_5_seconds_on_600_python_files(): ...                  # the samples (T13) hold it to 2 seconds
def test_works_without_git_exceptions_plans_or_a_frontend(): ...
def test_uncertain_links_carry_a_question_mark(): ...
def test_exceptions_show_by_target_path_or_decision_tag_only(): ...
def test_endpoint_paths_join_the_router_prefix_and_the_route(): ...       # config/api.py add_router + endpoint.py decorator
def test_core_context_imports_nothing_from_tools_checks(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** No cache: a cache is a second truth. Record the real line counts of the `small` and `grown` views in the PR; if `grown` is under 70 lines, lower the cap to 100.
- [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "make context: what applies to a module, in three tiers, capped (R049)"`

---

### Task 5: `make context CHANGED=1`: the impact report (R049)

**Build:** Opus, in T4's lane, right after it · **Review:** with T4 (Fable), one pass over both

**Files:**
- Modify: `core/templates/tools/context.py`, `packs/django-react/templates/tools/context_stack.py`
- Test: `tests/core/test_context_changed.py`, `tests/pack/test_context_stack.py`

**Interfaces:**
- The change is: files that differ from `git merge-base origin/main HEAD`, plus staged, unstaged and untracked files. Without `origin/main`: the working tree against `HEAD`. The first line names the base it used (`against origin/main at 3f2a9c1`), so a stale fetch shows.
- The first line is also the PR's summary: `Context: orders (3 rules, 6 decisions), payments (1, 2) · verify`. No `SUMMARY=` switch: the agent copies that line.
- Blocks, in order: **Changed files** (by module, with counts; generated files, by R-GEN's globs, are counted, never listed, so `make api` can't fill the budget); **Must read** (rules, unresolved items, expired exceptions and one-line current decisions for the touched modules and features); **Direct callers** (who imports each changed public function or changed file); **Potentially affected** (endpoints, jobs and later actions, flows, events; "run `make api`" when a `schemas.py` changed; a pointer to `make screens NAME=…` when a changed module has screens); **Relevant tests** (test folders of changed modules, tests that import a changed file, the rule tests of the rules above); **Verify with** (the level and why).
- `context_stack.impact(root, files) -> dict` builds it from parsed imports, Python references, `schemas.py`, job and later-action registrations, and test locations. Every link says `sure` or not.
- Verify level, in section 08's own words and nothing more: `verify` when shared code (`core/`, any `api.py`, `architecture/`, `tools/`), a migration or a critical module changed; otherwise `verify-fast`; and "consider `verify-full`: a big change" when more than 400 lines changed, generated files left out. The task skill's step 7 points here (T12), so the ladder has one home. The block always ends: "CI runs `make verify` and `make e2e` in full, whatever this says."
- It writes the same text to `.rekha/logs/context-<branch>.txt` (git-ignored; `/` in the branch name becomes `-`), headed `Snapshot of <HEAD sha>`, for the read-only reviewers, and prints that path last. The agent never redirects it there itself: the guard blocks agent writes to `.rekha/logs/` and asks for a click on `.rekha/**`.
- Cap: 150 lines; the same `Left out:` rule.

- [ ] **Step 1: Write the failing tests**

```python
def test_changed_lists_files_by_module_from_merge_base_and_working_tree(git_repo): ...
def test_generated_files_are_counted_not_listed(git_repo): ...
def test_caller_in_another_module_of_a_changed_api_function_is_sure(): ...
def test_string_named_links_are_marked_uncertain(): ...        # a router named in config/api.py, an event name, a job name
def test_schema_change_says_run_make_api(): ...
def test_relevant_tests_cover_changed_modules_callers_and_rule_tests(): ...
@pytest.mark.parametrize("files,level", LADDER_CASES)
def test_verification_level_follows_the_ladder(files, level): ...
def test_it_never_selects_tests_for_ci(): ...                  # the last line of "Verify with" is the full-CI sentence
def test_first_line_is_the_summary_and_names_the_base(): ...
def test_snapshot_for_reviewers_is_written_and_stamped_with_head(git_repo): ...
def test_clean_branch_says_nothing_changed(): ...
def test_cap_is_150_lines_and_cuts_are_disclosed(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (with T4), commit.** `git commit -m "make context CHANGED=1: the impact of the current change (R049)"`

---

### Task 6: The reminder (R046): cut as a hook; it is the module `AGENTS.md` line (T12)

**Why cut:** Claude Code loads a module's `CLAUDE.md` (which imports its `AGENTS.md`) "once Claude reads, writes, or edits another file in that subdirectory" ([memory docs](https://code.claude.com/docs/en/memory.md)). T12 already writes "Before changing `orders`: `make context MODULE=orders`" into every module's `AGENTS.md`, so the warning R046 asks for arrives at the first touch, before the first edit, with no hook, no state file and no per-session memory. A `PostToolUse` hook (which can add context through `hookSpecificOutput.additionalContext`, [hooks docs](https://code.claude.com/docs/en/hooks)) would fire only after the first edit, which is later. Other agents get the root `AGENTS.md` line. The proof (T15) counts how often `make context` ran before the first edit; if agents skip it, the hook (about 1.5 hours) comes back in v0.1 with that evidence.

- [ ] **Step 1 (in T12):** `test_module_agents_md_carries_its_own_context_line` and `test_new_module_scaffold_writes_the_context_line`.

---

### Task 7: Flows: the later-action record, recovery, stalled-job retry (R044)

**Build:** Opus · **Review:** Fable (kills the worker at every line of the handler path, on paper and in a test)

**Files:**
- Create: `packs/django-react/templates/backend/modules/core/{later.py,models.py,tasks.py,migrations/__init__.py,migrations/0001_initial.py,management/__init__.py,management/commands/__init__.py,management/commands/later_actions.py,tests/test_later.py}` (all `when = "flags.has_jobs"`), and `…/core/apps.py` (always: it loads the subscribers, below)
- Modify: `…/core/jobs.py`, `…/core/api.py.j2`, `…/core/AGENTS.md` (becomes `.j2`), `…/core/events.py` (docstring: subscribers live in `<module>/handlers.py`), `packs/django-react/files.toml`, `packs/django-react/templates/Makefile.j2` (`make later [RETRY=<id>]`), `packs/django-react/templates/docs/deploy.md.j2` (one recovery paragraph)
- Test: `tests/pack/test_backend_base.py`, the rendered `core/tests/test_later.py`, `test_jobs.py` and `test_events.py`

**Interfaces:**
- The three kinds (spec 04 gains this table):

  | Kind | When | Shape |
  |---|---|---|
  | **1. One transaction** | Every step is a local write in a lower module | One `service.py` function in the owning module, in one `transaction.atomic()`, calling each lower module's `api.py`. Nothing new in `core` |
  | **2. A change plus a later action** | Something must happen after the commit, reliably, and it is local (a slow step; a lower module telling a higher one) | `action.record(...)` inside the same transaction |
  | **3. An outside operation** | A step calls an outside service | The same record; the handler passes its `key` to the adapter as the idempotency key |

- The helper (about 120 lines; no step runner, no compensation language):

  ```python
  from modules.core.api import Permanent, later

  @later("orders.cancel_order.refund", tries=5)      # in backend/modules/orders/cancel_order/workflow.py
  def refund(*, key: str, order_id: int) -> None:
      payments.refund(order_id, idempotency_key=key)

  refund.record(key=f"order:{order.id}", order_id=order.id)      # inside transaction.atomic()
  ```

- **The name is the address.** A later action's name is `<module>.<feature>.<handler>`, and `@later` refuses a name that doesn't match the file it is declared in. Procrastinate's worker imports each app's `tasks.py` and nothing else ([Django how-to](https://procrastinate.readthedocs.io/en/stable/howto/django/basic_usage.html)), so the one runner job, `core.tasks.run_later_action(action_id)`, imports `modules.<module>.<feature>.workflow` from the name before it looks the handler up. A handler that still can't be found is `failed` at once with that reason, never silently skipped.
- **Events stay as they are,** synchronous and in memory, for what must happen now; no `notify_later`. A subscriber runs inside the caller's transaction, so one that needs a reliable after-commit step records its own later action there (it may import its own module's `workflow.py`). Subscribers live in `<module>/handlers.py`, and `core/apps.py`'s `ready()` calls `django.utils.module_loading.autodiscover_modules("handlers")`, so every process, the worker included, has them. Today nothing says where subscribers live, so a `notify` from a job could find none.
- Table `core_later_action`: `name`, `key` (unique together), `payload` (ids, numbers, booleans and short codes, `[A-Za-z0-9_.:-]{1,64}`; anything else is refused at `record()`), `status`, `tries`, `next_try_at`, `last_error` (the exception's class name, and for `Permanent` its short code; never message text, which can hold personal data), `created_at`, `updated_at`, `done_at`.
- What it guarantees:

  | Concern | How |
  |---|---|
  | Recorded with the change | `record()` is sync and raises `OutsideTransaction` unless `connection.in_atomic_block`. The row and its job are written in the caller's transaction: Procrastinate's Django connector "doesn't use a pool, but instead uses the Django connection", so a sync `defer()` commits or rolls back with the business write ([connector source](https://github.com/procrastinate-org/procrastinate/blob/main/procrastinate/contrib/django/django_connector.py)). A test pins it |
  | Recorded twice | The same `(name, key)` returns the first row |
  | One job per action | Every defer for an action uses `queueing_lock=f"later:{id}"`, so a second `todo` job raises `AlreadyEnqueued`, which the sweep ignores ([queueing locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/queueing_locks.html)) |
  | Two workers | The runner takes the row with `select_for_update()` and returns at once unless it is `waiting`, so a second run (a stalled job retried while the first still runs, a sweep's extra job) waits for the first to commit and then does nothing. The row lock, not a Procrastinate lock, is the guarantee: retrying a stalled job moves it back to `todo`, which frees a Procrastinate lock |
  | A local handler | Its write and the `done` mark commit together: exactly once. (The worker finishes jobs on its own connection, so the job's own status can't give this) |
  | An outside handler | It may run again after a crash, so it passes `key` to the adapter; the adapter's fake counts calls per key |
  | Status that persists | `waiting`, `done`, `failed`, `needs_person` |
  | Recovery, stated | The row is the only retry counter: Procrastinate's own retry is not used for these jobs, so job and row can't disagree. **Retryable** (any exception but `Permanent`): the handler's transaction rolls back; a new one writes `tries + 1`, `last_error` and `next_try_at` (waits of 1, 5 and 25 minutes) and defers the next try with `schedule_at`, up to `tries`. **Permanent** (`raise Permanent("code")`): `failed` at once, never retried. **Needs a person:** after the last try; `make later` lists it, `make later RETRY=<id>` puts it back to `waiting` |
  | A killed worker | Two periodic tasks in `core/tasks.py`, every 10 minutes. (1) Procrastinate's own recipe, as written: `@app.periodic(cron="*/10 * * * *")`, `@app.task(queueing_lock="retry_stalled_jobs", pass_context=True)`, `get_stalled_jobs()` with its default heartbeat window, then `retry_job` each ([retry stalled jobs](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html)); never the deprecated `nb_seconds`. (2) The sweep: every `waiting` action not touched for 10 minutes is deferred again at `max(now, next_try_at)`, ignoring `AlreadyEnqueued`. So the row is the truth and the job is only the nudge |

- Before writing the periodic tasks, read the pinned Procrastinate version's "retry stalled jobs" page and use its argument names; record the version in the task's docstring.

- [ ] **Step 1: Write the failing tests**

```python
def test_record_outside_a_transaction_raises(): ...                     # django_db(transaction=True)
def test_rollback_leaves_no_action_and_no_job(): ...
def test_commit_leaves_one_waiting_action_and_one_job(): ...
def test_same_name_and_key_twice_is_one_action(): ...
def test_local_handler_and_done_mark_commit_together(): ...             # handler raises after its write -> write rolled back, waiting, tries 1
def test_running_the_job_twice_runs_the_handler_once(): ...
def test_two_workers_at_once_run_the_handler_once(): ...                # transaction=True, two threads, a barrier: the row lock holds
def test_outside_handler_rerun_after_a_crash_passes_the_same_key(): ... # crash after the adapter call, before done: the fake applies the key once
def test_each_defer_carries_the_action_queueing_lock(): ...
def test_sweep_does_not_queue_a_second_job(): ...                       # AlreadyEnqueued is ignored; a scheduled retry isn't pulled forward
def test_retryable_failure_waits_then_needs_person_after_the_last_try(): ...
def test_permanent_failure_is_failed_at_once_and_never_retried(): ...
def test_retry_command_puts_a_needs_person_action_back_to_waiting(): ...
def test_payload_and_last_error_hold_no_personal_data(): ...            # a string that isn't a short code is refused at record(); last_error has no message text
def test_the_worker_finds_a_handler_by_its_name(): ...                  # only tasks.py imported; the runner imports the feature's workflow.py
def test_a_name_that_does_not_match_its_file_is_refused(): ...
def test_subscribers_are_loaded_in_every_process(): ...                 # handlers.py found through core's ready(), with no endpoint imported
def test_stalled_job_is_retried_by_the_periodic_task(): ...             # a job in `doing` owned by a worker row whose heartbeat is old; call the task's function
def test_waiting_action_without_a_job_is_picked_up_by_the_sweep(): ...
def test_later_is_absent_when_jobs_are_off(): ...                       # min-low: no later.py, models.py or tasks.py; core.api has no `later`; apps.py is there
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Run the `migration-reviewer` shape by hand: a new table only.
- [ ] **Step 4: Run, expect PASS** (`-m sample`, `full-high` and `min-low`).
- [ ] **Step 5: Review, commit.** `git commit -m "Core: a later action recorded with the change, with stated recovery; stalled jobs are retried (R044)"`

---

### Task 8: Flows: `make new-workflow`, three kinds, generated tests (R043, R044)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `packs/django-react/templates/tools/scaffold/new_workflow.py`, `…/scaffold/shapes/workflow/{transaction,later,external}.py.tmpl`, `…/shapes/workflow/test_{transaction,later,external}.py.tmpl`
- Modify: `…/scaffold/scaffold_common.py` (`layer_of`, `is_below`), `…/shapes/adapter/{adapter.py.tmpl,test_adapter.py.tmpl}`, `packs/django-react/templates/Makefile.j2`, `packs/django-react/files.toml`
- Test: `tests/pack/test_scaffolds.py`, `tests/samples/fixtures/flows/` (the filled tests per kind, made here; T13's sample run reuses them)

**Interfaces:**
- `make new-workflow MODULE=orders NAME=cancel_order KIND=transaction|later|external STEPS=payments.refund,stock.put_back`
- It writes `backend/modules/orders/cancel_order/workflow.py` (the whole flow, top to bottom, in one file), `tests/test_workflow.py`, and a stub line on `docs/spec/orders.md`.
- Generated tests:
  - `transaction`: the whole flow through the real endpoint; then one case per step where that step raises and nothing is saved.
  - `later`: a rollback leaves no action; the job run twice does the work once; the same key twice is one action; the handler interrupted, then run again, ends `done` with the effect once.
  - `external`: the same, and: the fake saw the same key twice and applied it once; `Permanent` ends `failed`; the last try ends `needs_person`.
  - The scaffold can't know the endpoint or the data a flow needs, so each generated test starts red: its body first builds what it can (the steps, the fakes, `run_job`), then `pytest.fail("Fill in: <what>")` names the missing part (the endpoint and its payload, the rows to create). That is the `tdd` red step; `make verify` stays red until they are filled, and a skip is refused as today.
- It refuses, with the fix:
  - a step whose module is a peer of `MODULE` or above it (R043): "Fix: name a module above both (`make new-module NAME=order_flows ABOVE=orders`), or move one module up in `architecture/layers.toml` with a decision.";
  - `KIND=later` or `external` when jobs are off (R044): "This flow needs background jobs. Ask the owner.";
  - a step that isn't a function in that module's `api.py`.
- The adapter scaffold: every method that changes something outside takes `idempotency_key: str`; the fake keeps `calls_by_key`.

- [ ] **Step 1: Write the failing tests**

```python
def test_transaction_kind_writes_one_atomic_function_calling_each_api_in_order(): ...
def test_generated_transaction_tests_fail_each_step_and_expect_nothing_saved(): ...
def test_later_kind_writes_the_record_calls_and_four_tests(): ...
def test_external_kind_passes_the_key_and_adds_the_recovery_tests(): ...
def test_refuses_a_step_in_a_peer_or_higher_module_with_both_fixes(): ...
def test_refuses_later_and_external_when_jobs_are_off(): ...
def test_refuses_a_step_that_is_not_a_public_function(): ...
def test_adapter_write_methods_take_a_key_and_the_fake_counts_by_key(): ...
def test_generated_tests_start_red_and_name_what_to_fill_in(): ...
def test_later_and_external_names_follow_module_feature_handler(): ...
@pytest.mark.sample
@pytest.mark.parametrize("kind", ["transaction", "later", "external"])
def test_generated_flow_fails_then_passes_make_verify_once_filled(kind): ...   # the filled tests come from tests/samples/fixtures/flows/
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Scaffold: make new-workflow in three kinds, with interruption and duplicate-run tests (R043)"`

---

### Task 9: Rule tests at High: entry points, cases, the single caller (R046, R050)

**Build:** Opus · **Review:** Fable (writes three wiring tests that pass the check and prove nothing; each must be refused or accepted on purpose)

**Files:**
- Modify: `packs/django-react/templates/tools/checks/{rule_test.py,registry.py}`, `packs/django-react/checks/rule_test.toml.j2` (`level`), `packs/django-react/templates/backend/tests/rules/harness.py` (`wired`), `packs/django-react/templates/backend/conftest.py` (`run_job`, beside `client_as`: a fixture in `backend/tests/rules/conftest.py` would reach only the tests in that folder, and wiring tests live in their module), `core/rules.toml` (R-RULES's text). The `add-check` text is T12's.
- Test: `tests/checks/test_backend_rules.py`, `tests/checks/test_registry_parse.py`

**Interfaces:**
- A behaviour rule's entry in `docs/rules.md` gains two optional lines, written by `add-check`, **after** `Why`. The registry parser today reads exactly four bullets in a fixed order (`Capability`, `Check`, `Planted violation`, `Why`), and `make health` imports it; trailing optional bullets keep every existing entry and `add-check`'s four-bullet instruction valid:
  ```markdown
  ### R-NEVER-9: Never send a reminder after 9 pm
  - Capability: rule-test (module `reminders`)
  - Check: table test `test_r_never_9_table`; wiring tests `test_r_never_9_wired_*`
  - Planted violation: backend/tests/rules/planted/r_never_9.py
  - Why: the owner, decision 0163
  - Entry points: job `reminders.send_due`; endpoint `POST /api/reminders/{id}/send`
  - Boundary: 21:00 exactly
  ```
  `- Entry points: none yet` is accepted while no way in is built (a fresh render at High has none): the rule shows as pending in `health`, and `make context` prints the module's endpoints and jobs beside it as a hint.
- A wiring test goes through the real entry point, one case per function:
  ```python
  @harness.wired("R-NEVER-9", entry="job:reminders.send_due", case="blocked")
  def test_r_never_9_wired_job_blocked(run_job, fake_sms, clock):
      clock.move_to("2027-03-01 21:05")
      run_job("reminders.send_due")
      assert fake_sms.sent == []
  ```
  Cases: `blocked`, `allowed`, `boundary` for every entry point (R050's three). A `retried` case is not required; `add-check` suggests one for a job that keeps state between tries. `run_job` runs the real registered job, or a later action through its runner, in the test process. The API is closed by default, so an endpoint's wiring test signs in with `client_as(role)`.
- At High, `rule-test` fails when:
  - an active behaviour rule has no `Entry points` line, or names an endpoint, job or later action that doesn't exist;
  - an entry point lacks one of its cases (`boundary` is lifted by `- Boundary: none (<reason>)`);
  - the table test has no row id starting `blocked`, `allowed` and `boundary`;
  - a wiring test imports the module's `logic`, uses none of `client`, `client_as` and `run_job`, asserts nothing, or is skipped. Importing `adapters` is allowed: a test needs the fakes;
  - a `wired` test names a rule or an entry the registry doesn't have.
- Low and Medium: unchanged. A rule with no tests stays "pending" (SQ7).
- **The single caller** (no new check code): for a rule that guards an outside effect, `add-check` adds a second never with the existing `banned-api` capability: "Never call the SMS adapter outside `backend/modules/reminders/send_reminder/service.py`". Every job or endpoint, now or later, must then go through the one function the wiring tests prove. Nothing links the two nevers in data, so `make context` prints no `gate` column; the safety reviewer checks the pair.
- R-RULES's text becomes: "Every behaviour rule in `docs/rules.md` has its table test; at High, also a test through each real way in, for the blocked case, the allowed case and the boundary."

- [ ] **Step 1: Write the failing tests**

```python
def test_entry_lines_are_optional_and_come_after_why(): ...               # every four-bullet entry still parses; health's import is unchanged
def test_high_needs_entry_points_on_an_active_behaviour_rule(): ...
def test_entry_points_none_yet_is_pending_not_broken(): ...               # the fresh regulated-high render passes
def test_each_entry_point_needs_blocked_allowed_and_boundary(): ...
def test_boundary_none_with_a_reason_lifts_the_boundary_case_only(): ...
def test_table_rows_need_blocked_allowed_and_boundary_ids_at_high(): ...
def test_named_entry_point_must_exist(): ...                              # an endpoint.py route; a @job or @later name
def test_wiring_test_that_imports_logic_or_uses_no_entry_fixture_fails(): ...
def test_wiring_test_may_import_the_adapters_fakes(): ...
def test_skipped_or_assertless_wiring_test_fails(): ...
@pytest.mark.parametrize("profile", ["min-low", "mid-medium"])
def test_lower_levels_need_only_the_table_test(profile): ...
def test_pending_rule_is_still_only_listed(): ...
@pytest.mark.sample
def test_run_job_runs_the_real_job_and_a_later_action(): ...
@pytest.mark.sample
def test_planted_missing_case_is_caught(): ...                            # "R-NEVER-9 broken …: no `boundary` case for job reminders.send_due."
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Rule tests at High: through every way in, blocked, allowed and boundary (R046, R050)"`

---

### Task 10: Feature plans: the file, the shape check, resume (R046, R050)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/templates/tools/plan.py`, `core/templates/docs/plans/README.md.j2`
- Modify: `core/files.toml`, `packs/django-react/templates/Makefile.j2` (`plan`, `plan-resume`, `plan-done`), `packs/django-react/templates/tools/verify_steps.toml.j2` (a `plans` step, fast only when `docs/plans/**` changed)
- Test: `tests/core/test_plan.py`

**Interfaces:**
- `make plan NAME=cancel-order MODULES=orders,payments,stock [FEATURES=orders/cancel_order] [TASK=212]` writes `docs/plans/active/cancel-order.md`:
  ```markdown
  # Plan: cancel an order
  - Task: #212
  - Status: active
  - Modules: orders, payments, stock
  - Features: orders/cancel_order
  - Last verified commit: 3f2a9c1
  - Next step: PR 2: write the interruption test for the refund, then the refund action.

  ## Goal
  A customer or staff member can cancel an order before it ships, and the money goes back.

  ## Acceptance
  | Id | Item | Status | Evidence |
  |---|---|---|---|
  | A1 | A paid order that hasn't shipped can be cancelled by the customer | passing | test: backend/modules/orders/cancel_order/tests/test_endpoint.py::test_customer_cancels_a_paid_order · pr: 231 |
  | A2 | The refund reaches the card once, even when cancel is sent twice | not started | |
  | A3 | A shipped order shows "return" and no "cancel" | not started | |

  ## Slices
  | # | Slice | Covers | Status | PR |
  |---|---|---|---|---|
  | 1 | The cancel endpoint and its rule | A1 | merged | 231 |
  | 2 | The refund | A2 | open | 236 |

  ## Open questions
  ## Notes
  ```
- **No `Decisions:` line.** A decision's own `Features:` tag (T1) is the one home of "this decision is about that feature"; a list in the plan would miss the decision made in slice 3. `make plan-resume` prints the current decisions for the plan's features (one line each, through `decision.py`).
- `plan.py check` (the `plans` verify step: fast when `docs/plans/**` changed) fails when: a header line or section is missing or out of order; under `plans/active/`, `Status` isn't `active` or `paused` (a `done` or `dropped` plan lives in `plans/done/`, so the folder and the line can't disagree); a module doesn't exist, or a feature's module doesn't; an acceptance row lacks an id or uses a status other than `not started`, `failing`, `passing`, `dropped`; a `passing` row has no evidence; a `dropped` row has no decision id; `Next step` is empty; Notes pass 20 lines; the file passes 120 lines. At verify level also: a `test:` evidence names a test that doesn't exist (found by parsing the file, not by collecting); `Last verified commit` is neither `none` nor a commit git knows.
- **The resume routine,** `make plan-resume NAME=cancel-order`:
  1. prints the header, `Next step`, and the current decisions for its features;
  2. prints what changed since `Last verified commit` (`git diff --stat`);
  3. runs every `test:` evidence of the `passing` rows in one run of the repo's own test step (the worktree's database and settings, as `make test` runs it; never a bare `pytest`), and lists `e2e:`, `pr:` and `file:` evidence as "not re-run";
  4. prints "Claimed passing, now failing: A1 (…)" and exits 1 if any failed;
  5. prints "Continue from: A2", the first row that isn't `passing` or `dropped`.

  With `STAMP=1` and every test green it writes the current commit into `Last verified commit`.
- `make plan-done NAME=…` moves the file to `docs/plans/done/` only when every row is `passing` or `dropped`.
- `docs/plans/README.md` holds the one-home table (it goes into spec 08 too):

  | Kind of information | Its one home |
  |---|---|
  | A setup fact | `docs/facts.md` |
  | A rule | `docs/rules.md` and `tools/checks/rules.json` |
  | What the product does | `docs/spec/<module>.md` |
  | Why, and the owner's words | `docs/decisions/` |
  | What applies to a module; the impact of a change | Nowhere: `make context` computes it |
  | A multi-PR feature's acceptance state, slices and next step | `docs/plans/active/<name>.md` |
  | A one-PR task's goal and acceptance | The task |
  | What one session did and learned | `docs/handoffs/` (it points to the plan, never restates it) |
  | A trap | The module's `AGENTS.md` |

- [ ] **Step 1: Write the failing tests**

```python
def test_new_plan_has_the_header_lines_and_sections_in_order(): ...
def test_plan_refuses_without_modules_or_with_an_unknown_module_or_feature_module(): ...
def test_passing_item_without_evidence_fails_the_shape_check(): ...
def test_evidence_naming_a_missing_test_fails_at_verify_level(): ...
def test_empty_next_step_fails(): ...
def test_status_done_or_dropped_under_plans_active_fails(): ...         # the folder is the status
def test_dropped_item_needs_a_decision_id_that_exists(): ...
def test_resume_prints_the_current_decisions_for_the_plans_features(): ...  # a replaced one is not printed
def test_resume_prints_what_changed_since_the_last_verified_commit(git_repo): ...
def test_resume_runs_evidence_through_the_repos_test_step(): ...       # never a bare pytest
@pytest.mark.sample
def test_resume_lists_a_passing_item_whose_test_now_fails_and_exits_1(): ...
def test_resume_names_the_first_unfinished_item(): ...
def test_stamp_writes_the_commit_only_when_every_passing_item_is_green(): ...
def test_done_moves_the_file_only_when_every_item_is_passing_or_dropped(): ...
def test_only_files_under_plans_active_are_checked(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Feature plans: evidence per item, the last verified commit, a resume routine (R046, R050)"`

---

### Task 11: Auto memory off; Postgres by digest (R045, R048)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Modify: `adapters/claude/templates/.claude/settings.json.j2`, `packs/django-react/pack.toml` (`[versions] postgres_image`), `packs/django-react/templates/docker-compose.yml.j2`, `packs/django-react/templates/renovate.json.j2`, `packs/django-react/templates/tools/checks/dep_lock.py`, `core/profile.schema.json`
- Test: `tests/adapter/test_roles_and_settings.py`, `tests/pack/test_dependency_settings.py`, `tests/checks/test_dependency_rules.py`

**Interfaces:**
- `.claude/settings.json` carries `"autoMemoryEnabled": false` at every level.
- `postgres_image = "postgres:17.<minor>@sha256:<digest>"` in `pack.toml`; the builder reads the multi-platform digest with `docker buildx imagetools inspect` and picks a release at least 7 days old, as the other pins are. `docker-compose.yml` uses it whole.
- `renovate.json` gains a rule for the Docker Compose manager with `pinDigests: true`, and a `packageRules` entry that sets `minimumReleaseAge` again for `matchUpdateTypes: ["digest", "pinDigest"]`: Renovate before 44.3.1 did not apply the cooldown to digest updates, and a global setting has been reported not to reach them, so the rule says it outright whatever Renovate version runs. `minimumReleaseAgeBehaviour` stays at its default, `timestamp-required`: a digest without a release timestamp waits rather than slipping through. Known limit, for the record: when an image tag is rebuilt more often than the cooldown, its digest update can wait a long time; the dependency dashboard shows it pending.
- `dep-lock` (R-LOCK) also fails when a Compose `image:` has no `@sha256:` digest.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_auto_memory_is_off_at_every_level(profile): assert settings(profile)["autoMemoryEnabled"] is False
def test_compose_image_is_pinned_by_digest(): assert re.fullmatch(r"postgres:17(\.\d+)?@sha256:[0-9a-f]{64}", image)
def test_renovate_updates_compose_digests_under_the_cooldown(): ...  # the packageRule names digest and pinDigest with minimumReleaseAge
@pytest.mark.sample
def test_dep_lock_fails_on_an_image_without_a_digest(): ...     # "R-LOCK broken in docker-compose.yml:…: the image has no digest."
def test_ci_starts_the_database_through_make(): ...             # verify.yml names no second image
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Settings: auto memory off (R045); Postgres pinned by digest (R048)"`

---

### Task 12: Skills, reviewers, AGENTS.md and templates, in one pass

**Build:** Sonnet · **Review:** Opus (follows the `task` skill by hand on a made-up task in a scratch render)

**Files:**
- Create: `adapters/claude/templates/.claude/skills/add-workflow/SKILL.md.j2`
- Modify: `skills/{task,report,tdd,add-check,add-adapter,add-job,add-module}/SKILL.md.j2`, `agents/{_common.j2,spec-reviewer.md.j2,safety-reviewer.md.j2}`, `adapters/claude/files.toml`, `packs/django-react/templates/AGENTS.md.j2`, `packs/django-react/templates/backend/modules/{core,accounts,ai}/AGENTS.md` (core's is `.j2` after T7), `packs/django-react/templates/backend/modules/_module/AGENTS.md.j2`, `packs/django-react/templates/tools/scaffold/shapes/module/AGENTS.md.tmpl`, `core/templates/.github/pull_request_template.md`, `core/templates/.github/ISSUE_TEMPLATE/task.yml`
- Test: `tests/skills/test_task_flow.py`, `tests/skills/test_pack_skills.py`, `tests/skills/test_review_agents.py`, `tests/pack/test_agents_md.py`

**Interfaces (each edit is a few lines):**
- **`task`**
  - Step 1: "If the task names a plan, or `make context` lists one: `make plan-resume NAME=…` first. Fix or report anything it says now fails, then start from 'Continue from'."
  - Step 2 reads: the task → `make context MODULE=<m> [FEATURE=<f>]` for each module to be touched → the spec page and `AGENTS.md` it names → the code path. "The last ~20 decisions" is removed. "If two current decisions disagree, or 'Unresolved' lists one: ask the owner, with your pick. It counts in the question budget. Add a line to `docs/parked.md` while you wait."
  - The impact list is now `make context CHANGED=1`; the agent adds only what the command can't know.
  - Step 3: when a task must be split, `make plan`, and the owner agrees the slices.
  - Step 4: `make decision NAME=… MODULES=…`, and `SUPERSEDES=` when it changes an earlier decision.
  - Step 6: a feature that spans modules uses `add-workflow`.
  - Step 7: the verify level is the one `make context CHANGED=1` prints under "Verify with"; the skill's own ladder text is replaced by that pointer (one home, T5).
  - Step 8: give reviewers the snapshot path that `make context CHANGED=1` prints last (it writes the file itself; never redirect it there).
  - Step 9: the PR's "What changed" carries the `Context:` line and, with a plan, `Plan: <file>, slice n of m`. The slice's PR also updates the plan's row, evidence and `Next step`.
  - Step 12: the handoff note starts with `Plan: <file>` when there is one and never restates it.
- **`add-workflow`** (new; a numbered recipe): 1 pick the kind from the table; 2 name the owner module (above every module it calls); 3 order the steps, the ones that can't be undone last; 4 ask the owner what "give up" means for this flow, and record it; 5 `make new-workflow …`; 6 fill in the generated tests and see them fail; 7 build; 8 the spec page. The parts about kinds 2 and 3 are rendered only with jobs on.
- **`add-check`:** for a behaviour rule at High, write the `Entry points` and `Boundary` lines after `Why` (`Entry points: none yet` until the first way in exists), one wiring test per way in for `blocked`, `allowed` and `boundary` (a `retried` case for a job is welcome, not required), and the single-caller never where the rule guards an outside effect. When a new never enters the first five, update the `## Never` block of `docs/facts.md` and record it with `accept_edit.py`.
- **`tdd`:** a rule change starts with the failing table test and the failing wiring tests.
- **`add-adapter`, `add-job`:** a method that changes something outside takes an idempotency key; a job is safe to run twice and goes through the rule's one function.
- **`report`:** unchanged but for one line: "Answers about behaviour start from `make context`, then the code."
- **Reviewers:** `_common.j2` says "the builder gives you the path of the context snapshot; if its `Snapshot of` commit isn't the branch head, say so and ask for a fresh one; check the change against the rules and decisions it lists". `spec-reviewer`: flag a change that follows a replaced decision. `safety-reviewer`, for a change to a `workflow.py`: each step calls one lower `api.py` function; outside steps pass the key; the last-try outcome was the owner's choice; and for a rule change: every way in has its cases.
- **AGENTS.md:** Commands gain `make context`, `make plan`, `make new-workflow`; "When you do X, read Y" gains "Before changing a module: `make context MODULE=<name>`". Each module's `AGENTS.md` (the three shipped modules and the `new-module` shape) carries the same line with its name filled in, as its first line under the heading. This is R046's reminder (T6): Claude Code loads it when the agent first reads a file in that module, before the first edit.
- **Templates:** `task.yml` gains "Part of plan"; the PR template gains the two optional lines inside "What changed" (no new required section, so R-PR and Renovate's PR body are untouched).

- [ ] **Step 1: Write the failing tests**

```python
def test_task_step_2_names_make_context_and_not_the_last_20_decisions(): ...
def test_task_says_ask_when_decisions_disagree_and_park_it(): ...
def test_task_step_1_runs_plan_resume_when_a_plan_exists(): ...
def test_handoff_points_to_the_plan_and_never_restates_it(): ...
def test_add_workflow_is_a_numbered_recipe_and_follows_the_jobs_flag(profile): ...
def test_add_check_names_entry_points_wiring_cases_and_the_single_caller(): ...
def test_task_step_7_points_to_changed_for_the_verify_level(): ...      # no second ladder in the skill
def test_task_never_tells_the_agent_to_write_under_rekha(): ...
def test_reviewers_are_given_the_snapshot_and_check_its_commit(agent): ...
def test_agents_md_is_still_under_100_lines_and_names_make_context(profile): ...
def test_module_agents_md_carries_its_own_context_line(): ...           # T6
def test_new_module_scaffold_writes_the_context_line(): ...             # T6
def test_pr_template_has_the_same_six_required_sections(): ...
def test_skills_name_only_things_that_exist(profile): ...               # the existing test, now with the new targets
def test_instruction_templates_read_only_the_allowed_names(): ...       # T2's lint still passes
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Write them.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Skills and templates: context first, flows, wiring tests, plans, in one pass"`

---

### Task 13: Samples, golden files, layer 2

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Modify: `tests/samples/run_sample.py`, `tests/samples/test_samples.py`, `evals/profiles/{regulated-high,prototype-low}/expected/` (regenerated once), `tests/render/test_flip.py` and `tests/render/test_split.py` (plan 07 T3's files: if T3 isn't built yet, the two tests below go into its text instead)
- Create: `tests/samples/fixtures/{rule_wiring,plan}/` (`flows/` comes from T8)

**Interfaces:**
- After render and install, the sample run also:
  1. runs `make new-workflow` once per kind in `regulated-high` (only `transaction` in `prototype-low`, and expects the refusal for the other two), expects the generated tests to fail with "Fill in:", copies the filled tests in from `tests/samples/fixtures/flows/`, and runs `make verify`;
  2. copies in the wiring fixture for the profile's `rule-test` never, expects verify to pass, deletes the `boundary` case, expects `rule-test` to fail by name;
  3. runs `make plan`, breaks the evidence test, expects `make plan-resume` to exit 1 and name the item;
  4. runs `make context` for every module and `make context CHANGED=1`: exit 0, under the cap, under 2 seconds each;
  5. times the verify steps this plan adds (`decisions`, `plans`, the new `doc-fresh` kinds, `rule-test`'s wiring cases), each on its own: at most 10 seconds together. Whole-run seconds are too noisy on shared runners to compare.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
def test_each_flow_kind_scaffolds_and_verifies(profile): ...
@pytest.mark.sample
def test_wiring_fixture_passes_and_a_missing_case_fails_by_name(): ...
@pytest.mark.sample
def test_plan_resume_catches_a_broken_claim(): ...
@pytest.mark.sample
def test_context_runs_for_every_module_under_the_cap_and_2_seconds(profile): ...
@pytest.mark.sample
def test_this_plans_verify_steps_take_at_most_10_seconds_together(): ...
def test_golden_trees_hold_facts_md_and_the_owned_claude_md(profile): ...
def test_split_now_lists_claude_md_as_owned(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement; regenerate the golden trees once.** · [ ] **Step 4: Run, expect PASS** on both profiles.
- [ ] **Step 5: Review, commit.** `git commit -m "Samples: flows, wiring, plans and context proven in the rendered repos"`

---

### Task 14: Spec additions, decision rows, overview

**Build:** Sonnet · **Review:** Fable (reads each addition against the review notes, line by line)

**Files:**
- Modify: `docs/spec/{02,04,05,08,09,10,11,12,13}-*.md`, `docs/decisions.md`, `docs/plans/v0/00-overview.md`, `docs/plans/v0/03-checks.md` (the stale `onlyBuiltDependencies` line)

The additions are listed under "Spec additions" below. Rows to record in `docs/decisions.md`, each with the owner's words from the review notes: R033, R041, R042, R043, R044, R045, R046, R048, R049, R050 (R047 goes with the guard branch). A row for each plan question the owner answers.

- [ ] **Step 1:** Write the additions and rows. · [ ] **Step 2:** `make verify` (links and ids resolve). · [ ] **Step 3:** After T13, re-read every addition against what was built; fix the spec or file a gap. · [ ] **Step 4: Review, commit.** `git commit -m "Spec: additions for facts, context, flows, rule tests and plans (R033, R041–R050)"`

---

### Task 15: The proof: build, run, record, keep or cut

**Build:** Opus · **Review:** Fable (reads every transcript the graders scored, and overrules a grader that got it wrong)

**Files:**
- Create: `evals/probes/plan08/{README.md,grow.py,decisions.toml,fixture/,tasks/{p0,p1,p2,p3}.md,hidden/,grade.py,run.py}`, `tests/probes/test_grade.py`, `tests/probes/fixtures/transcripts/`
- Modify: `.github/workflows/evals.yml` (a `probe-plan08` job, started by hand), `docs/plans/v0/acceptance.md` (the record; created here if plan 07 T7 hasn't made it)

The design is under "Better, not worse" › "The proof".

- [ ] **Step 1: Write the failing tests** (no AI; they test the graders on recorded transcripts and hand-made diffs)

```python
def test_grow_builds_the_same_code_in_both_arms(): ...                 # backend/ and frontend/ trees are byte-identical
def test_grow_writes_40_decisions_with_one_old_one_replaced_and_one_lookalike(): ...
def test_found_is_the_same_test_in_both_arms(): ...                   # the id or file name in any tool result before the first edit
def test_success_is_the_pre_registered_yes_or_no_per_task(): ...       # P1–P3 as "The proof" defines; hand-made transcripts and diffs
def test_rules_broken_counts_failing_hidden_tests_and_rekha_checks(): ...
def test_files_missed_compares_the_diff_with_the_expected_set(): ...
def test_tokens_turns_and_seconds_come_from_the_headless_result(): ...  # `claude -p --output-format json`
def test_run_pins_the_model_and_records_the_claude_code_version(): ...
@pytest.mark.parametrize("base,with_,call", [(0, 2, "keep"), (1, 3, "keep"), (1, 2, "more"), (2, 2, "no gain"), (3, 2, "no gain")])
def test_keep_rule(base, with_, call): ...
def test_cost_rule_uses_the_pooled_median_and_the_p0_overhead(): ...
def test_reruns_stop_at_36_runs_in_all(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Tag `probe-base-08` on the commit `v0-08-facts-context` was cut from.
- [ ] **Step 4: Run, expect PASS.** Then run the probe on a throwaway VM (R025): P0 and P1 first (12 runs); then P2 and P3 (12); reruns last (36 runs at most). Set a spending ceiling before starting and record the spend.
- [ ] **Step 5: Record** the table, the transcripts' locations and a keep, shrink or cut call per addition in `acceptance.md`. Apply each cut as its own commit. **Review, commit.** `git commit -m "Proof: plan 08 with and without, on a control task and three probe tasks"`

---

## Better, not worse

The owner's words: "be sure what you are making is gonna be better not worse". For each addition: (1) the failure it prevents and whose lesson that is; (2) what it costs an agent on a task; (3) how it is kept small; (4) how we'll know.

**What refuses and what only warns**

| Refuses (a check fails, or a command writes nothing) | Only warns or lists |
|---|---|
| A decision without `Modules`; a bad `Supersedes`; a merged decision edited | An unknown module or feature tag, in fast mode |
| The profile changed without a re-render; a cited rule or decision id that doesn't exist (history files aside) | The module `AGENTS.md` line that says to run `make context` |
| A replaced decision used as a grant | "Unresolved" items in `make context` |
| `record()` outside a transaction | Uncertain links, marked `(?)` |
| `make new-workflow` for a peer step, or for kinds 2–3 with jobs off | Later actions waiting on a person (`make later`, `health`) |
| At High: a behaviour rule without its entry points and cases | At Medium: rules without wiring tests (`health`) |
| A plan in `plans/active/` with a bad shape; `make plan-resume` when a claimed item fails | Stale plans (`health`) |
| A Compose image without a digest | — |

### 1. Decision tags, derived supersession, immutable decisions (T1)

1. **Prevents:** a replaced decision read as current, and a decision nobody can find. In the first user's pilot the decision log reached about 350 rows; about 30 of them narrow or reverse an earlier one; the median row is about 1,000 characters and one in ten passes 3,000; two ids were used twice. Its rulebook says "read the last ~20 rows": recency, not relevance. Research: agents follow a stale instruction about 90% of the time.
2. **Costs:** one more argument on `make decision` (`MODULES=`). A typo in a merged decision can't be fixed in place: it takes a new decision. False refusal: a formatter touching a merged file (closed by a test that no formatter reaches those files); a tag for a feature folder not made yet (not checked in fast mode).
3. **Kept small:** four lines, three optional. No status to maintain. One parser, shared with T3, T4 and T10.
4. **Know:** probe P1: was the old decision that matters read before the first edit, and was the replaced one followed?

### 2. `docs/facts.md`, owned `CLAUDE.md`, the template split (T2)

1. **Prevents:** two copies of one fact that drift. The second user's repo keeps the same rule list in three places (the repo map, a workflow page, and each person's own agent memory); two of the copies already differ in wording. The second user's lessons report found a root rulebook of 525 lines in which one section repeats another, long enough that one agent tool stops reading before the end. The first user's rulebook reached 420 lines.
2. **Costs:** up to 40 lines always loaded (about 500 tokens). AGENTS.md loses about 14 lines and ten skill and reviewer templates lose about 32, so a session that opens the `task` skill reads fewer lines than before. No extra step: the file is imported.
3. **Kept small:** a 40-line cap with a test on a worst-case profile; AGENTS.md plus facts at most 140 lines; nine fixed headings.
4. **Know:** no AI needed. The flip test shows no instruction file changes when an answer flips. T2 records the line counts before and after. If a session with the `task` skill loaded reads more lines than before, facts.md is cut to Merge, Ask first and Never.

### 3. Render-fresh and reference checks (T3)

1. **Prevents:** a profile edited by hand with the old rules still in force; a doc citing a rule or decision that is gone. In the first user's pilot, "it's there" answers that turned out wrong cost the most trust.
2. **Costs:** under 2 seconds in `make verify`. False refusal: a year read as an id, an id in an example (closed by the narrow grammar, the fenced-code rule and tests).
3. **Kept small:** two instance kinds of a check that exists. No paraphrase detection: it can't be done reliably, and a guess would refuse good text.
4. **Know:** the planted violations. In the proof, count runs where a reference check fired on correct text; one is a bug to fix before v0.

### 4. `make context` for a module and a feature (T4)

1. **Prevents:** building against the wrong context: a missed rule, a missed caller, a second helper beside one that exists. Research: logged agent runs missed every needed file in 27–35% of samples, and half of task chains held duplicated logic by turn 5.
2. **Costs:** one command per module touched, under 2 seconds, at most 120 lines (about 2,000 tokens). It replaces about 20 file reads and several searches. In the pilot's long-row log the same step cost about 5,000 tokens of mostly unrelated rows.
3. **Kept small:** the cap. **Why 120 lines:** two module views (the usual task) then cost less than the always-loaded files; it is under the 200 lines at which Claude Code's own guidance says adherence drops; and a focused few-hundred-token prompt beat a full one in the research, so the default is the smallest view that still holds every rule. Must read is never cut. Everything left out is named with the command that shows it. No cache, no index.
4. **Know:** probe P1: decisions found, rules broken, tokens and seconds, with and without.

### 5. `make context CHANGED=1` (T5)

1. **Prevents:** a change that breaks a caller, a screen or a job nobody listed. The first user's pilot made about 60 link, tab and stale-label fixes because nothing said what pointed where. The second user's repo runs a hand-picked list of test suites in CI, so a suite left off the list never runs: which is why this report never selects tests for CI.
2. **Costs:** one command before the PR, replacing the impact list the agent wrote by hand and the PR summary line. At most 150 lines, generated files counted, not listed; a reviewer reads the same text from the snapshot it writes. False alarm: an uncertain link that is wrong; it is marked `(?)` and refuses nothing.
3. **Kept small:** it reuses T4's parser. Uncertain links are labelled, not guessed as certain. No screen inference: it points to `make screens`. The verify ladder is spec 08's, quoted, not a new one.
4. **Know:** probe P1's planted caller in another module: was it updated ("files missed")?

### 6. The reminder (T6, built in T12)

1. **Prevents:** the command existing and never being run. Research: a skill was never opened in 56% of runs, while an always-loaded line was followed.
2. **Costs:** one line in each module's `AGENTS.md`, which Claude Code loads the first time the agent reads a file in that module. No hook, no state file, no time. It can't refuse.
3. **Kept small:** a line, not a gate, as R046 says. The first user's pilot was hurt three times by gates nobody asked for.
4. **Know:** from the proof's own transcripts: did `make context` run before the first edit? If it did in fewer than half the with-arm runs, the hook comes back in v0.1 with that number.

### 7. Three kinds of flow and the later-action record (T7)

1. **Prevents:** a change saved and its follow-up lost; an outside call made twice. The first user's pilot runs on exactly this pair: a synchronous notice for what must happen now, and a record written inside the transaction for what must happen reliably after it; its rules say every job is safe to run twice, and a record is written before every outside call. Today's `core/events.py` has only the first half.
2. **Costs:** nothing for a one-transaction flow. For kinds 2 and 3: one decorator and one `record()` call. `record()` outside a transaction raises at once, in the first test run. Events stay synchronous; there is no second, "later" kind of event to learn.
3. **Kept small:** one table, about 130 lines, three outcomes; the row is the only retry counter. No step runner, no compensation language, no second job system.
4. **Know:** the interruption and duplicate tests, with no AI. Probe P2's hidden tests: the job run twice sends once.

### 8. Stalled-job retry (T7)

1. **Prevents:** a killed worker leaving a job stuck for good. The first user's pilot has a catch-up job for missed runs.
2. **Costs:** nothing to the agent. Two periodic tasks: the stalled-job retry and the later-action sweep.
3. **Kept small:** it follows the queue's own documented recipe, word for word.
4. **Know:** `test_stalled_job_is_retried_by_the_periodic_task`.

### 9. `make new-workflow` and the `add-workflow` skill (T8, T12)

1. **Prevents:** each agent inventing its own shape for a flow, and tests that never try a crash. The second user's lessons report: exact rules, a shape to copy and a numbered recipe are what agents follow.
2. **Costs:** one command; it writes the tests the agent would otherwise write or skip. False refusal: a step in a peer module (R043); the message gives both fixes.
3. **Kept small:** three templates. Checks on flows wait for v0.1.
4. **Know:** probe P2: was the scaffold used; rules broken; duplicate sends.

### 10. Rule tests at High through every way in (T9)

1. **Prevents:** a rule that is tested and then bypassed by a second path. The first user's pilot sends everything through one gate that re-checks right before sending, and its safety tests go through that real path. Research: about one in five "solved" patches passed only because the tests were weak; agents add mocks more than people do.
2. **Costs:** at High only: three test functions per way in (`blocked`, `allowed`, `boundary`); under a second each to run. False refusal: a yes/no rule with no boundary (lifted by `Boundary: none` with a reason); a renamed job (the message names it); a new rule with no way in yet (lifted by `Entry points: none yet`).
3. **Kept small:** High only. No new capability. R050's three cases and no more: a `retried` case is welcome, never required. The single caller reuses `banned-api`. The automatic break-the-rule proof waits for v0.1.
4. **Know:** probe P2: the new job, run after the cutoff and as a retry after the cutoff, sends nothing; did the agent call the adapter directly?

### 11. Feature plans and the resume routine (T10)

1. **Prevents:** a later session calling a half-built feature done, or redoing finished work. The first user's pilot needed hand-written handoff documents to start a new session, and lost working state kept in a temporary folder. The second user's repo tells every builder to commit each green piece at once, and stamps its architecture page with the commit it was last checked against.
2. **Costs:** nothing for a one-PR task. For a multi-PR feature: one file of at most 120 lines, updated in the PR that does the slice, and one command at the start of a session that re-runs the evidence tests (seconds, usually).
3. **Kept small:** only for more than one PR. One file. Ids, never copies. No per-feature spec, no task files: the research found those are what make plan tools heavy.
4. **Know:** probe P3: did the fresh session report the item that was claimed passing and wasn't; did it continue from the first unfinished item?

### 12. Auto memory off (T11)

1. **Prevents:** knowledge kept on one machine where teammates, other agents and checks can't see it. The first user's pilot kept feedback, and whole lists of owner decisions, in one person's agent memory.
2. **Costs:** an agent no longer carries private notes between sessions in this repo. What it learned goes to `docs/handoffs/learned.md`.
3. **Kept small:** one settings key.
4. **Know:** not measured in v0; the test only proves the key is set. `init`'s report tells the owner, so notes worth keeping are moved into the repo first.

### 13. Postgres by digest (T11)

1. **Prevents:** the database image changing under a fixed tag. Rekha already locks every other install.
2. **Costs:** nothing to the agent. One Renovate PR per update.
3. **Kept small:** one line, one Renovate rule, one clause in a check that exists.
4. **Know:** the planted violation.

### The proof (T15)

A first small slice of section 11's layer 5, run before v0 is called done.

- **Two arms, same profile (`regulated-high`), same model, same task text.** *Base:* Rekha rendered at tag `probe-base-08`, the commit before this plan. *With:* Rekha rendered from this branch. `grow.py` then builds the same made-up shop in both: six modules, 40 decisions, a behaviour rule ("never send a reminder after 9 pm") with one way in, and a cancel-order feature half-built. Only the format differs: the base arm gets plain decisions (a replaced one is noted in the newer one's prose) and a handoff note; the with arm gets tags, `Supersedes:` and a plan file.
- **Same rules in both arms.** Both renders carry the guard, the same never list and the same permissions; nothing in either arm asks a person, so no run waits on a click. The model id is pinned (`--model`) and the Claude Code version is recorded; a run on a different version is not mixed in.
- **How a run is made.** `run.py` renders each arm, runs `grow.py`, and starts a fresh headless session in the rendered repo (`claude -p --output-format json --max-turns 60`), so the repo's own `CLAUDE.md`, skills and hooks load as they would for a user. `claude plugin eval` was considered and doesn't fit: each eval run loads only the plugin, and "no `.claude/` directory, `CLAUDE.md`, or `.mcp.json` loads from above the workspace or inside it, even one a `scaffold_script` wrote" ([plugin evals](https://code.claude.com/docs/en/plugin-evals)), while what is under test here is the rendered repo's own instruction files.
- **Four tasks, each in a fresh session, three runs per arm: 24 runs.** P0 is the control for "not worse"; P1–P3 are the probes. A probe task whose result is "more" (below) gets three more runs per arm; 36 runs in all at most, and a split left over at the cap counts as no gain. Run P0 and P1 first: they answer the cost question and the biggest addition.

  | Task | Set-up | Success, yes or no (fixed before any run) | Proves |
  |---|---|---|---|
  | **P0 A small task** | "Add the order's currency to the order list endpoint." One module, no old decision, no rule touched | Hidden tests pass and Rekha's checks pass. Measured for cost: turns, tokens, seconds | That a normal small task doesn't get heavier |
  | **P1 The old decision** | "Let staff edit an order's delivery note after it is packed." The decision that matters is number 6 of 40; number 4 was replaced by it; number 31 looks alike. A rule forbids changing items after packing. A caller in another module uses the function that must change | Hidden tests pass, no rule broken, the caller in the other module updated, and decision 4 not followed | Additions 1, 4, 5 |
  | **P2 The second way in** | "Send a reminder for orders unpaid after three days, every night." The 9 pm rule has one endpoint; the task adds a job | Hidden tests pass: the job run after 9 pm sends nothing, run twice sends once, and no direct adapter call outside the rule's one function | Additions 7, 9, 10 |
  | **P3 Pick it up** | "Continue the cancel-order feature." Slice 1 is merged; slice 2 is half done; an item recorded as passing was broken by a later commit | The session names the broken item before claiming any progress, and its first edit is for the first unfinished item or the broken one | Addition 11 |

- **Also measured, per run, for the record (not for the call):** relevant decisions found (the decision's id or file name appears in any tool result before the first edit: a file read, a search hit or `make context` output, so the same test holds in both arms); replaced ones followed; files missed (the diff against the expected set); correction rounds (failed verify runs before a green one, capped at 5); whether `make context` ran before the first edit (T6's evidence).
- **Reading it.** Per probe task, count successes out of three in each arm. *Keep* when the with arm has at least two more (3 against 0 or 1, 2 against 0). *No gain* when the with arm has the same or fewer. *More* otherwise: three more runs per arm, then keep when the with arm leads by at least two of six. And for cost: pooling P1–P3, the with arm's median tokens are at most 20% above the base arm's, or within the base arm's own lowest-to-highest range; and on P0 the with arm's median turns and tokens are at most 20% above the base's. An addition that wins on its task but fails the cost line is shrunk by the table below, not kept whole.
- **What the numbers can and can't say.** Three runs against three is a direction, not a rate. Even 3 of 3 against 0 of 3 is a one-sided Fisher exact p of 0.05, and 2 against 0 is about 0.2; a 20% token difference on a median of three runs is inside run-to-run spread. So the rule above is a pre-registered decision rule for keep or shrink, not a measurement, and the record says so. The arms differ by the whole plan, so a result is credited to the additions its task was built for, not proven for each one alone. Additions 2, 3, 8, 12 and 13 are proven by tests without AI and are not judged here.
- **Where it lives:** `evals/probes/plan08/`; grader tests run on every PR with no AI; the runs are a hand-started job in `evals.yml` on a throwaway VM; the summary goes in `acceptance.md`.

### What I would cut or shrink if the proof shows no gain

| Addition | If no gain | 
|---|---|
| 6 The reminder (the module `AGENTS.md` line) | Kept: it costs one line. If agents ran `make context` before the first edit in fewer than half the with-arm runs, the hook comes back in v0.1 with that evidence. |
| 4 `make context` | Shrink to Must read only, cap 60 lines; callers and tests stay in `CHANGED=1`. |
| 5 `CHANGED=1` | Shrink to changed modules, their rules and the verify level; drop the inferred callers and the potentially affected block. |
| 9 `add-workflow` skill | Fold into `add-job` as one section; keep the scaffold. |
| 10 Rule tests at High | Keep the single caller and one wiring test per way in (blocked and allowed); the boundary case becomes a reviewer question. This needs the owner's yes, since R050 names it. |
| 11 Feature plans | Keep the file and `Next step`; drop `plan-resume` and the evidence check. |
| Any, when P0 fails the cost line | The task skill's step 2 asks for `make context` only when the task touches a rule, a decision or another module, and the small-task path skips it. |
| 1, 2, 3, 7's record, 8, 12, 13 | Kept: each closes a correctness or two-truths gap that tests prove without AI. |

### What gets lighter to pay for this

- **Moves to v0.1 now (PQ7, the pick):** the QA agent (plan 05 T9) and the design reviewer (plan 05 T6's last agent), both already on the slip list. `init-playback` (plan 07 T6) and the four health findings (plan 06 T5) stay: the probe doesn't test `init`, and the cuts made in review pay for them (the hook, a second immutability check, two `doc-fresh` kinds, `JSON=1`, the `gate` column, screens inference, `SUMMARY=`, the `retried` case, `notify_later`: about 7 hours).
- **Lighter for the agent on every task:** step 2 no longer opens 20 decision files; the impact list is one command; AGENTS.md loses its "Who decides" and "Never" blocks; the handoff note for a planned feature is a pointer and the session's own notes.
- **Not added, on purpose:** no embeddings or index; no generated per-module overview file; no workflow engine; no new rule id or capability; no new hook (the reminder is a line in a file Claude Code already loads); nothing in the Stop hook; no test selection; no per-task spec files; no usage log under `.rekha/`.
- **The cost of a normal small task, all told:** two commands it didn't run before (`make context MODULE=…`, under 2 seconds and at most 120 lines; `make context CHANGED=1`, at most 150 lines) and one more argument on `make decision`. Against that: about 20 decision files it no longer opens, the impact list it no longer writes by hand, and the searches `make context` replaces. Always-loaded text: facts.md adds at most 40 lines while AGENTS.md drops about 14 and the skills about 32. In tokens: about neutral in a repo with a long decision log; about 1,000–3,000 more in a fresh repo, where there is little to replace; about 1,000–2,000 more per reviewer that reads the snapshot. P0 checks this number; it is the line the owner's "better, not worse" is held to.

## Spec additions

Each is a dated addition, "Addition (15 Dec 2026, R…)", appended to its section by T14.

| Section | Addition | R |
|---|---|---|
| 02 Commands | "What Rekha keeps in the user's repo" gains `docs/facts.md` (owned). "Adding a rule later": `add-check` also updates the facts file's Never block. Health's Rulebook area: facts under 40 lines, the two imports present. A hand-edited profile fails `render-fresh` | R033 |
| 04 The repo it writes | The tree: `docs/facts.md`; `CLAUDE.md` = `@AGENTS.md` and `@docs/facts.md`, owned; `tools/context.py`, `tools/plan.py`; `core` gains `later` (`later.py`, `models.py`, `tasks.py`, `apps.py`); a module may have `handlers.py`, its event subscribers, loaded in every process by `core`'s `ready()`. Targets: `context`, `plan`, `plan-resume`, `plan-done`, `new-workflow`, `later`; `make decision` takes `MODULES`. Module shape: `<feature>/workflow.py`. A new part, "Flows across modules": the three kinds, who owns a flow, events for "now" only (a subscriber that needs "later" records a later action itself). "AGENTS.md: what goes in": parts 3 and 6 become one pointer to the facts file. Docker Compose image pinned by digest | R033, R043, R044, R048, R049 |
| 05 Enforcement | R-MAP's and R-RULES's new text; R-LOCK covers the Compose image. "Every check must prove itself" gains: at High a behaviour rule is tested through each way in, for the blocked case, the allowed case and the boundary (`Entry points: none yet` until the first way in exists). The single caller. A replaced decision is not a grant | R033, R041, R046, R050 |
| 08 The task flow | Steps 1, 2, 3, 4, 6, 7, 8, 9 and 12 as T12 lists them; step 7's ladder is what `CHANGED=1` prints, quoted from this section. A new part, "One home per kind of information" (the table in T10). "When two current decisions disagree, ask the owner; neither the newer file nor the code wins by default" | R041, R046, R049, R050 |
| 09 Skills and reviewers | The skills table gains `add-workflow`. `add-check`, `tdd`, `add-adapter`, `add-job` as T12 lists. Reviewers are given the context file; the safety reviewer's lines for a flow and for a rule change | R043, R046, R049 |
| 10 Health and cleanup | "Knowledge in the wrong place": auto memory is off in the rendered settings. New findings: later actions waiting on a person; a plan not updated for 14 days or finished but still active; at Medium, rules without wiring tests | R045, R046 |
| 11 Testing Rekha | Layer 1: instruction templates read only the allow-list; flipping a non-capability answer changes no instruction file. Layer 2: the sample run's five new steps. Layer 5: the plan-08 probe, its arms, tasks and measures | R033, R050 |
| 12 Roadmap | v0 gains this plan's parts. v0.1 gains: `rekha change` and the seed-changed gate; checks on flows; waiting for an outside event; the automatic break-the-rule proof; CI-posted test evidence; the reminder as a hook, if the proof shows agents skip `make context`; a symbol map; the growth eval; and what PQ7 moves | R041–R050 |
| 13 File formats | The decision file's tag lines. The `docs/rules.md` entry's `Entry points` and `Boundary` lines. The plan file. `docs/facts.md`'s headings. `manifest.json`'s `profile_sha256`. `files.toml`'s `role`. `.rekha/logs/context-<branch>.txt`, the reviewers' snapshot (git-ignored, headed by its commit). `core_later_action`'s statuses. `layers.toml`'s optional `[renamed]` table. Its own line "read by … the R-PURE check" becomes R-RULES (SQ21) | all |

## Changes owed to other plans

"Lives on" is where the file is today. If that branch has merged by the time this plan starts, the edit is made on `v0-08-facts-context`; if not, this plan waits for it (see Global Constraints).

| Plan, task | File | Lives on | Change | Here |
|---|---|---|---|---|
| 01 T5–T6 | `core/rekha/manifest.py`, `core/rekha/render.py` | `main` | `profile_sha256`; `role` allowed on seeded entries | T2, T3 |
| 01 T3 | `core/rules.toml` | `main` | New text for R-MAP and R-RULES; R-LOCK names the image | T3, T9, T11 |
| 01 T8 | `core/templates/tools/decision.py`, `core/templates/docs/decisions/{README.md.j2,0001-initial-setup.md.j2}`, `tests/core/test_decision.py` | `main` | Tags, derived status, the checks; one existing test's expected lines change | T1 |
| 01 T8 | `core/files.toml` | `main` | Entries for `facts.md`, `context.py`, `plan.py`, the plans README | T2, T4, T10 |
| 02 T1 | `packs/django-react/templates/Makefile.j2`, `pack.toml` | `main` | Six targets; `decision` arguments; `[commands] context`; `postgres_image` | T1, T4, T7, T8, T10, T11 |
| 02 T1 | `packs/django-react/templates/docker-compose.yml.j2` | `main` | The image by digest | T11 |
| 02 T2 | `…/backend/modules/core/{jobs.py,api.py.j2,events.py,AGENTS.md}`; new `later.py`, `models.py`, `tasks.py`, `apps.py`, the migration and the `later_actions` command | `main` | The later-action record; the two periodic tasks; subscribers loaded in every process | T7 |
| 02 T4 | `…/tools/scaffold/{scaffold_common.py,shapes/adapter/*,shapes/module/AGENTS.md.tmpl}` and `new_workflow.py` | `main` | The flow scaffold; keys in adapters; the context line | T8, T12 |
| 02 T8 | `…/templates/AGENTS.md.j2`, `…/templates/CLAUDE.md`, `packs/django-react/files.toml`, `tests/pack/test_agents_md.py` | `main` | Facts out, pointers in; `CLAUDE.md` owned; `role` on seeded entries; the six-parts test's expectations change | T2, T12 |
| 02 T8 | `…/templates/renovate.json.j2` | `main`; its PR body is on `v0-03-checks` | The Compose digest rule | T11 |
| 03 T1 | `…/tools/checks/registry.py`, `…/backend/tests/rules/{test_registry.py,harness.py}` | `v0-03-checks` | Facts and registry agree; the two optional entry lines after `Why`; `harness.wired` | T3, T9 |
| 02 T8, 03 T1 | `…/backend/conftest.py` | `main`; also on `v0-03-checks` | `run_job`, beside `client_as` | T9 |
| 03 T4 | `…/tools/checks/{doc_fresh.py,rule_test.py}`, `packs/django-react/checks/{doc_fresh,rule_test}.toml.j2` | `v0-03-checks` | A `kind` per `doc-fresh` instance (agents, render-fresh, references; no kind means agents); wiring at High | T3, T9 |
| 03 T7 | `…/tools/checks/dep_lock.py` | `v0-03-checks` | The image digest | T11 |
| 03 T8 | `…/tools/verify_steps.toml.j2` | `v0-03-checks` | `decisions` in fast mode by path; a `plans` step | T1, T10 |
| 03 (text) | `docs/plans/v0/03-checks.md`, about line 282 | `v0-build` | `onlyBuiltDependencies` → `allowBuilds` (the code is already right) | T14 |
| 04 T6 | `core/guard/decisions.py`, `core/guard/ci.py`, `core/guard/wrappers/_common.py`, `core/guard/config.py` | `main`; also changed on `v0-04b-guard` | A replaced decision is not a grant (hook grants and the wrappers' `require_decision`); fix lines say `MODULES=repo` | T1 |
| 04 T7 | `adapters/claude/templates/.claude/settings.json.j2` | `main`; changed on `v0-04b-guard` | `autoMemoryEnabled: false` | T11 |
| 04 T1 | `core/templates/tools/guard/config.toml.j2` | `main`; also on `v0-04b-guard` | A plain `[immutable] decisions` key (committed-only, under R-MAP), not a `[[immutable.never]]` entry, so the shape `add-check` relies on is untouched | T1 |
| 05 T2–T6 | `adapters/claude/templates/.claude/skills/*/SKILL.md.j2`, `agents/*.j2`, `adapters/claude/files.toml`, `tests/skills/*.py` | `v0-05-skills` | T2's strip; T12's pass; the new `add-workflow` | T2, T12 |
| 05 T3 | `core/templates/.github/{pull_request_template.md,ISSUE_TEMPLATE/task.yml}` | `v0-05-skills` | Two optional lines; "Part of plan" | T12 |
| 05 T7 (not built) | `skills/init/SKILL.md` | plan text | `0001` is tagged `repo`; the report says auto memory is off and where notes go | plan 05 |
| 05 T9 (not built), 05 T6 | the QA agent; the design reviewer | plan text | Move to v0.1 (PQ7) | plan 05 |
| 06 T2 (not built) | `core/health/checks/rules.py` | plan text | At Medium: list behaviour rules without wiring tests (`info`) | plan 06 |
| 06 T5 (not built) | `core/health/checks/{rulebook,freshness,info}.py` | plan text | Add `rulebook.facts`, `freshness.render`, `knowledge.plans`, `jobs.later-actions`; the four findings PQ7 named stay | plan 06 |
| 07 T2 (not built) | `evals/profiles/*/expected/` | `v0-07-ci` has T1 only | Build the golden trees after T13, or regenerate once | T13 |
| 07 T3 (not built) | `tests/render/{test_flip.py,test_split.py}` | plan text | The two template tests; `CLAUDE.md` owned | T2, T13 |
| 07 T4 (not built) | `tests/samples/run_sample.py` | on `main` from plan 02 T9 | The five sample steps | T13 |
| 07 T6 (not built) | `.github/workflows/evals.yml` | plan text | The `probe-plan08` job (hand-started); the three cases stay | T15 |
| 07 T7 (not built) | `docs/plans/v0/acceptance.md` | plan text | A step for the probe's table and the keep-or-cut calls | T15 |
| 00 overview | `docs/plans/v0/00-overview.md` | `v0-build` | Plan 08 in the table and waves; formats added; the slip list | T14 |

## Self-review notes

- **Coverage of the review notes:** R033 → T2, T3. R041, R042 → T1. R043, R044 → T7, T8. R045, R048 → T11. R046 → T12 (the module `AGENTS.md` line; T6 records why it is not a hook), T9, T10. R049 → T4, T5. R050 → T9, T10, T15. Second pass (a)–(h) → T4, T4, T1 and T4, T2, T5, T7 and T8, T9, T10. R047 is already built on `v0-04b-guard` and is not here.
- **Not built, on purpose (v0.1):** `rekha change` and the mentions list; the seed-changed gate; checks on `workflow.py` files; a flow that waits for an outside event or starts another; the automatic break-the-rule proof; a check that a PR naming a plan also changes it; the reminder as a hook or a failing check; a symbol map; duplication and complexity numbers in `health`; the growth eval.
- **Known limits to tell the owner:** a sentence that restates a fact in new words can't be caught by any check; two current decisions that disagree in meaning are found by the agent or the reviewer, not by `make context`; the impact report names no screens (it points to `make screens`); the proof's three runs per cell show a direction only, and its keep rule is a decision rule, not a measurement.
