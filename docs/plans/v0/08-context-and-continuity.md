# Context and continuity Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** As a rendered repo grows, an agent still finds what applies to its change, a decision still has one home, a flow across modules survives a crash and a second run, a behaviour rule is proven at every way in and never slips back to "not enforced yet", and a feature spread over several PRs can be picked up by a fresh session. Each addition is kept only if a small with-and-without proof shows it helps, and no result of that proof removes something the owner approved.

**Architecture:** One rule covers all of it: **every fact has one home, and views are computed, never stored.** Setup facts live in one owned file (`docs/facts.md`). A decision says what it is about in its own lines; its status is derived from newer decisions, and a merged decision never changes. A rule's state (pending or active) lives in the profile, and one stdlib script rebuilds every derived view of the rules. `make context` is a stdlib script that joins decisions, rules, exceptions, plans and the parsed code at call time and prints three tiers; it writes nothing to the repo (`CHANGED=1` also leaves a git-ignored snapshot for the reviewers, bound to the exact change). Flows across modules come in three kinds with one small `core` helper and no workflow engine. Rule tests at High go through the real endpoint or job. A feature plan is one file with evidence per acceptance item and a fixed resume routine. The reminder to run `make context` is one line in each module's `AGENTS.md`: no hook.

**Tech Stack:** Python 3.13 standard library (`ast`, `tomllib`, `json`, `hashlib`, `subprocess` for git), Jinja2, pytest and pytest-django, Procrastinate (the pinned version in `pack.toml`), Docker Compose, Renovate, `claude -p --output-format stream-json` for the proof.

**Spec:** `docs/spec/02-commands.md`, `04-repo-it-writes.md`, `05-enforcement.md`, `08-task-flow.md`, `09-skills-and-reviewers.md`, `10-health-and-cleanup.md`, `11-testing-rekha.md`, `12-roadmap.md`, `13-file-formats.md`; `review-notes.md` (the R033 section, "Outside review", R041–R050, "second pass: verified facts", "third pass"); `docs/research/context-and-workflows.md`, `no-two-truths.md`, `architecture-for-agents.md`, `ui-navigation.md`, `pilot-lessons.md`. Where this plan and the research differ, the review notes decide, and the difference is listed under "Where this plan departs from the research".

## Open for the owner

Nothing here is open any more. The owner said yes to every row on 15 Dec ("yes to all your picks"), and the plan is written on them; the table stays as the one list, and the numbers are kept so earlier notes still point at the right row. OQ1–OQ4 were settled earlier the same day (R054, R055, the scenarios, R058) and are under "Already answered". OQ9–OQ11 are plan 09's and OQ12–OQ14 are the guard-tighten lane's (overview). Two rows changed after the yes and say so: OQ12 (the fourth review: the mark is a merge commit) and OQ14 (superseded by R060, as R063 narrows it).

| # | Question | Answer (the owner's yes, 15 Dec) | Touches |
|---|---|---|---|
| OQ5 | **Activating a rule.** Moving a rule from pending to active edits `.rekha/profile.json`, a guard file (a click today). Is the owner's recorded go-ahead enough? | Yes: a recorded decision that names the rule, no click. Activation only ever tightens. Turning a rule back to pending is never a command: it takes a decision that retires or replaces the rule. | T9 |
| OQ6 | **A very long "never".** R033 puts the top-five Never in `docs/facts.md` "in the owner's words". The renderer accepts a single never longer than the whole file's 4,000-character cap. | Past 300 characters the facts file shows the rule's id and "read it whole: `docs/rules.md#…` (required)", never a shortened text. Asking the owner for a short form in the playback waits for v0.1. | T2, T4 |
| OQ7 | **The proof's size.** The review asks for the small-task control on a nearly empty repo too. That is 30 runs to start, not 24. | Raise the cap from 36 to 42 runs. Reruns go in a fixed priority (P1, P2, P3); a comparison that isn't rerun is recorded "inconclusive", never "no gain". | T15 |
| OQ8 | **When instructions disagree.** A fresh agent has no rule for it today. | One line in `docs/facts.md` and the `task` skill: a rule in `docs/rules.md` or a fact in `docs/facts.md` beats a skill or an `AGENTS.md` line; a current decision beats an older spec line; anything else, ask the owner. No universal "code wins" (unchanged). | T2, T12 |
| OQ9 | **Where the production-data choice is kept, and when "automatic" is the default** (plan 09). R051 says automatic is the default "when there is a production database"; nothing in the profile says whether there is one. | A defaulted question, E9 (`auto`, `click`, `none`), shown in the playback and never asked. Default `auto` when the stage (S1) is pilot or production, `none` for a prototype. A prototype that goes to pilot gets the choice in that re-render's playback. | plan 09 T2 |
| OQ10 | **Plan 09's size.** R053 approved "full scope (~59 h)". Written out, it comes to about 72.5 hours. | Accepted at about 72.5. The extra was R057's first task (4), the reader's own copy of `main` (4), two verify steps and the sample step (3), and a closing attack review (2.5). R062 and the fourth review's fixes have since taken plan 09 to about 93 (its own hours table says where). The slip list in plan 09 says what waits first; the reader's account, the role check, the column list and the budget never wait. | plan 09 |
| OQ11 | **Columns that can never be listed** (plan 09). D11 lets a decision open a blocked column kind. Should a decision also be able to open a password hash, a token or a session key? | No: a column named like a secret is refused with or without a decision. A decision can be forged (a known limit), and nothing an agent debugs needs these. | plan 09 T7 |
| OQ12 | **"Since the owner last looked"** (R056): `health` lists decisions merged since then. What records that the owner looked? | `make health SEEN=1`, run by the owner, writes the mark to a file in the owner's folder outside the repo; agent roles are denied that form of the command. With no mark, `health` lists the last 14 days. **The mark is the commit of `origin/main` that was listed up to, not a decision number** (the fourth review): numbers aren't in merge order, so a lower one that merged later would be hidden. | overview G3, plan 06 T5 |
| OQ13 | **Where "the owner typed it" is read from** (R056). The decision says the session transcript. Claude Code documents only the transcript's path, not the shape of its lines, and says the file can lag the conversation. | Keep the transcript, as decided. One function knows its shape, pinned by a recorded transcript per supported Claude Code version; an unknown shape fails closed (the go-ahead doesn't count). If an update breaks it, the same function can read the documented `prompt` field of the prompt-submit hook instead. Text marked as pasted doesn't count as typed. | overview G3 |
| OQ14 | **Who records a Renovate bump on its branch?** A standing grant lets the bump pass CI only once `accept_edit.py` has recorded it in the manifest, on Renovate's branch (R052's route, now also for packages and the Postgres digest). Nothing runs that command when nobody is present. | **Superseded by R060, as R063 narrows it: nobody records anything.** The owned-file hash of a dependency manifest and of the Compose image line is taken over a normalised form, so a version or digest bump doesn't change it. Renovate's version-only pull requests for packages already listed, and its Postgres digest updates, merge unattended where an agent may merge, when every commit is GitHub-verified as Renovate's. GitHub Actions pin updates stay owner-merged until v0.1's layered rulesets. Where a person merges (C2), the owner merges all of Renovate's pull requests. | overview G4, T12 |

**The fourth review's three questions, answered the same day ("yes to all your picks, keep going"):** **R061:** at High, a decision that grants an ask-first action passes CI only with the owner's comment on the pull request (R059); a bound chat yes lets the agent go on locally; at Medium a bound chat yes is enough (overview G3). **R062:** the production reader runs as a separate account on the computer, set up once by the owner; without it, production reads stay off (plan 09 T4). **R063:** Renovate's library and Postgres digest updates merge unattended; GitHub Actions pin updates stay owner-merged until v0.1; where a person merges, the owner merges Renovate's pull requests (overview G4).

**Already answered, for the record (review notes, 15 Dec evening):** PQ1 yes, lean; PQ2 the new `core` files are owned; PQ3 a replaced decision is refused as a grant; PQ4–PQ6 yes; PQ7 the QA agent and the design reviewer move to v0.1, `init-playback` and the four health findings stay; PQ8 the caps are 40 lines and 4,000 characters, 120 lines, 150 lines; the reminder is an `AGENTS.md` line; `retried` is optional; no `notify_later`; `health` says plainly when CI never runs. **Settled with the third review (R054–R058):** OQ1, an ordinary push of the current task branch needs no decision (R054; R034's row is reworded, and `push.py` is tightened in the guard-tighten lane); OQ2, `enforce_admins` stays false, the update ruleset's admin bypass becomes "pull requests only", and `health` says what admins can still do (R055); OQ3, the acceptance scenarios are approved, with a sixth for the outside-action failure window; OQ4, the Postgres digest gets its own narrow standing grant, apart from the action pins (R058: the image name and tag unchanged, nothing else in the pull request); it is built in the guard-tighten lane with the grants for Renovate's dependency updates (the review notes' "Checks fix follow-ups").

**Scope is frozen.** The owner's rule after the third review: v0's scope freezes once plans 08 and 09 pass the fourth review; then build and measure. The fourth review is in (15 Dec); its verdicts are folded into the tasks below as fixes, and there is no fifth design review: the next review is of the built code. Everything in this plan traces to an owner decision (R033–R063), a finding of the four reviews, or a fix needed to make one of those buildable. Anything else found while building goes to section 12 as v0.1, not into a task.

## Global Constraints

- **One home per fact.** Nothing `make context` prints is stored. `docs/facts.md` is the only place a setup fact is written. Skills, reviewers and plans cite ids and paths, never copies.
- **Derived files are rebuilt, never hand-edited.** `tools/checks/rules.json` and the `## Never` block of `docs/facts.md` are written by the render and by `make rules`, from the profile. No skill tells an agent to edit either.
- **Decisions stay immutable.** "Supersession lives on the newer decision; status is derived" (second pass, c). No `Status:` line. A decision file that is on `origin/main` may not change by one byte. One enforcement only: the guard's committed-only path rule (the hook blocks the edit; `ci.py`'s immutable check fails the PR), the same machinery R-MIGR uses.
- **A rule never goes back to pending silently.** Pending means "nothing it applies to is built yet". Once a rule is active, only a decision that retires or replaces it can change that (T9).
- **History is never re-checked.** Merged decisions, `docs/plans/done/` and `docs/handoffs/` may cite a rule or a module that no longer exists. No check fails them for it; `make context` lists a current decision's dangling rule under "Unresolved" instead.
- **No universal "code wins".** When a current decision and the code or the registry disagree, the agent asks the owner with its pick. `make context` lists the disagreement under "Unresolved".
- **`make context` has a navigation budget, and Must read is never cut.** A module view is at most 120 lines and 8,000 characters unless Must read alone is longer; then Must read is printed whole and the first line says so. `CHANGED=1`: 150 lines by the same rule. "Always disclose what was omitted; never truncate critical rules."
- **Flows:** "No workflow engine." Three kinds only. With background jobs off (E4 = no) only the one-transaction kind exists (R044). A flow's owner sits above every module it calls (R043).
- **Rule tests:** wiring tests are required at High only; Medium lists the gap in `health`; Low is unchanged (R046). The cases are R050's three: blocked, allowed, boundary.
- **A plan file only for a feature of more than one PR** (R046).
- **The `make context` reminder is a warning** in v0 (R046): the line in each module's `AGENTS.md` (T12). This plan adds no hook, no click, no permission prompt and no new ask-first item except R044's. No step tells an agent to write under `.rekha/` by hand.
- **Full CI stays.** `CHANGED=1` reports; it never selects tests for CI (second pass, e). It says what CI is *configured* to run; whether CI ran is `health`'s finding (plan 06).
- **Nothing is added to the Stop hook.** New verify steps run in fast mode only when their own files changed. This plan aims to add at most 10 seconds to `make verify` on the `regulated-high` sample; the number is measured (T13), and a steady overrun is a finding to fix, not a flaky red build.
- **No new rule id and no new capability.** Render-fresh and reference checks are instance kinds of `doc-fresh` (R-MAP). Decision and plan shapes are their own verify steps (`decisions`, `plans`), each printing section 05's message under R-MAP; they are not `doc-fresh` kinds. Wiring tests extend `rule-test` (R-RULES). The image digest extends `dep-lock` (R-LOCK). The capability count stays 30 in this plan and in plan 09.
- **The proof can't revoke a decision.** T15 may change presentation, wording and how much is printed. A proposed removal of anything R033 or R041–R050 approved goes back to the owner with the numbers.
- Scripts written into the repo are stdlib-only Python (R025). Made-up examples only: orders, shops, refunds, reminders. Never name the first or second user's product, company or people; never copy their code (R006, R010). No cost figures.
- Branch `v0-08-facts-context`, cut from `main` at stage 1 (see "Order"). Lanes work in their own worktrees and merge into it. One integration owner edits the shared files.

## Review Focus

1. **A year is not a decision id.** `2026`, ids inside fenced code, and vendored skills are not references. → T3 `test_years_code_fences_and_vendored_files_are_not_references`.
2. **A formatter rewrites a merged decision.** No formatter, in the hook or in pre-commit, may touch `docs/decisions/`. → T1 `test_formatters_skip_decision_files`.
3. **Must read is longer than the budget.** It is printed whole and says so; only the other tiers are cut. → T4 `test_must_read_is_never_cut_and_says_when_over_budget`.
4. **A late failure overwrites a success.** Worker A fails, loses its lock, worker B finishes, then A records its failure. The failure must be written under the same lock as the attempt, or as a conditional update. → T7 `test_a_late_failure_cannot_overwrite_done`.
5. **The worker never imports the handler.** Procrastinate's worker loads each app's `tasks.py` only. → T7 `test_the_worker_finds_a_handler_by_its_name`, `test_subscribers_are_loaded_in_every_process`.
6. **A rule that stays pending for ever.** The first reminder job is built and nobody activates the 9 pm rule. → T9 `test_first_entry_point_requires_rule_activation`, `test_active_rule_survives_rerender`.
7. **A plan claims an item passes and nothing was run.** Zero collected tests, a missing test id, or browser-only evidence must never read as verified. → T10 `test_zero_collected_never_counts_as_evidence`, `test_resume_groups_items_by_what_was_really_checked`.
8. **A stale impact report.** Five more files are edited after the snapshot; the commit is the same. → T5 `test_snapshot_is_stale_after_an_uncommitted_edit`.
9. **A deleted public function.** The file is gone, so a scan of the working tree finds nothing to report. → T5 `test_deleted_public_function_lists_its_callers_from_the_old_version`.
10. **History cites what is gone.** → T3 `test_history_files_are_not_checked_for_references`.

## Where this plan departs from the research

| Research (`context-and-workflows.md`) | This plan | Why |
|---|---|---|
| A `Status:` line, rewritten on the old file by `SUPERSEDES` | No `Status:` line; status is computed | Second pass (c): decisions stay immutable |
| One module view, 150 lines, with `SECTION=` | Three tiers, 120 lines, `ALL=1` only | R049; a smaller budget and fewer switches |
| `CHANGED=1` = the module view for each touched module | An impact report bound to base, head and the change's content | R049, second pass (e), third pass F8 |
| `core/workflows.py`: run rows, step log, `run.step`, `on_give_up` | `core/later.py`: one action row, three outcomes, no step runner | Second pass (f): "No workflow engine" |
| A Stop-hook nudge | The line in each module's `AGENTS.md`; no hook | A Stop hook can't let the agent stop and speak to it in one answer (guard fact F20); Claude Code loads a module's `CLAUDE.md` (which imports its `AGENTS.md`) the first time the agent reads, writes or edits a file there ([memory docs](https://code.claude.com/docs/en/memory)). That loads the line; it doesn't promise the agent obeys it before its first write, which is why the proof counts it |
| Events stay for "a lower module tells a higher one" | The same, and no `notify_later` | A subscriber runs inside the caller's transaction, so one that needs a reliable after-commit step records its own later action there |
| Endpoints read from `tools/routes.py` | Parsed from each feature's `endpoint.py` | `tools/routes.py` checks the frontend route tree, not the API |
| R033 check 1: no seeded template reads answers | Instruction templates read an allow-list; product documents get consistency tests | Second pass (d): `docs/rules.md` is seeded and renders `rules` |
| R033: `add-check` updates the facts file's Never block by hand and records the edit | `make rules` rebuilds it; nobody edits it | Third pass F2: a recorded hand edit is kept by later renders, so a later change to the merge policy would leave the old facts file in place |
| A plan file with ticked acceptance lines | Acceptance rows with status and evidence, `Last verified commit`, a resume command | R050, second pass (h) |

## What the third outside review changed

Each finding was checked against the code on `origin/main`, `v0-03-checks` and `v0-05-skills` before it was taken. All sixteen held.

| Finding | Where it is fixed |
|---|---|
| F1 pending rules never become active | T0 (the state's home), T9 (the operation, the trigger, the four tests), T12 (`add-check`), T17 scenario 1 |
| F2 facts and registry contracts | T0 (`rules.json` carries text), T3 (`top_nevers`, the never fingerprint, `make rules`), T12 |
| F3 the later-action race | T7 (one transaction for a local handler; a claim for an outside one; the five missing cases) |
| F4 health can certify the wrong thing | Plan 06 T2–T4; plan 07 T4; T3 (isolated copies for planted negatives) |
| F5 CI obligations | Built on `v0-03-checks` as R052 (the ask-first check in CI, the Renovate standing grant and its manifest-hash adoption route): not planned again here. T1 adds only "a replaced decision is refused" on those paths; T11 pins the Postgres image and proves a bot's digest bump passes; plan 06 T3 adds "required CI has never run". R054–R056 and R058 (pushes, the admin bypass, the transcript check, Renovate's other standing grants) are the overview's guard-tighten lane |
| F6 the experiment | T15 (fixes A–G and the review's keep-or-cut table) |
| F7 context blind spots | T4 (rules by kind of change, re-exports and `__all__`, two budget fixtures, the spec in Must read, long rules) |
| F8 impact binding | T5 (base, head and a content fingerprint; deletions and renames; frontend shared and routes) |
| F9 plan evidence | T10 (an evidence mode in the runner; zero collected never counts; durable baselines; honest groups; small-task handoffs) |
| F10 init and module growth | T0 (`rekha identities`, moved there by the fourth review's build order), T16 (the init sequence proven; one operation for a critical module), the overview's init sequence |
| F11 one workflow convention | T8 (the table, `new-workflow` on an existing feature), T9 (the gateway file, stated as file-level) |
| F12 build order | "Order, stages, lanes and hours" below; the overview |
| F13 owner decisions | "Owner-decision audit" below |
| F14 digest pinning | T11 (`[images]`, the adoption route, an end-to-end bot diff) |
| F15 small-task cost | T12 (the small-task path), T15 (tokens, seconds and tool calls on two repo sizes), "Better, not worse" |
| F16 more automation and metrics | v0.1, unchanged |

### Not taken, or taken in part

| The review said | What this plan does instead | Why |
|---|---|---|
| F2: no agent hand-maintains any generated form of a rule | `rules.json` and the facts Never block are rebuilt by `make rules`. The data-file `[[instance]]` and the three-line planted test stay hand-written by `add-check` | An instance's `message`, `fix` and `kind` are judgment the profile doesn't hold (review notes, checks T1–T3). The never fingerprint on the instance ties it to the profile, and the planted test proves the check works |
| F7: map rules to operations such as "sending a notification" or "changing authentication" | The map goes from **changed files** to rule ids (a dependency file, a `schemas.py`, a migration, an `adapters.py` or gateway file, the accounts module, a model) | A file is something a script can see. An operation it can't see is left to the reviewer, and the report says so |
| F7: ask the owner for a short wording of a long rule in the playback | A required reference line in v0; the playback question is OQ6 | It changes the interview, which is the owner's call |
| F11's table lists `adapters.py`, `tasks.py` and `handlers.py` beside the feature files | They stay one per module, as spec 04 and the built scaffolds have them; `endpoint`, `service`, `logic` and `workflow` are per feature | The built `new-job` and `new-adapter` scaffolds write the module's file; moving them is churn with no gain |
| F5: a guard integration task inside plan 08 | Referenced, not planned | Two agents are building it on `v0-03-checks` and `v0-05-skills`; a second plan for it would be a second truth |
| Section 7: drop `STAMP=1` to v0.1 | Taken: no `STAMP=1`. But `Last verified commit` stays in the plan file (R050), written by the agent from the line `plan-resume` prints | R050 approved the record; only the automatic write was overbuilt |
| F3: reconcile a finished outside operation after a crash | With an idempotency key: run again with the same key. Without one: the action goes to `needs_person` with `outcome_unknown` and is never retried until a person has reconciled it (the owner's row of 15 Dec says the same). An automatic look-up at the provider (`check=`) waits for v0.1 | A look-up is per provider; the two stated outcomes cover every case honestly |

## Owner-decision audit

The third review found nine places where the plans or the built code disagree with a decision. The review notes win.

| Decision | What disagreed | Fix | Task |
|---|---|---|---|
| R033 "every setup-decision fact" | "facts.md is cut to Merge, Ask first and Never" if a session reads more lines | Removed. The proof may shorten wording; cutting a fact goes to the owner | "Better, not worse" |
| R034 "push, merge, prompt-live, add-dep, prod-query and the rest" | `push.py` takes no `--decision`; the `task` skill says it needs none | Settled by R054: R034's row now reads "An agent may push its current task branch to the project's configured repository without a separate decision. The push is logged. Force-pushes, deletions, protected branches and skipped checks remain prohibited. Merge permissions are governed separately." The wrapper and the skill were right; `push.py` gains R054's three fixes in the guard-tighten lane. `prod-query` leaves the list too (R053, D6) | overview G1; T12, T14 |
| R042 "every decision names its modules" | Built `add-check`, `add-module`, `task` and `core/guard/README.md` still show `make decision NAME=…` alone | Every executable example, README, skill, error message and test gains `MODULES=` | T1 (guard), T12 (skills) |
| R043 "above every module it calls" | The sample puts `orders` beside `payments`, and the example flow has `orders` call `payments` | The sample's layer map becomes `[["reports"], ["orders"], ["payments"]]`; the refusal for peers stays and is tested with two peers | plan 07 T1, T13 |
| R046 "wiring tests required at High only" | T13 removed a boundary case and expected failure in both sample runs | High: expect the failure. Medium (the `mid-medium` fixture): `health` lists the gap. Low: unchanged | T13 |
| R049 "three tiers" | "Shrink to Must read only" | Removed. The three tiers stay; the proof may shorten the second and third | T15 |
| R050 "a fresh agent re-runs that baseline first" | "drop `plan-resume` and the evidence check" | Removed | T15 |
| PQ7 "QA agent and design reviewer to v0.1" | Plan 05 T6 renders all five reviewers at Medium and High; T2 here still edited the design reviewer | The design reviewer is not rendered in v0: out of `files.toml`, the level table, the facts file and the tests. The QA agent is not built. The `design` skill and the UI checks stay | T2, T12 |
| The CI backstop and the Renovate grant | No task | Built as R052 on `v0-03-checks`; see F5 above | — |

## R070 additions: ask-or-decide in facts, agent defaults, purpose and participation (owner, 17 Dec)

Owner, relayed by the outside reviewer on 17 Dec: "yeah tell claude to include all 3 in v0 and make sure its added to the plan and will be implemented … But only if Claude has agreed and come to a consensus with you, considering all my interaction with Claude and Claude's own research." We agreed on all three in the 16–17 Dec exchange (Ambig-SWE, CLARITI and Spec Kit's clarify step, under R068 and R069). They are built in v0, inside existing tasks; no new scope beyond them. TF is the try-fixes task (branch `v0-try-fixes`, R067–R069), which merges after T2.

| # | What | Task | Acceptance condition (a test) |
|---|---|---|---|
| 1a | The ask-or-decide answer (C3, R068) is a line in `docs/facts.md` › Decides, nowhere else that branches on answers | TF (after T2 merges) | Rendering with C3 = ask and C3 = decide differs only in `docs/facts.md` (T2's flip test lists C3 in FLIPS); facts stays within its 40-line / 4000-character caps at the worst case |
| 1b | AGENTS.md and the task skill point to facts › Decides and state the rule once: the spec answers → no question; turning stated behaviour into checkable criteria is not a question; a real gap that adds or changes behaviour follows C3 (ask, or decide and label); ask-first actions always ask | TF; T12 keeps it in its one pass | The task skill and AGENTS.md render byte-identical for both C3 values and contain the pointer; the skill's acceptance step no longer always demands confirmation; a sample task skill test finds the four cases in that order |
| 1c | Mandatory approvals are separate from every question limit: never defaulted, never inferred, never counted in the clarify cap of 5, never satisfied by a complete spec; authority is checked separately even when the spec answers the product question | TF (skill text), T10 (clarify step) | T10's clarify test with 5 delegable open points plus one ask-first action: under C3 = decide it records the 5 as agent defaults (row 2a) and asks only for the approval; under C3 = ask it puts the 5 in one clarification batch and still asks for the approval separately; in both, the approval is never written as an agent default. A task whose product question the spec answers but which needs an ask-first action still asks for the approval |
| 2a | A delegated default is recorded as current behaviour with its origin: in the module spec as "Current behaviour (agent default, YYYY-MM-DD, PR #n): …" and in the PR under "Picks made for you" | TF (spec format, PR template), T10 (clarify writes it) | Rendered spec template and PR template carry the format; T10's decide-mode test writes the line with date and PR and lists it in the PR body |
| 2b | An agent default is not a decision: it grants nothing and yields to any owner decision on the same point | TF (AGENTS wording), T1's guard reading unchanged | The guard and CI never read a spec line as a grant (a test: a spec line "agent default: may merge" changes no wrapper's answer); a decision with owner words on the same point makes `make context` show the decision and drop the default line |
| 2c | AGENTS.md's blanket "changed behaviour needs a decision" becomes: a decision record only for owner words, a grant, an ask-first item, or anything that contradicts or narrows an owner decision; otherwise a spec addition with its origin (consistent with R052 and R061) | TF; T12 keeps it | AGENTS.md text test; a sample PR changing only a spec line labelled "agent default" passes R052's CI check with no decision named, at every level |
| 3a | Each module spec (`docs/spec/<module>.md`) has one labelled `Purpose:` line (one sentence, or `Purpose: unknown`) in the same place in the render and in the `new-module` scaffold; the spec is its only home, and the module `AGENTS.md` points to it rather than holding a second editable copy | TF | Render and scaffold tests find exactly one `Purpose:` line, in the spec, in the same position; an unanswered purpose renders `unknown`, never boilerplate; the module `AGENTS.md` holds no `Purpose:` value of its own |
| 3b | The first flow's start is separate from participation: "Starts the first flow" (from the interview), "Takes part (confirmed)" only from interview answers that name the module or, once code exists, `make context`'s callers and workflows; word matches are "Possibly involved (unconfirmed)"; no module is declared outside the flow; being critical alone is not participation | TF (render), T4 (context) | Fixtures: "charge the card" with a `payments` module is at most a hint; "without charging payments" never confirms participation and never excludes; a critical module with no other evidence is not "Takes part"; no rendered text says a module is outside the first flow |
| 3c | `make context` reads the `Purpose:` label (not the first sentence) and shows code-derived links; a hint drops once callers or workflows show the real link | T4 | Context test on a module whose spec opens with boilerplate shows the labelled purpose; a hint plus a real caller shows only the confirmed link |
| 3d | Unknown purpose or participation is a clarify point only when it blocks choosing the module that owns the task | T10 | Clarify test: an unknown purpose on a module the task doesn't touch raises no question; on the owning module it is one of the at most 5 points |

## Order, stages, lanes and hours

At most four heavy agents at once. Hours are agent hours: build, then review by a different model.

| Task | What | Build · Review | Hours (build + review) | Stage |
|---|---|---|---|---|
| T0 | Contracts: the plans brought in, shared files pre-registered, the registry's and the rule state's shape; the shared rule rebuild, `ways_in()` and the repository identity, which stages 1 and 2 call | Opus · Fable | 9.5 + 2 | 1 |
| T1 | Decisions: tags, derived supersession, immutability | Opus · Fable | 3.5 + 1 | 2 |
| T7 | Flows: the later-action record, recovery, stalled-job retry | Opus · Fable | 9 + 2 | 2 |
| T9 | Rules: pending to active (default rules too), and rule tests at High | Opus · Fable | 8.5 + 2.5 | 2 |
| T11 | Auto memory off; Postgres by digest (its grant, R058, is the overview's G4) | Opus · Opus (second pass) | 3.5 + 1 | 2 |
| T2 | Facts: `docs/facts.md`, owned `CLAUDE.md`, instruction and product templates | Sonnet · Opus | 6.5 + 1.5 | 3 |
| T3 | Freshness: the rules check and the derived-parameter compare, render-fresh, references, registry additions | Opus · Opus (second pass) | 4.5 + 1.25 | 3 |
| T4 + T5 | `make context`: the module and feature views; `CHANGED=1`, the impact report (one lane, one review) | Opus · Fable | 11 + 2.5 | 3 |
| T6 | Cut: the reminder is the module `AGENTS.md` line (T12) | — | 0 | — |
| T8 | Flows: `make new-workflow`, three kinds, generated tests | Opus · Opus (second pass) | 4.5 + 1 | 3 |
| T10 | Feature plans: the file, the shape check, resume | Opus · Opus (second pass) | 5 + 1 | 3 |
| T16 | Growth: the init sequence with identities, a critical module added later | Opus · Fable | 2.5 + 1 | 3 |
| T12 | Skills, reviewers, AGENTS.md and templates, in one pass | Sonnet · Opus | 5.5 + 1.5 | 4 |
| T13 | Samples, golden files, layer 2 | Opus · Opus (second pass) | 3.5 + 1 | 5 |
| T17 | The six acceptance scenarios | Opus · Fable | 5.5 + 1.25 | 5 |
| T15 | The proof: build, run, record, keep or simplify | Opus · Fable | 8.5 + 2, and 3.5 to run | 5 (build), 6 (run) |
| T14 | Spec additions, decision rows, overview | Sonnet · Fable | 3 + 0.5 | 2 (draft), 6 (final) |

**Total: about 120.5 agent hours** (94 build, 23 review, 3.5 to run the proof). The fourth review's fixes add 6: activation of default rules, `require_all` and new ways in at High (2.5); the derived-parameter compare (1); the later action's unknown outcome and the organisation in its key (1); the scenario fixture and the planted fingerprint (0.5); the proof's fixture and its inconclusive rule (0.5); a wider review of T0 (0.5). Its build-order corrections only move work: the shared rule rebuild (1.5, from T3), `ways_in()` (1, from T4) and `rekha identities` (1, from T16) are now T0's. Before the fourth review it was about 114.5, up from about 73.5: the third review adds the contract stage (7.5), the rule lifecycle (4), the later-action corrections (3), context and impact corrections (4.5), plan evidence (1), growth operations (4.5), the scenarios (6.25), the experiment's fixes (3.5) and smaller items (7). Health's share is now inside plan 06's own tasks.

**Stages** (the third review's order, with plan 09 placed; the overview has the same table for every plan):

| Stage | Work | Lanes at once |
|---|---|---|
| 0 | **Done (15 Dec).** The checks integration with R052 and the skills with the R034 flow are merged to `main` | — |
| 1 | **T0,** which now also builds the shared rule rebuild (`make rules`), `ways_in()` and the repository identity, because T9 and the guard-tighten lane's G1 call them. Plan 07 T1–T2's harness (profiles, tree compare), the `run_sample` step registry and the `evals.yml` file. **Plan 09 T1** (today's production reader off, R057: its own small PR, straight to `main`). **The guard-tighten lane** G1–G4 (the overview has its tasks; G1 takes the repository's shape from T0's contract, and G4 doesn't wait for G2's live check). Nothing else starts until T0 is merged | 4 |
| 2 | T1 ∥ T7 ∥ T9 ∥ T11; then plan 06 T1 and plan 09 T2–T3 take the freed lanes. T14's first draft. (T9 needs only T0: the rebuild and `ways_in()` are there) | 4 |
| 3 | T2 → T3 (lane A) ∥ T4 → T5 (lane B) ∥ T8 then T16 (lane C) ∥ T10 then plan 06 T2–T5 (lane D). Plan 09 T4–T8 follow as lanes free | 4 |
| 4 | T12; plan 05 T7–T8 (init and health skills); plan 06 T6; plan 09 T9–T11 | 4 |
| 5 | Plan 07 T3–T6; T13; T17 (it needs T1–T13 and T16, not T14 or T15); T15's build (`evals.yml` has been there since stage 1); plan 09 T12. Golden trees regenerated once, here | 4 |
| 6 | T15 run and record; approved simplifications; the affected tests again; T14's final pass; the PRs | 2 |
| 7 | Plan 07 T7, the acceptance run | 1 |

**Shared files have one owner.** `Makefile.j2`, `pack.toml`, the three `files.toml`, `verify_steps.toml.j2`, `core/api.py.j2`, `core/levels.toml`, `core/profile.schema.json`, `core/interview.toml`, `settings.json.j2`, `tests/pack/test_makefile.py` and `tests/samples/run_sample.py`'s step list are edited only by the integration owner (the T0 builder, kept for the whole plan). T0 registers every target, file entry and verify step this plan and plan 09 need, before any lane starts. A target whose script isn't built yet prints "not built yet (plan 08 T<n>)" and exits 2; plan 07's `stubs` step proves none is left at the end. A lane that needs a change to a shared file after T0 asks the integration owner, who makes it on the integration branch; lanes rebase. "Each lane appends and keeps both sides" is gone: several of these edits change existing lines.

**If time runs short inside this plan,** these wait for v0.1, in this order: the "Potentially affected" block of `CHANGED=1` (changed files, Must read, removed public functions, direct callers, tests and the verify level stay); the rules-by-kind block of the module view; the `Boundary` case (this one needs the owner's yes, since R050 names it). T0, T1–T3, T7's record, T9's lifecycle, T15 and T17 never wait.

## How a task is tested here

As in plans 02 and 03: a static test under `tests/` (render a fixture profile, assert files and text), then tests inside the rendered tree, run with `-m sample`. Fixture profiles: `min-low`, `mid-medium`, `full-high`, `worst-case` (five long nevers, one of 4,500 characters, eight ask-first items). `tools/context.py`, `tools/plan.py`, `tools/decision.py` and `tools/rules.py` are also tested as plain scripts against small hand-built trees under `tests/fixtures/context/`.

A planted negative that needs an existing file changed (a profile that no longer matches its manifest, a tracked document citing a missing rule) runs against an **isolated copy** of the tree, never the working tree: `harness.in_copy()` copies the tracked files to a temporary folder, applies the change there and runs the checker with that root. `harness.plant()` keeps refusing to overwrite a file in the working tree.

---

## File structure

```
core/templates/tools/{decision.py,context.py,plan.py,rules.py,change.py}   owned, stdlib only
core/templates/docs/facts.md.j2                                   owned, at most 40 lines
core/templates/docs/{decisions/README.md.j2,decisions/0001-initial-setup.md.j2,plans/README.md.j2}
core/rekha/{render.py,manifest.py,rules.py,profile.py,cli.py}     `role`; `profile_sha256`; `activated`; `rekha identities`
core/guard/{decisions.py,config.py,ci.py,wrappers/_common.py}     superseded grants; merged decisions never change
packs/django-react/templates/tools/context_stack.py               what the stack knows: imports, public API, routes, jobs, events, tests
packs/django-react/templates/tools/context_kinds.toml             kinds of change and the rules that go with them
packs/django-react/templates/tools/scaffold/{new_workflow.py,new_module.py,shapes/workflow/*}
packs/django-react/templates/backend/modules/core/{later.py,models.py,tasks.py,apps.py,jobs.py,migrations/0001_initial.py,management/commands/later_actions.py}
packs/django-react/templates/backend/conftest.py                  `run_job`, beside `client_as`
packs/django-react/templates/tools/checks/{doc_fresh.py,rule_test.py,registry.py,dep_lock.py,run.py}
packs/django-react/templates/tools/verify.py                      the evidence mode; `dirty` in the log
packs/django-react/templates/backend/tests/rules/harness.py       `wired`, `in_copy`
packs/django-react/templates/backend/modules/{core,accounts,ai,_module}/AGENTS.md*   the context line (R046's reminder)
packs/django-react/templates/{Makefile.j2,CLAUDE.md,AGENTS.md.j2,docker-compose.yml.j2,renovate.json.j2}
adapters/claude/templates/.claude/{settings.json.j2,skills/*/SKILL.md.j2,agents/*.md.j2}
evals/probes/plan08/{grow.py,decisions.toml,fixture/,tasks/,hidden/,grade.py,run.py}
tests/{core,pack,checks,skills,render,samples,probes,scenarios}/test_*.py
```

---

### Task 0: Contracts: the plans brought in, shared files pre-registered, the registry's shape

**Build:** Opus (the integration owner) · **Review:** Fable (reads every contract in the overview against what was registered; anything a later task would have to change is a finding)

**Why first:** health, the samples, the context command and the skills all read the same few formats. Freezing them once, with tests, is what lets four lanes run without rework.

**Files:**
- Create: the branch `v0-08-facts-context` from `main` (stage 0's two merges are in); `docs/plans/v0/` copied in from `v0-build` (plans 00–09 and `review-notes.md`: `main` has no `docs/plans/` today); `core/templates/tools/rules.py` (the shared rebuild, below), `packs/django-react/templates/tools/context_stack.py` (`ways_in` only; T4 adds the rest)
- Modify: `core/rekha/cli.py` (`rekha identities`), `packs/django-react/templates/Makefile.j2`, `packs/django-react/pack.toml` (`[commands]`, a new `[images]` table), `core/files.toml`, `packs/django-react/files.toml`, `adapters/claude/files.toml`, `packs/django-react/templates/tools/verify_steps.toml.j2`, `core/profile.schema.json`, `core/rekha/{profile.py,rules.py,render.py,manifest.py}`, `packs/django-react/templates/tools/checks/{rules.json.j2,checklib.py,run.py}`, `packs/django-react/templates/tools/verify.py` (the log's `dirty` field)
- Test: `tests/pack/test_makefile.py`, `tests/core/test_rules.py`, `tests/core/test_manifest.py`, `tests/checks/test_backend_rules.py`, `tests/core/test_rules_script.py`, `tests/pack/test_context_stack.py`, `tests/core/test_cli.py`

**Interfaces (the overview carries the same list; this task makes it true):**
- **Three shared pieces are built here, not later** (the fourth review's build order), because a task in stage 1 or 2 calls each:
  - **The shared rule rebuild.** `tools/rules.py` with `fingerprint(never)`, `top_nevers(rules, n=5)` and `sync` (`make rules`), as T3 describes them: T9's activation, in stage 2, ends by running it. `sync` rebuilds the never rows of `rules.json` now, and the `## Never` block of `docs/facts.md` once T2 has made that file (a missing facts file is skipped, and the output says so). T3 keeps `check`, the instances' `profile` key, the derived-parameter compare, the registry test and the two new `doc-fresh` kinds.
  - **`context_stack.ways_in(root, module) -> list[str]`,** the one resolver for entry-point names (the names are T4's: `endpoint:…`, `job:…`, `later:…`): T9's `rule-test` and `run_job` call it. T4 adds the rest of `context_stack.py` to the same file.
  - **The repository identity, split with the guard-tighten lane's G1.** G1 owns the guard's side: `identities.repository` in the profile's schema and `repository` in `tools/guard/config.toml`, which `push.py` reads (already on that lane's branch; this task takes it from `main` and edits neither file). This task builds the command that writes the identities: `rekha identities --profile .rekha/profile.json --owner-login L --owner-id N --agent-login A --repository <host>/<owner>/<name>`, which writes those four fields and nothing else (SQ18). G1 refuses a push with no `repository` and names this command, so the two must both exist in stage 1; the owner's id is what G3's approval check reads from the base branch. T16 keeps the proof that it lands in the right place in the init sequence.
- **Make targets.** Unconditional: `context`, `plan`, `plan-resume`, `plan-done`, `new-workflow`, `rules`, `rule-activate`. With jobs on: `later`. Plan 09's: `prod-reader`, `prod-reader-setup`, `prod-reader-check`, `prod-views` (rendered unless the production choice is `none`). Each is in the Makefile's `.PHONY` line, in `[commands]`, in AGENTS.md's command list (T12) and in `tests/pack/test_makefile.py`'s expected sets (`BASE`, `OPTIONAL`).
- **`tools/checks/rules.json`** (the resolved rule list) becomes: `[{"id","slug","text","source":"default|never","state":"active|pending|prose-only","capabilities":[…],"waiting":[…],"fingerprint":"…"}]`. `text` is the rule's text exactly as the profile or `core/rules.toml` has it. `waiting` lists the targets the rule still waits for (below). `fingerprint` is set for nevers only (T3).
- **A rule's state has one home: the profile.** `.rekha/profile.json` gains `"activated": [{"rule": "R-NEVER-3", "target": "orders", "decision": "0163"}]`. A target is the value the capability's `pending` text names: the module for `rule-test`, the `module.Model` for `immutable-record`, each model for `scoped-data` (`core/capabilities.toml` gains `target = "module"`, `"table"`, `"models"` on those three). `resolve_rules` treats a target with an `activated` row as written, so a re-render gives the same state. A rule is `active` when it has no waiting target or at least one activated one; the check runner (`run.py`'s `active()`) skips only the instances whose target is still in `waiting`.
- **`.rekha/manifest.json`** gains `"profile_sha256"` (T3 says what it covers). `files.toml` entries may carry `role` (T2); `FILE_KEYS` and `TREE_KEYS` accept it.
- **`.rekha/logs/verify.jsonl`** gains `"dirty": true|false`: whether the tree had uncommitted changes when the run started or ended. Plan 06 reads it.
- **Id grammars, one each.** A rule id is `registry.py`'s `HEADING` grammar (`R-[A-Z0-9]+(?:-[A-Z0-9]+)*`), exported as `registry.RULE_ID`. A decision id is the guard's `[0-9]{4,}` (ids above 9999 are valid). Every parser in this plan imports one of the two.
- **`[images]` in `pack.toml`**: `postgres = "postgres:17.<minor>@sha256:<digest>"`. `[versions]` stays exact numeric pins, so `test_pack_versions_are_exact_pins` and the registry map in `tests/pack/test_versions.py` are untouched.
- **Render context** gains `top_nevers` (T3) and `images`.

- [ ] **Step 1: Write the failing tests**

```python
def test_plans_and_review_notes_are_on_the_integration_branch(): ...     # docs/plans/v0/00..09 and review-notes.md exist
def test_targets_are_exactly_the_spec_list(rendered): ...                # the new BASE and OPTIONAL sets, per profile
def test_pack_commands_cover_every_target(pack): ...
def test_an_unbuilt_target_says_so_and_exits_2(): ...
def test_rules_json_carries_text_source_waiting_and_fingerprint(profile): ...
def test_rule_text_in_rules_json_is_the_profiles_word_for_word(): ...
def test_an_activated_target_is_not_pending_after_a_render(): ...        # profile.activated -> state active, waiting empty
def test_one_of_two_targets_activated_runs_only_that_instance(): ...     # B5 names two tables; one is written
def test_profile_schema_accepts_activated_and_refuses_an_unknown_rule_or_target(): ...
def test_rule_and_decision_id_grammars_are_shared(): ...                 # R-A11Y, R-NEVER-12, 10000-something.md
def test_verify_log_says_whether_the_tree_was_dirty(git_repo): ...
def test_images_table_is_separate_from_versions(pack): ...
def test_make_rules_rebuilds_the_never_rows_and_skips_a_missing_facts_file(): ...   # the shared rebuild, ahead of T9
def test_ways_in_names_a_route_a_job_and_a_later_action(): ...           # the resolver alone; T4 adds the rest of the file
def test_identities_writes_the_four_fields_and_nothing_else(): ...
def test_the_repository_reaches_the_guards_config(profile): ...          # with G1 merged: rendered as `repository`; empty without a remote
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** The checks' own tests that hand-edit `rules.json` (`activate()` in `tests/checks/test_backend_rules.py`) switch to writing the `activated` row and re-rendering; say so in the PR.
- [ ] **Step 4: Run, expect PASS** (`make verify`, and `-m sample` for `full-high` and `min-low`).
- [ ] **Step 5: Review, commit.** `git commit -m "Contracts for plans 08 and 09: targets, the rule list's shape, a rule's state in the profile, make rules, ways_in, identities"`

---

### Task 1: Decisions: tags, derived supersession, immutability (R041, R042)

**Build:** Opus · **Review:** Fable (can any path show a replaced decision as current, or change a merged one?)

**Files:**
- Modify: `core/templates/tools/decision.py`, `core/templates/docs/decisions/README.md.j2`, `core/templates/docs/decisions/0001-initial-setup.md.j2`, `packs/django-react/templates/docs/decisions/0002-renovate-action-pins.md.j2`, `packs/django-react/templates/architecture/layers.toml.j2` (a comment for the optional `[renamed]` table), `core/templates/tools/guard/config.toml.j2` and `core/guard/config.py` (the immutable decisions, below), `core/guard/decisions.py`, `core/guard/ci.py`, `core/guard/wrappers/_common.py` (`require_decision`, which the wrappers call), `core/guard/README.md` (its `make decision` example)
- Test: `tests/core/test_decision.py`, `core/guard/tests/test_wrappers.py`, `core/guard/tests/test_path_rules.py`, `core/guard/tests/test_ci.py`, `core/guard/tests/test_spoken_approvals.py` (all exist; `core/guard/tests/test_config.py` does not, and isn't made)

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
- `decision.py`: `read(path) -> Decision(id, title, date, modules, features, rules, supersedes, words, changed)`; `load_all(root) -> list[Decision]`; `status(decisions) -> dict[str, str]` (`"current"`, `"replaced by 0147"`, or `"replaced by 0147, 0160"`); `problems(root, *, fast: bool) -> list[Problem]`. Ids are read with the shared grammar, so `10000` works.
- `decision.py check` (the existing `decisions` verify step; it keeps its duplicate-id check, and T0 made it run in fast mode when `docs/decisions/**` changed) fails, in section 05's message shape under R-MAP, when:
  - a required line is missing, or `repo` is mixed with a module name;
  - `Supersedes` names a missing id, itself or a higher id;
  - *(verify level only)* a current decision names a module that doesn't exist and has no `[renamed]` entry in `layers.toml`. A feature folder that doesn't exist yet is not a failure: `make context` prints it with "(no folder yet)". A replaced decision is not checked.
- **Merged decisions never change,** through the guard's existing committed-only path rule: `config.toml.j2`'s `[immutable]` table gains `decisions = ["docs/decisions/[0-9]*.md"]` (a plain key, not an `[[immutable.never]]` item: those are the owner's nevers, the shape `add-check` relies on), and `config.py` turns it into a `PathRule("R-MAP", …, committed_only=True)` when R-MAP is in force. Fix line: "restore it (`git checkout origin/main -- <path>`) and write a new decision with `SUPERSEDES=<id>`".
- **A replaced decision is not a grant, anywhere.** `guard.decisions.replaced(root) -> dict[str, str]` reads the `- Supersedes:` lines (stdlib, inside the guard, which imports nothing from `tools/`). It is consulted in three places: the hook's grants (a decision on the branch that another decision on the branch replaces), `_common.require_decision` (the wrappers), and `ci.py` (its existing decision matching, and R052's `check_ask` and Renovate standing grant, as built on `v0-03-checks`: read them before starting). Each refuses with: "decision 0007 was replaced by 0012. Fix: cite 0012, or ask the owner."
- **Seeded decisions carry the tags too.** `0001-initial-setup.md` and every standing grant the render seeds (R052's `0002-renovate-action-pins.md`, and the ones the guard-tighten lane's G4 adds) have `- Modules: repo`; G4 writes its files with the line from the start, and this task adds it to `0002`.
- Every guard fix line and every guard doc that says `make decision NAME=` alone now says `make decision NAME=<short-name> MODULES=repo` (`FIX_SPOKEN`, `FIX_GRANT`, `ci.py`'s `FIX_DECISION` and `FIX_DECISION_FOR`, the decisions README, `core/guard/README.md`).
- **`push.py` takes no decision, and that is now the rule** (R054). Its three fixes (the current branch only, every push URL checked, no tags or submodules) are the guard-tighten lane's G1, not this task. This task only makes sure no fix line or README still says a push needs a go-ahead.

- [ ] **Step 1: Write the failing tests**

```python
def test_new_decision_writes_the_tag_lines_in_order(tmp_path): ...   # the eight lines above; optional lines absent when not given
def test_new_refuses_without_modules_and_prints_the_valid_names(): ...   # exit 2; stderr lists layers.toml names and `repo`
def test_repo_cannot_be_mixed_with_a_module_name(): ...
def test_status_is_derived_and_the_old_file_is_untouched():
    assert status(load_all(root)) == {"0098": "replaced by 0147", "0147": "current"}
    assert sha(root / "docs/decisions/0098-refund-half.md") == before
def test_a_chain_and_a_double_supersession(): ...
def test_supersedes_must_name_an_older_existing_decision(): ...      # missing id, itself, a higher id
def test_ids_above_9999_are_read_everywhere(): ...                   # decision.py, the guard, the reference check
def test_a_merged_decision_cannot_change(git_repo): ...              # the hook blocks an Edit; ci.py fails a one-byte diff (R-MAP)
def test_an_unmerged_decision_can_still_be_edited(git_repo): ...
def test_unknown_module_fails_only_at_verify_level(): ...
def test_every_seeded_decision_is_tagged_repo(): ...                 # 0001 and each standing grant the render seeds (R052, G4)
def test_formatters_skip_decision_files(): ...
@pytest.mark.parametrize("door", ["hook-grant", "wrapper", "ci-decision", "ci-ask", "ci-standing-grant"])
def test_replaced_decision_is_not_a_grant(door): ...                 # each names the newer decision
def test_no_guard_message_or_readme_shows_make_decision_without_modules(): ...
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/core/test_decision.py core/guard/tests/ -q`
- [ ] **Step 3: Implement.** The existing `test_first_id_is_0001_and_file_matches_section_13` changes its expected lines; say so in the PR.
- [ ] **Step 4: Run, expect PASS.** Also the guard's planted tests that write scratch decisions: add the `Modules` line where they build one.
- [ ] **Step 5: Review, commit.** `git commit -m "Decisions: tags, derived supersession, merged files never change (R041, R042)"`

---

### Task 2: Facts: `docs/facts.md`, owned `CLAUDE.md`, instruction and product templates (R033)

**R070:** R070 1a lands in facts after this task merges (TF adds the C3 line); keep the Decides section with room for it.

**Build:** Sonnet · **Review:** Opus (flips each answer by hand in a scratch render and diffs the tree)

**Files:**
- Create: `core/templates/docs/facts.md.j2`
- Modify: `core/files.toml`, `packs/django-react/files.toml`, `adapters/claude/files.toml` (`role` on every seeded entry; root `CLAUDE.md` becomes `owned`; the `design-reviewer` entry is removed, PQ7), `core/levels.toml` (the reviewer table loses the design reviewer for v0; `qa_agent = "off"` at every level in v0), `packs/django-react/templates/CLAUDE.md`, `packs/django-react/templates/AGENTS.md.j2`, and the templates that hold profile-derived lines: `skills/{task,design,report,add-migration,add-module}/SKILL.md.j2`, `agents/{spec,safety,migration,security}-reviewer.md.j2`, `agents/_common.j2`
- Test: `tests/core/test_facts.py`, `tests/render/test_instruction_templates.py`, `tests/pack/test_agents_md.py`, `tests/skills/test_task_flow.py`, `tests/skills/test_review_agents.py`

**Interfaces:**
- `docs/facts.md` (owned, at most 40 lines and 4,000 characters). First line: "Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render." Ten headings, in this order, each a stable anchor: `## Product` (the name and a pointer to `docs/product.md`), `## Decides` (C1, D1; and OQ8's one line on what wins when instructions disagree), `## Merge` (C2, with the exact wrapper command when an agent may), `## Stage` (S1 and what "switched on" means), `## Level` (strictness and the critical modules), `## Ask first`, `## Reviewers` (who runs when, at this level), `## Limits` (question budget, CI rounds, PR size, screenshot widths and order), `## Production data` (the choice, in one or two lines; plan 09 sets the words), `## Never` (the top five rules with ids, and a pointer to `docs/rules.md`).
- **The `## Never` block is built by one function** (`top_nevers`, T3) and holds each rule's text word for word. A rule longer than 300 characters is not shortened: its line reads "`R-NEVER-4`: a long rule. Read it whole: `docs/rules.md#r-never-4` (required)" (OQ6). That keeps the caps true for any profile.
- Root `CLAUDE.md` (owned): exactly `@AGENTS.md` and `@docs/facts.md`. Every other `CLAUDE.md` (one per module) stays exactly `@AGENTS.md`. AGENTS.md keeps one plain line for other agents: "Who decides, who merges, ask-first and the never list: `docs/facts.md`. Read it first."
- Every seeded entry in a `files.toml` carries `role = "instruction"` or `role = "product"`.
  - **Instruction** (AGENTS.md files, skills, review agents, the issue and PR templates, doc headers): may read only `flags`, `product_name`, `created`, `answers.A1`, `modules.layers`, `modules.first`, `modules.first_feature`, and `role_tools`. Anything else fails the template lint.
  - The review agents' `description:` lines say "Run it when `docs/facts.md` › Reviewers says". `safety-reviewer` and `security-reviewer` lose their `strictness` and `modules.critical` branches the same way.
  - **Which reviewers exist still follows the answers** (a `when` in `files.toml`). So the tests are split: file presence is tested per profile; byte equality is tested only on files both renders have.
  - **Product** (documents and code seeded from answers: `docs/rules.md`, `docs/product.md`, `docs/design.md`, `0001-initial-setup.md`, the roles and screens code): may read the profile, and each has a consistency test instead: `rules.md` ids and texts equal `tools/checks/rules.json` (which now carries the text, T0); `product.md` holds A1 word for word on a fresh render; `0001` quotes each never.
- **PQ7, in the rendered repo:** no `design-reviewer` agent file, no row for it under `## Reviewers`, no mention in the `task` skill; no QA agent file and no `qa_agent` role in `.rekha/roles.toml`. The `design` skill, the UI checks and `docs/design.md` stay. The template file stays in the plugin, unlisted, for v0.1.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high", "worst-case"])
def test_facts_md_has_the_ten_headings_in_order_and_fits_40_lines_and_4000_characters(profile): ...
def test_a_rule_over_300_characters_is_a_required_reference_never_a_shortened_text(): ...
def test_root_claude_md_is_owned_and_imports_both():
    assert rendered("CLAUDE.md") == "@AGENTS.md\n@docs/facts.md\n" and manifest["CLAUDE.md"]["kind"] == "owned"
def test_every_other_claude_md_is_exactly_the_agents_import(): ...
def test_agents_md_points_to_facts_once_and_has_no_decides_or_never_block(): ...
def test_always_loaded_files_fit_140_lines(profile): assert lines("AGENTS.md") < 100 and lines("AGENTS.md") + lines("docs/facts.md") <= 140
def test_every_seeded_entry_declares_its_role(): ...
def test_instruction_templates_read_only_the_allowed_names(): ...   # Jinja AST; the failure names the template, the line and the name
@pytest.mark.parametrize("qid", NON_CAPABILITY_ANSWERS)
def test_flipping_an_answer_changes_no_instruction_file_that_both_renders_have(qid): ...
def test_which_reviewers_exist_follows_the_answers(): ...            # presence only, per profile
def test_flipping_c2_changes_facts_and_owned_files_only(): ...
def test_product_documents_agree_with_the_profile_on_a_fresh_render(): ...
def test_task_skill_points_to_facts_for_merge_budget_rounds_and_reviewers(): ...   # replaces test_task_skill_reviewer_table_matches_the_level
@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_no_design_reviewer_and_no_qa_agent_are_rendered_in_v0(profile): ...   # no file, no facts row, no role, no skill line
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Three citations need new words: `R-APPEND` in `add-migration` and `migration-reviewer` (absent without B5) becomes "the append-only rule in `docs/rules.md`, if this repo has one". Plan 05's tests that expect five reviewers (`ALL_FIVE`) change their expectation to four; say so in the PR.
- [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Facts: one owned file for setup facts; instruction templates hold none (R033)"`

---

### Task 3: Freshness: `make rules`, render-fresh, references, registry additions (R033 checks 2–4)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/templates/tools/change.py` (the change fingerprint, shared with T5)
- Modify: `core/templates/tools/rules.py` (T0 made it with `sync`, `fingerprint` and `top_nevers`; this task adds `check`, the facts block's half of `sync` and the derived-parameter compare; T9 adds `activate`), `core/capabilities.toml` (`derived`, below), `core/rekha/manifest.py`, `core/rekha/render.py`, `core/rekha/rules.py` (loads `top_nevers` from the template file, so the plugin and the repo run the same code), `packs/django-react/templates/tools/checks/{doc_fresh.py,registry.py}`, `packs/django-react/checks/doc_fresh.toml.j2`, every `packs/django-react/checks/*.toml.j2` that writes a never's instance (the `profile` key, below), `packs/django-react/templates/backend/tests/rules/{test_registry.py,harness.py}`, `core/rules.toml` (R-MAP's text)
- Test: `tests/core/test_manifest.py`, `tests/core/test_rules_script.py`, `tests/checks/test_backend_rules.py`

**Interfaces:**
- **One ordering.** `top_nevers(rules, n=5)`: the owner's nevers first, in id order; then Rekha's defaults in table order, to fill up to `n`. It lives once, in `tools/rules.py`; the renderer imports that file. `docs/facts.md` and anything else that shows "the top five" call it. (Today the registry starts with R-SECRETS, R-GIT, R-MERGE, R-TESTS, R-GEN, so "the first five of `rules.json`" would be the wrong five.)
- **The never fingerprint.** `fingerprint(never)` = the SHA-256 of the never's `id`, `text`, `capability`, `params` and `reason` as canonical JSON. `rules.json` carries it (T0), and every `[[instance]]` a data file holds for a never carries `profile = "<fingerprint>"`. The registry test fails when the three differ: "R-NEVER-2's parameters changed in the profile, and `tools/checks/banned_api.toml` still has the old ones. Fix: update the instance, then set its `profile` to what `make rules` prints." Plainly: this proves the instance was looked at since the profile last changed, not that its keys are right; the planted test proves the check works.
- **What can be derived is compared, not only fingerprinted** (the fourth review). Each capability in `core/capabilities.toml` names its `derived` keys: the instance keys whose value follows from the never's `params` alone (the pattern and allowed paths of `banned-api`, the modules of `boundary`, the model of `immutable-record`, the models of `scoped-data`, the globs of `immutable-path` and `generated-path`, the paths of `ask-gate`, the module of `rule-test`). The registry test fails when a derived key differs from the profile, **whatever the `profile` line says**: "R-NEVER-2: `tools/checks/banned_api.toml` has pattern `legacy_pay\.` and the profile has `pay_sdk\.`. Fix: set the instance's keys from the profile; `make rules` prints them." A hook rule's entry in `tools/guard/config.toml` is compared the same way. So updating the fingerprint by hand and leaving the old parameter in is caught. Keys a person writes (the message, the fix) stay under the fingerprint alone.
- **`make rules`** (`tools/rules.py sync`; stdlib, works without the plugin) rebuilds, from `.rekha/profile.json`: the never rows of `tools/checks/rules.json` (text, state, waiting, fingerprint; default rows are left as the render wrote them), and the `## Never` block of `docs/facts.md`. It writes the two files, updates their hashes in `.rekha/manifest.json` **without** a `decision` key, and prints what changed and each new fingerprint. Because the bytes are what a render of the same profile writes (a test pins it), a later render sees neither drift nor a decided edit, and stays free to rewrite the file when another answer changes. `tools/rules.py check` (a `rules` verify step, fast when the profile, `rules.json` or `docs/facts.md` changed) fails when `make rules` would change anything.
- `.rekha/manifest.json`'s `"profile_sha256"`: the SHA-256 of the profile as canonical JSON (sorted keys, no spaces, UTF-8) **without `nevers`, `activated` and `modules`**. The fingerprints and `make rules` cover the first two; `modules` is the init-time seed (the live map is `architecture/layers.toml`). `identities` stay in the hash (CODEOWNERS renders them). A test proves the split is right instead of trusting it: flipping any profile key that changes an owned file must change the hash.
- `doc_fresh.toml`'s `[[instance]]` gains a `kind` key: `agents` (today's checks, the default, so existing files keep working), `render-fresh` and `references`. `doc_fresh.py` dispatches on it explicitly: each kind has its own `validate`, its own targets, its own check and its own `planted` (today `check()` applies the AGENTS.md rules and reads `days` on every instance). Each instance plants to its own path, and a failure is reported against that instance alone.
  - `render-fresh`: fails when `.rekha/profile.json` no longer matches the manifest's hash. Fix: `rekha render --profile .rekha/profile.json`.
  - `references`: in the **active product documents** only (`AGENTS.md` files, `docs/facts.md`, `docs/rules.md`, `docs/spec/**`, `docs/plans/active/**`, `.claude/skills/**` and `.claude/agents/**` that the manifest doesn't mark vendored), outside fenced code:
    - every rule id (the shared grammar; the family names `R-NEVER` and `R-NEVER-n` are allowed) is in `tools/checks/rules.json`;
    - every decision id has its file. An id is read only from the canonical forms: `decision NNNN`, `decisions NNNN, NNNN`, `Addition (NNNN)`, `Addition (<date>, NNNN)`, a `docs/decisions/NNNN-` path, and the `Supersedes:` lines;
    - every `docs/facts.md#anchor` exists, and AGENTS.md names `docs/facts.md`.
  - History and research are never read (`docs/decisions/`, `docs/plans/done/`, `docs/handoffs/`, `docs/research/`), and neither is any other Markdown.
- R-MAP's text becomes: "AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists."
- Registry test additions: the `## Never` block of `docs/facts.md` equals `top_nevers()` of `rules.json`; an entry's text in `docs/rules.md` equals `rules.json`'s `text`; the fingerprints agree.
- **Planted negatives run in a copy.** `harness.in_copy()` (see "How a task is tested here") is added here and used for `render-fresh` and `references`.

- [ ] **Step 1: Write the failing tests**

```python
def test_top_nevers_puts_the_owners_first_then_defaults(): ...
def test_the_renderer_and_the_repo_script_share_one_top_nevers(): ...    # the same file is imported; no second copy
def test_changing_a_nevers_parameter_without_updating_its_instance_fails(): ...   # the pattern of a banned-api never
def test_fingerprint_covers_id_text_capability_params_and_reason(): ...
def test_a_new_fingerprint_with_the_old_parameter_left_in_fails_on_the_derived_compare(): ...   # the profile line is right; the pattern is not
def test_every_capability_names_its_derived_keys(): ...                  # none is missing from core/capabilities.toml
def test_a_hook_rules_config_entry_is_compared_with_the_profile(): ...   # immutable-path, generated-path, ask-gate
def test_hand_written_keys_are_left_to_the_fingerprint(): ...            # a reworded message with a current fingerprint passes
def test_make_rules_rebuilds_rules_json_and_the_never_block_from_the_profile(): ...
def test_make_rules_output_is_what_a_render_writes(): ...                # byte for byte; so no drift
def test_a_later_merge_policy_change_still_updates_facts_after_make_rules(): ...   # add a never, make rules, flip C2, render: facts has both
def test_rules_check_fails_when_make_rules_would_change_something(): ...
def test_manifest_records_the_profile_hash_without_nevers_activated_and_modules(): ...
def test_every_profile_key_an_owned_file_reads_is_in_the_hash(): ...     # flip each key; an owned file changed => the hash changed
def test_profile_edit_without_a_rerender_fails_render_fresh(): ...
def test_adding_a_never_does_not_trip_render_fresh(): ...
def test_dangling_rule_id_fails_naming_file_and_line(): ...
def test_dangling_decision_id_fails(): ...
def test_years_code_fences_and_vendored_files_are_not_references(): ...
def test_history_files_are_not_checked_for_references(): ...
def test_family_names_and_hyphenated_ids_are_read_right(): ...           # "R-NEVER-<n>", R-A11Y, R-NEVER-12
def test_missing_facts_anchor_fails(): ...
def test_never_block_must_match_top_nevers(): ...
def test_rules_md_text_must_match_rules_json(): ...
def test_existing_doc_fresh_files_without_kind_still_work(): ...
def test_each_doc_fresh_kind_validates_and_reports_on_its_own(): ...     # a render-fresh instance needs no `days`; failures name one instance
@pytest.mark.sample
@pytest.mark.parametrize("kind", ["agents", "render-fresh", "references"])
def test_planted_doc_fresh_kinds_are_caught_in_a_copy(kind): ...         # the working tree is untouched
def test_plant_still_refuses_to_overwrite_a_working_file(): ...
def test_fresh_renders_cite_only_rules_they_have(profile): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS** (static and `-m sample`).
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: make rules rebuilds the derived views; render-fresh; references exist (R033)"`

---

### Task 4: `make context`: module and feature views, three tiers, the budget (R049)

**R070:** R070 3b–3c are this task's: the labelled `Purpose:` line, and participation from callers and workflows with hints dropped (see "R070 additions").

**Build:** Opus · **Review:** Fable (reads ten real outputs; marks every line that isn't worth its tokens)

**Files:**
- Modify: `packs/django-react/templates/tools/context_stack.py` (T0 made it with `ways_in`; this task adds the rest)
- Create: `core/templates/tools/context.py`, `packs/django-react/templates/tools/context_kinds.toml`, `tests/fixtures/context/{small,grown,huge,heavy-must-read}/`, golden outputs `tests/fixtures/context/*.txt`
- Test: `tests/core/test_context.py`, `tests/pack/test_context_stack.py`

**Interfaces:**
- Calls, each narrower than the last:

  | Call | Prints |
  |---|---|
  | `make context` | The module list, for a task that doesn't yet know its module (below) |
  | `make context MODULE=orders` | The module view |
  | `make context MODULE=orders FEATURE=cancel_order` | The same, with that feature's decisions in full and first, and its own contracts |
  | `make context CHANGED=1` | The impact report (T5) |
  | `… ALL=1` | No budget. Replaced decisions are still listed by id and path only (their text is one `cat` away) |

- **The no-argument view** is where a fresh agent starts ("add cancellation to an order": which module?):

  ```
  $ make context

  MODULE     LAYER      PURPOSE                           PUBLIC API                      RULES  DECISIONS
  reports    1 of 3     Daily and weekly sales reports    daily(shop, day)                0      3
  orders     2 · crit   An order from basket to delivery  place, cancel, get_order        2      11
  payments   3 · crit   Card payments and refunds         charge, refund                  1      6

  Open work: docs/plans/active/cancel-order.md (next: "PR 2: the refund") · docs/handoffs/2027-02-04-order-notes.md (open)
  Next: make context MODULE=<name>
  ```

  `PURPOSE` is the labelled `Purpose:` line of `docs/spec/<module>.md` (R070 3a: its only home); `Purpose: unknown`, or a spec without the line, prints "unknown (no Purpose: line in docs/spec/x.md)". Never the first sentence. `PUBLIC API` is the module's public names (below), cut with "+n more". Nothing here is stored: no summary file.

- Three tiers, always in this order.

  | Tier | Holds | Source, read at call time |
  |---|---|---|
  | **Must read** (never cut) | The module's spec page, as a path: "Spec: `docs/spec/orders.md` (what it does today; 9 additions)". Rules whose parameters name the module or a path in it, word for word from the registry, with `table` and `wired` yes or no, and **PENDING** in capitals when nothing enforces the rule yet; at High the module's ways in that the rule's `Entry points` line doesn't name ("not in Entry points (?)": a hint). Rules that apply by kind of change (below). Exceptions whose `target` path is in the module or whose decision is tagged with it, with expired ones marked "EXPIRED: the check is red again". **Unresolved**: a current decision citing a rule the registry lacks, and any `docs/parked.md` line naming one of this module's decisions. Current decisions (the feature's in full, module-wide ones as one line each). Contracts: the public API with signatures, and with `FEATURE` its `schemas.py` | `tools/checks/rules.json` (the text), `docs/rules.md` through the pack's registry parser, `.rekha/exceptions.toml` through the pack's `exceptions.load`, all reached via `context_stack` (core's `context.py` imports nothing from `tools/checks/`); `docs/decisions/` (T1's `status()`); `docs/parked.md`; the parsed code |
  | **Likely affected** | Callers of each public function; endpoints (the prefix from `config/api.py`'s `add_router` line, the route from the feature's `endpoint.py`); jobs and later actions; flows; events sent and heard; tests; active plans with their next step; modules it may call and is called by; a pointer to `make screens NAME=…` when the module has screens | `context_stack.module_facts()`, `architecture/layers.toml`, `docs/plans/active/` |
  | **Further reading** | The spec page's additions by count; the module's `AGENTS.md`; replaced decisions by id only; counts for other features; finished plans | paths and counts only |

- **Rules that apply by kind of change.** A rule can apply because of what the change does, not where it is. `context_kinds.toml` (owned) maps a small fixed set of kinds to rule ids and one line of what to do:

  | Kind (seen in files) | Rules it brings | Says |
  |---|---|---|
  | A dependency file or lockfile | R-DEPS, R-COOLDOWN, R-LOCK, R-CVE | "`make add-dep`, never a raw install" |
  | A `schemas.py` or an `endpoint.py` | R-GEN | "`make api`; routes are closed by default" |
  | A migration | R-MIGR, R-APPEND | "`make new-migration`; ask first when it changes existing data" |
  | An `adapters.py` or a gateway file | the nevers that name that adapter | "an idempotency key; only through the gateway" |
  | A logging call, a prompt, a fixture | R-LOGS, R-PII | "ids, never personal data" |
  | A model or a query | R-TENANT | "scoped to the organisation" |
  | The accounts module, sign-in, roles | the ask-first list | "`docs/facts.md` › Ask first" |

  The module view prints the kinds whose rules this repo has, in one block of at most eight lines. `CHANGED=1` prints only the kinds it sees in the diff (T5). A rule id the repo doesn't have (its level or flags) is skipped; a test checks every id in the file is a real default rule. Kinds a script can't see in files are not guessed.
- **The public API includes re-exports.** `context_stack.public_api(root, module)` returns the names in `__all__` when the file has one, otherwise its top-level functions, classes and imported names without a leading underscore. A name imported from another file of the module (`core/api.py` re-exports `now`, `notify`, `subscribe`, `job`) is followed one hop to its definition, and prints with that signature and source path. A name it can't resolve prints as `name (?)` with the path it was imported from. T8's "a step is a function in that module's `api.py`" uses the same function.
- The last block always starts `Left out:` and names what was cut with the command that shows it, or says `Left out: nothing.`
- **The budget.** 120 lines and 8,000 characters for the whole view. The second and third tiers are cut first, longest list first, down to counts. Must read is never cut: if it alone passes the budget, it is printed whole, the first line says "Must read is N lines: over the budget of 120", and the other tiers are counts only. Two fixtures test the two cases separately: `huge` (200 decisions, 30 callers, a small Must read) stays inside the budget; `heavy-must-read` (40 rules on one module) goes over it and says so.
- **Text that is never shortened:** the owner's words, and a rule's text. A rule over 300 characters prints as its id and "read it whole: `docs/rules.md#…` (required)", the same way the facts file does (OQ6). Every other summary is one line; the budget bounds them, not a per-line character count.
- `repo` decisions (setup, process, grants) never appear in a module view: one pointer line says "Setup facts: `docs/facts.md` (already loaded)".
- `context_stack.module_facts(root, module) -> dict` with `api` (name, signature, source, line, callers as `{path, line, sure}`), `endpoints`, `jobs`, `flows`, `events`, `tests`, `has_screens`; `context_stack.ways_in(root, module) -> list[str]` (the one resolver for entry-point names: `endpoint:POST /api/orders/{id}/cancel`, `job:orders.expire_unpaid` for a `@job()` function `expire_unpaid` in `orders/tasks.py`, `later:orders.cancel_order.refund`; T9's check, `run_job` and this output all use it); `context_stack.rules(root)`, `context_stack.exceptions(root, today)`. A link from a parsed import or decorator has `sure: true`; one from a name in a string has `sure: false` and prints with `(?)`.
- It writes nothing. Same input, same output, in a fixed order. `TODAY=` sets the date for expiry in tests.

  ```
  $ make context MODULE=orders FEATURE=cancel_order

  orders · layer 2 of 3 · critical · may call: payments, accounts, core · called by: reports
  Setup facts: docs/facts.md (already loaded)

  MUST READ
  Spec: docs/spec/orders.md (what it does today; 9 additions)
  Rules (3 for this module; 24 repo-wide: docs/rules.md)
    R-NEVER-2  Never cancel an order that has shipped        table yes · wired yes
    R-NEVER-7  Never refund more than was paid               table yes · wired NO
               not in Entry points (?): job orders.expire_unpaid
    R-NEVER-9  Never send a reminder after 9 pm              PENDING: nothing enforces it yet
               activate it when your change adds a way in it applies to: add-check skill
  Also applies, by kind of change
    a migration        R-MIGR, R-APPEND    make new-migration; ask first when it changes existing data
    a schemas.py       R-GEN               make api; routes are closed by default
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
    backend/modules/orders/AGENTS.md (traps) · replaced decisions: 0098, 0031, 0007

  Left out: 23 decisions of 6 other features. All of it: make context MODULE=orders ALL=1
  ```

- [ ] **Step 1: Write the failing tests**

```python
def test_no_argument_view_lists_module_purpose_and_public_api(grown): ...
def test_a_spec_without_a_purpose_line_says_so(): ...
def test_purpose_is_the_labelled_line_not_the_first_sentence(): ...
def test_no_argument_view_lists_active_plans_and_open_handoffs(): ...
def test_module_view_matches_the_golden_file(grown): ...                  # byte for byte, twice in a row
def test_the_spec_page_is_always_the_first_line_of_must_read(): ...
def test_a_pending_rule_is_marked_pending_in_must_read(): ...
def test_three_tiers_in_order_with_paths_and_one_line_summaries(): ...
def test_replaced_decisions_are_named_by_id_only_even_with_all(): ...
def test_feature_view_prints_its_decisions_in_full_and_first(): ...
def test_repo_decisions_never_appear_in_a_module_view(): ...
def test_rules_come_word_for_word_from_the_registry(): ...
def test_kinds_of_change_list_only_rules_this_repo_has(profile): ...
def test_every_rule_id_in_context_kinds_is_a_real_default_rule(): ...
def test_public_api_follows_all_and_re_exports(): ...                     # core's now, notify, subscribe, job
def test_an_unresolved_public_name_is_uncertain_with_its_source(): ...
def test_ways_in_names_match_the_registered_job_and_route(): ...          # the @job function really is that Procrastinate task
def test_expired_exception_is_in_must_read_and_marked_expired(): ...      # TODAY=2027-03-02
def test_registry_mismatch_and_parked_question_are_unresolved(): ...
def test_default_output_stays_in_the_budget(huge): ...                    # 120 lines, 8,000 characters
def test_must_read_is_never_cut_and_says_when_over_budget(heavy_must_read): ...
def test_every_cut_is_disclosed_with_the_command_that_shows_it(): ...
def test_owner_words_and_rule_text_are_never_shortened(): ...
def test_a_rule_over_300_characters_is_a_required_reference(): ...
def test_nothing_is_written(git_repo): ...
def test_unknown_module_fails_with_the_valid_names(): ...
def test_runs_under_5_seconds_on_600_python_files(): ...
def test_works_without_git_exceptions_plans_or_a_frontend(): ...
def test_exceptions_show_by_target_path_or_decision_tag_only(): ...
def test_endpoint_paths_join_the_router_prefix_and_the_route(): ...
def test_core_context_imports_nothing_from_tools_checks(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** No cache: a cache is a second truth. Record the real sizes of the `small` and `grown` views in the PR, in lines and characters; tokens are measured in T15, from real runs.
- [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "make context: what applies to a module, in three tiers, inside a budget (R049)"`

---

### Task 5: `make context CHANGED=1`: the impact report (R049)

**Build:** Opus, in T4's lane, right after it · **Review:** with T4 (Fable), one pass over both

**Files:**
- Modify: `core/templates/tools/context.py`, `core/templates/tools/change.py`, `packs/django-react/templates/tools/context_stack.py`
- Test: `tests/core/test_context_changed.py`, `tests/pack/test_context_stack.py`

**Interfaces:**
- **The change, with what was removed.** `change.changes(root) -> list[Change(status, path, old_path)]`: everything that differs from `git merge-base origin/main HEAD` (with renames: `git diff --name-status -M`), plus staged, unstaged and untracked files. Deleted and renamed paths are kept (the verify runner's `changed_files()` drops files that no longer exist; this one must not). Without `origin/main`: the working tree against `HEAD`.
- **The snapshot is bound to the exact change.** Its header is three values:

  ```
  Base: 3f2a9c1 (origin/main) · Head: 8be01d4 · Change: sha256:5c1e…
  ```

  `Change` is `change.fingerprint(root)`: a SHA-256 over every changed path, in order, with its status, its old path for a rename, and the hash of its content as it is on disk now (or "deleted"). So an edit made after the report, with the same `HEAD`, gives a different value. `make context CHECK=1` recomputes the three and prints "snapshot fresh" or "snapshot stale: 5 files changed since it was written", exiting 1 when stale.
- The first line after the header is also the PR's summary: `Context: orders (3 rules, 6 decisions), payments (1, 2) · verify`.
- Blocks, in order:
  - **Changed files** (by module, with counts; deleted and renamed ones marked; generated files, by R-GEN's globs, counted, never listed);
  - **Must read** (rules, pending rules, unresolved items, expired exceptions and one-line current decisions for the touched modules and features; and the rules for each kind of change the diff shows, T4);
  - **Removed or renamed public functions** (the old version of a changed, deleted or renamed `api.py` is read with `git show <base>:<path>`; each public name that is gone is listed with every caller still in the tree, `sure`);
  - **Direct callers** (who imports each changed public function or changed file);
  - **Potentially affected** (endpoints, jobs and later actions, flows, events; "run `make api`" when a `schemas.py` changed; a pointer to `make screens NAME=…` when a changed module has screens);
  - **Relevant tests** (test folders of changed modules, tests that import a changed file, the rule tests of the rules above);
  - **Verify with** (the level and why).
- `context_stack.impact(root, changes) -> dict` builds it from parsed imports, Python references, `schemas.py`, job and later-action registrations, and test locations. Every link says `sure` or not.
- **Verify level, in section 08's words:** `make verify-fast` always; `make verify` when shared code, a migration or a critical module changed; `make verify-full` for a big change (more than the PR size limit in `docs/facts.md` › Limits, generated files left out). Section 08's one exception stays: an urgent fix runs `make verify-fast` only, and the PR and the report say so. **Shared code** is: `backend/modules/core/`, any `api.py`, `architecture/`, `tools/`, `backend/config/`, `frontend/src/shared/`, the frontend's routes and navigation (`frontend/src/routes/**`, `nav.ts`, `roles.ts`), and the repo's own configuration (`Makefile`, `docker-compose.yml`, `pyproject.toml`, `package.json`, `.github/**`). The task skill's step 7 points here (T12), so the ladder has one home.
- The block always ends: "CI is configured to run `make verify` and `make e2e` in full, whatever this says. Whether it has run: `make health`." It never claims CI ran.
- It writes the same text to `.rekha/logs/context-<branch>.txt` (git-ignored; `/` in the branch name becomes `-`), with the header above, and prints that path last. The agent never redirects it there itself.
- **How a reviewer knows it is fresh.** Reviewers have Read, Grep and Glob only; they can't run git. So the builder runs `make context CHECK=1` right before calling them and gives each reviewer its one line. The reviewer compares that line with the snapshot's header and refuses a mismatch or a "stale" line (T12).
- Budget: 150 lines, by T4's rule; the same `Left out:` line.

- [ ] **Step 1: Write the failing tests**

```python
def test_changed_lists_files_by_module_from_merge_base_and_working_tree(git_repo): ...
def test_deleted_and_renamed_files_are_listed_not_dropped(git_repo): ...
def test_deleted_public_function_lists_its_callers_from_the_old_version(git_repo): ...
def test_renamed_api_function_shows_as_removed_and_added(git_repo): ...
def test_generated_files_are_counted_not_listed(git_repo): ...
def test_header_names_base_head_and_the_change_fingerprint(git_repo): ...
def test_snapshot_is_stale_after_an_uncommitted_edit(git_repo): ...       # same HEAD, another file edited: CHECK=1 exits 1
def test_snapshot_is_fresh_when_nothing_changed(git_repo): ...
def test_fingerprint_changes_with_content_deletion_and_rename(git_repo): ...
def test_caller_in_another_module_of_a_changed_api_function_is_sure(): ...
def test_string_named_links_are_marked_uncertain(): ...
def test_schema_change_says_run_make_api(): ...
def test_kinds_of_change_seen_in_the_diff_bring_their_rules(): ...        # a lockfile, a migration, an adapters.py
def test_relevant_tests_cover_changed_modules_callers_and_rule_tests(): ...
@pytest.mark.parametrize("files,level", LADDER_CASES)                     # frontend/src/shared, routes, nav.ts, docker-compose.yml included
def test_verification_level_follows_the_ladder(files, level): ...
def test_a_big_change_says_verify_full_not_consider(): ...
def test_it_says_what_ci_is_configured_to_run_and_never_that_it_ran(): ...
def test_first_line_after_the_header_is_the_summary(): ...
def test_clean_branch_says_nothing_changed(): ...
def test_budget_is_150_lines_and_cuts_are_disclosed(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (with T4), commit.** `git commit -m "make context CHANGED=1: the impact of the current change, bound to its content (R049)"`

---

### Task 6: The reminder (R046): cut as a hook; it is the module `AGENTS.md` line (T12)

**Why cut:** Claude Code loads a module's `CLAUDE.md` (which imports its `AGENTS.md`) "once Claude reads, writes, or edits another file in that subdirectory" ([memory docs](https://code.claude.com/docs/en/memory)). T12 writes "Before changing `orders`: `make context MODULE=orders`" into every module's `AGENTS.md`, so the warning R046 asks for arrives at the first touch, with no hook, no state file and no per-session memory. The docs promise the file is loaded, not that the agent acts on it before its first write. So the proof (T15) counts how often `make context` ran before the first edit; if agents skip it, the hook (about 1.5 hours) comes back in v0.1 with that evidence.

- [ ] **Step 1 (in T12):** `test_module_agents_md_carries_its_own_context_line` and `test_new_module_scaffold_writes_the_context_line`.

---

### Task 7: Flows: the later-action record, recovery, stalled-job retry (R044)

**Build:** Opus · **Review:** Fable (kills the worker at every line of the runner, on paper and in a test; then runs two workers against one row)

**Files:**
- Create: `packs/django-react/templates/backend/modules/core/{later.py,models.py,tasks.py,migrations/__init__.py,migrations/0001_initial.py.j2,management/__init__.py,management/commands/__init__.py,management/commands/later_actions.py,tests/test_later.py}` (all `when = "flags.has_jobs"`), and `…/core/apps.py` (always: it loads the subscribers)
- Modify: `…/core/jobs.py` (every Procrastinate call this task needs, below), `…/core/api.py.j2` (exports `later`, `Permanent`, `KeyConflict`), `…/core/AGENTS.md` (becomes `.j2`), `…/core/events.py` (docstring: subscribers live in `<module>/handlers.py`), `…/backend/tests/rules/test_registry.py` (its `RECORDED` tuple gains the new owned `core` files, PQ2), `packs/django-react/templates/docs/deploy.md.j2` (one recovery paragraph)
- Test: `tests/pack/test_backend_base.py`, the rendered `core/tests/test_later.py`, `test_jobs.py` and `test_events.py`

**Interfaces:**
- The three kinds (spec 04 gains this table; T8 has where each lives):

  | Kind | When | What `core` gives |
  |---|---|---|
  | **1. One transaction** | Every step is a local write in a lower module | Nothing new: one `transaction.atomic()` |
  | **2. A change plus a later action** | Something must happen after the commit, reliably, and it is local | `action.record(...)` inside the same transaction |
  | **3. An outside operation** | A step calls an outside service | The same record; the handler passes its `key` to the adapter as the idempotency key |

- The helper (about 180 lines; no step runner, no compensation language):

  ```python
  from modules.core.api import Permanent, later

  @later("orders.cancel_order.refund", tries=5, outside=True)      # in backend/modules/orders/cancel_order/workflow.py
  def refund(*, key: str, order_id: int) -> None:
      payments.refund(order_id, idempotency_key=key)

  refund.record(key=f"order:{order.id}", order_id=order.id)        # inside transaction.atomic()
  ```

  `outside=True` says the handler calls an outside service (kind 3); `idempotent=False` adds that the provider takes no idempotency key.
- **The name is the address.** A later action's name is `<module>.<feature>.<handler>`, and `@later` refuses a name that doesn't match the file it is declared in. Procrastinate's worker imports each app's `tasks.py` and nothing else ([Django how-to](https://procrastinate.readthedocs.io/en/stable/howto/django/basic_usage.html)), so the one runner job, `core.tasks.run_later_action(action_id)`, imports `modules.<module>.<feature>.workflow` from the name before it looks the handler up. A handler that still can't be found is `failed` at once with that reason.
- **Events stay as they are,** synchronous and in memory; no `notify_later`. A subscriber that needs a reliable after-commit step records its own later action. Subscribers live in `<module>/handlers.py`, and `core/apps.py`'s `ready()` calls `django.utils.module_loading.autodiscover_modules("handlers")`, so every process, the worker included, has them.
- **Only `core/jobs.py` imports Procrastinate** (R017). It gains what this task needs: `defer_once(task, *, lock, at=None, **kwargs)` (a defer with a queueing lock that ignores "already queued"), `periodic(cron)`, `stalled_jobs()` and `retry(job)`. `later.py` and `tasks.py` import those, never the library.
- Table `core_later_action`: `name`, `key` (unique together; **with organisations, E3, the organisation is part of the key: `organisation`, `name`, `key` unique together**, so the same key in two organisations is two actions and one can never answer for the other), `payload` (ids, numbers, booleans and short codes, `[A-Za-z0-9_.:-]{1,64}`; anything else is refused at `record()`), `payload_sha`, `status`, `tries`, `next_try_at`, `claim`, `claimed_until`, `last_error` (the exception's class name, and for `Permanent` its short code; never message text), `created_at`, `updated_at`, `done_at`; and **`organisation`** when the repo has organisations (E3).
- **How the runner runs a local handler** (kind 2). One transaction, so the attempt, its result and the lock can't come apart:

  ```
  outer transaction
    take the row with select_for_update(skip_locked=True)     a row another worker holds is skipped, not waited for
    return unless status is waiting and next_try_at <= now
    inner atomic block (a savepoint)
      run the handler
    on an exception: the savepoint is rolled back; in the same outer transaction write tries + 1,
                     last_error, and either next_try_at with the next job, or needs_person
    on success: mark it done
  commit
  ```

  Django holds the row lock until the outer transaction ends, and an inner `atomic()` is a savepoint that can roll back while the outer one goes on ([select_for_update](https://docs.djangoproject.com/en/5.2/ref/models/querysets/#select-for-update), [transactions](https://docs.djangoproject.com/en/5.2/topics/db/transactions/)). The exception is caught around the inner block, never inside it, as the Django page says to. Earlier drafts rolled the handler back, released the lock and then wrote the failure in a new transaction: a second worker could finish in between, and the late failure would overwrite `done`.
- **How the runner runs an outside handler** (kind 3). A database lock must not be held while a provider is slow, so it claims, calls, then settles:
  1. *Claim* (a short transaction): take the row with `skip_locked`; return unless it is `waiting`, due, and not claimed (or its claim has run out); write `claim = <a new token>`, `claimed_until = now + 2 minutes`, `tries + 1`; commit.
  2. *Call* the handler, in no transaction of the runner's.
  3. *Settle* (a short transaction): `UPDATE … WHERE id = … AND claim = <my token> AND status = 'waiting'`, to `done`, to a retry or to `needs_person`. If no row matches, someone else settled it: do nothing.
- What it guarantees:

  | Concern | How |
  |---|---|
  | Recorded with the change | `record()` is sync and raises `OutsideTransaction` unless `connection.in_atomic_block`. The row and its job are written in the caller's transaction: Procrastinate's Django connector "doesn't use a pool, but instead uses the Django connection" ([connector source](https://github.com/procrastinate-org/procrastinate/blob/main/procrastinate/contrib/django/django_connector.py)). A test against a real PostgreSQL pins it for the pinned version |
  | Recorded twice | The same `(name, key)` with the same payload returns the first row. With organisations it is the same `(organisation, name, key)`: another organisation's row is never returned and never a `KeyConflict` |
  | The same key, another payload | `record()` raises `KeyConflict`, which rolls the caller's transaction back. It never silently keeps the old payload |
  | One job per action | Every defer for an action uses `queueing_lock=f"later:{id}"` ([queueing locks](https://procrastinate.readthedocs.io/en/stable/howto/advanced/queueing_locks.html)). A queueing lock stops a second waiting job; it does not make an outside effect happen once. The key does that |
  | Not before its time | The runner checks `next_try_at`. A job that arrives early (the sweep's extra nudge) returns without running |
  | Two workers | The row lock (local) or the claim token (outside), as above |
  | A local handler | Its write and the `done` mark commit together: exactly once |
  | An outside handler, after a crash | The claim runs out; the sweep queues it; it runs again **with the same key**, and the provider answers with the first result. The adapter's fake counts calls per key |
  | The failure window: the provider acted, the worker died before recording it | With a key (the row above): another worker resumes after the claim runs out and calls again with the same key; the provider deduplicates, and the action ends `done` with one effect |
  | The same, for a provider with no idempotency key | `@later(..., outside=True, idempotent=False)`. **Any ambiguous result is `needs_person` with `last_error = "outcome_unknown"` at once,** in the settle step of the same attempt, not only when a claim runs out: a timeout, a dropped connection, any exception the adapter doesn't mark as "not sent", or a claim that ran out with no result. The call may have gone through, so nothing may call again: no retry is scheduled, and neither the sweep nor the stalled-job retry ever runs it. Only two results are clear: the handler returned (`done`), or it raised `Permanent` or the adapter's `NotSent` (the request never left: the ordinary retry or `failed`). **It must be reconciled before any retry:** a person checks the provider, then `make later DONE=<id>` (it happened) or `make later RETRY=<id> CHECKED=1` (it didn't). `RETRY` without `CHECKED=1` is refused for an `outcome_unknown` action |
  | The right organisation | With E3: `record()` takes the organisation from the scope in force and refuses outside one (unless inside `unscoped("why")`); the runner restores `scoped(organisation)` around the handler. `core`'s tables are left out of the automatic scoping test, so this one is explicit and has its own test |
  | Status that persists | `waiting`, `done`, `failed`, `needs_person` |
  | Recovery, stated | The row is the only retry counter: Procrastinate's own retry is not used for these jobs. **Retryable** (any exception but `Permanent`): the next try waits 1, 5, 25, then 120 minutes (four waits for the default five tries; a longer `tries` repeats the last). **Permanent** (`raise Permanent("code")`): `failed` at once. **Needs a person:** after the last try; `make later` lists it, `make later RETRY=<id>` puts it back to `waiting` |
  | A killed worker | Two periodic tasks in `core/tasks.py`, every 10 minutes. (1) Procrastinate's own recipe: a periodic task with the queueing lock `retry_stalled_jobs` that asks the job manager for stalled jobs and retries each ([retry stalled jobs](https://procrastinate.readthedocs.io/en/stable/howto/production/retry_stalled_jobs.html)); never the deprecated `nb_seconds` argument. (2) The sweep: every `waiting` action not touched for 10 minutes, and whose claim has run out, is queued again at `max(now, next_try_at)`. So the row is the truth and the job is only the nudge |

- **Known limit, said in `core/AGENTS.md`:** a local handler that kills its worker every time (out of memory) is retried by the stalled-job recipe without the row counting it. `health` lists a `waiting` action older than a day (plan 06).
- Before writing the periodic tasks, read the pinned Procrastinate version's "retry stalled jobs" page and use its argument names; record the version in the task's docstring.

- [ ] **Step 1: Write the failing tests**

```python
def test_record_outside_a_transaction_raises(): ...                     # django_db(transaction=True)
def test_rollback_leaves_no_action_and_no_job(): ...                    # real PostgreSQL, the pinned connector
def test_commit_leaves_one_waiting_action_and_one_job(): ...
def test_same_name_key_and_payload_twice_is_one_action(): ...
def test_same_key_with_another_payload_raises_and_rolls_back(): ...
def test_local_handler_and_done_mark_commit_together(): ...             # handler raises after its write -> write rolled back, waiting, tries 1
def test_failure_is_recorded_under_the_same_lock_as_the_attempt(): ...
def test_a_late_failure_cannot_overwrite_done(): ...                    # two threads and a barrier, local and outside
def test_running_the_job_twice_runs_the_handler_once(): ...
def test_two_workers_at_once_run_the_handler_once(): ...                # the second skips the locked row
def test_a_job_that_arrives_before_next_try_at_does_nothing(): ...
def test_five_tries_wait_1_5_25_and_120_minutes(): ...
def test_outside_handler_holds_no_row_lock_during_the_call(): ...       # a second connection can read and lock other rows
def test_outside_handler_rerun_after_a_crash_passes_the_same_key(): ... # the fake applies the key once
def test_a_settle_with_a_stale_claim_changes_nothing(): ...
def test_no_idempotency_and_an_unknown_outcome_needs_a_person(): ...    # never run again on its own: not by the sweep, not by the stalled-job retry
@pytest.mark.parametrize("raised", ["a timeout", "a dropped connection", "an unexpected exception"])
def test_no_idempotency_and_an_ambiguous_result_needs_a_person_at_once(raised): ...   # after the first attempt; tries is 1; no next job
def test_no_idempotency_and_a_request_that_never_left_is_retried(): ...  # the adapter's NotSent
def test_the_same_key_in_two_organisations_is_two_actions(): ...        # E3: no KeyConflict, and neither row is returned for the other
def test_uniqueness_is_name_and_key_without_organisations(): ...        # E3 = no
def test_retry_of_an_unknown_outcome_is_refused_until_it_is_marked_checked(): ...
def test_done_and_retry_commands_settle_a_needs_person_action(): ...
def test_each_defer_carries_the_action_queueing_lock(): ...
def test_sweep_does_not_queue_a_second_job(): ...
def test_retryable_failure_waits_then_needs_person_after_the_last_try(): ...
def test_permanent_failure_is_failed_at_once_and_never_retried(): ...
def test_payload_and_last_error_hold_no_personal_data(): ...
def test_the_worker_finds_a_handler_by_its_name(): ...
def test_a_name_that_does_not_match_its_file_is_refused(): ...
def test_subscribers_are_loaded_in_every_process(): ...
def test_stalled_job_is_retried_by_the_periodic_task(): ...
def test_waiting_action_without_a_job_is_picked_up_by_the_sweep(): ...
def test_only_core_jobs_imports_procrastinate(): ...                    # later.py and tasks.py don't
def test_an_action_runs_in_the_organisation_it_was_recorded_in(): ...   # E3: recorded for shop A, the handler can't read shop B
def test_record_outside_an_organisation_scope_is_refused(): ...         # E3
def test_no_organisation_column_without_organisations(): ...            # E3 = no
def test_later_is_absent_when_jobs_are_off(): ...                       # min-low: no later.py, models.py or tasks.py; apps.py is there
def test_the_new_core_files_are_recorded_owned_files(): ...             # the registry test's list, PQ2
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Run the `migration-reviewer` shape by hand: a new table only.
- [ ] **Step 4: Run, expect PASS** (`-m sample`, `full-high` and `min-low`).
- [ ] **Step 5: Review, commit.** `git commit -m "Core: a later action recorded with the change; no late overwrite; stated recovery (R044)"`

---

### Task 8: Flows: one convention, `make new-workflow`, three kinds, generated tests (R043, R044)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `packs/django-react/templates/tools/scaffold/new_workflow.py`, `…/scaffold/shapes/workflow/{transaction,later,external}.py.tmpl`, `…/shapes/workflow/test_{transaction,later,external}.py.tmpl`
- Modify: `…/scaffold/scaffold_common.py` (`layer_of`, `is_below`), `…/scaffold/shapes/feature/service.py.tmpl` (its docstring names `workflow.py`), `…/shapes/adapter/{adapter.py.tmpl,test_adapter.py.tmpl}`
- Test: `tests/pack/test_scaffolds.py`, `tests/samples/fixtures/flows/` (the filled tests per kind, made here; T13's sample run reuses them)

**Interfaces:**
- **Where each thing lives: one answer** (spec 04's module table gains the `workflow.py` and `handlers.py` rows; the `task` and `add-workflow` skills cite it):

  | File | Per | Responsibility |
  |---|---|---|
  | `<feature>/endpoint.py` | feature | Parse the request, check who is asking, return the answer |
  | `<feature>/service.py` | feature | The entry point of the feature's use case |
  | `<feature>/logic.py` | feature | Pure business decisions |
  | `<feature>/workflow.py` | feature, only when needed | Coordinates several modules, or records later actions |
  | `adapters.py` | module | Outside services |
  | `tasks.py` | module | Background jobs |
  | `handlers.py` | module | Subscribers to other modules' events |

  A simple feature has no `workflow.py`. A feature that spans modules keeps its `service.py` as the entry point, and the service calls `workflow.py`, which calls each lower module through its `api.py`. So kind 1 is "a `workflow.py` function in one `transaction.atomic()`", not "a `service.py` function": the two earlier wordings are one now.
- `make new-workflow MODULE=orders NAME=cancel_order KIND=transaction|later|external STEPS=payments.refund,stock.put_back`
- **A new or an existing feature.** If `backend/modules/orders/cancel_order/` doesn't exist, it first makes the feature exactly as `make new-feature` does (the same `create()`), then adds the flow. If it exists, it adds only `workflow.py` and `tests/test_workflow.py`: it never touches `endpoint.py`, `service.py`, `logic.py`, `schemas.py` or an existing test, and it refuses when `workflow.py` is already there. It also adds a stub line to `docs/spec/orders.md`.
- Generated tests:
  - `transaction`: the whole flow through the real endpoint; then one case per step where that step raises and nothing is saved.
  - `later`: a rollback leaves no action; the job run twice does the work once; the same key twice is one action; the handler interrupted, then run again, ends `done` with the effect once.
  - `external`: the same, and: the fake saw the same key twice and applied it once; `Permanent` ends `failed`; the last try ends `needs_person`.
  - The scaffold can't know the endpoint or the data a flow needs, so each generated test starts red: its body builds what it can, then `pytest.fail("Fill in: <what>")` names the missing part. That is the `tdd` red step; a skip is refused as today.
- It refuses, with the fix:
  - a step whose module is a peer of `MODULE` or above it (R043): "Fix: name a module above both (`make new-module NAME=order_flows ABOVE=orders`), or move one module up in `architecture/layers.toml` with a decision.";
  - `KIND=later` or `external` when jobs are off (R044): "This flow needs background jobs. Ask the owner.";
  - a step that isn't a public name of that module (`context_stack.public_api`, so a re-exported function counts).
- The adapter scaffold: every method that changes something outside takes `idempotency_key: str`; the fake keeps `calls_by_key`.

- [ ] **Step 1: Write the failing tests**

```python
def test_transaction_kind_writes_one_atomic_function_calling_each_api_in_order(): ...
def test_the_service_calls_the_workflow_and_the_workflow_calls_the_apis(): ...
def test_generated_transaction_tests_fail_each_step_and_expect_nothing_saved(): ...
def test_later_kind_writes_the_record_calls_and_four_tests(): ...
def test_external_kind_passes_the_key_and_adds_the_recovery_tests(): ...
def test_new_workflow_makes_the_feature_when_it_does_not_exist(): ...
def test_new_workflow_on_an_existing_feature_touches_nothing_else(): ...   # endpoint, service, logic, schemas and tests are byte-identical
def test_new_workflow_refuses_when_workflow_py_exists(): ...
def test_refuses_a_step_in_a_peer_or_higher_module_with_both_fixes(): ...  # two peers, e.g. payments and stock
def test_refuses_later_and_external_when_jobs_are_off(): ...
def test_a_re_exported_public_function_is_a_valid_step(): ...
def test_refuses_a_step_that_is_not_a_public_name(): ...
def test_adapter_write_methods_take_a_key_and_the_fake_counts_by_key(): ...
def test_generated_tests_start_red_and_name_what_to_fill_in(): ...
def test_later_and_external_names_follow_module_feature_handler(): ...
@pytest.mark.sample
@pytest.mark.parametrize("kind", ["transaction", "later", "external"])
def test_generated_flow_fails_then_passes_make_verify_once_filled(kind): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Scaffold: make new-workflow in three kinds, on a new or an existing feature (R043)"`

---

### Task 9: Rules: pending to active (default rules too), and rule tests at High (R046, R050)

**Build:** Opus · **Review:** Fable (writes three wiring tests that pass the check and prove nothing; then tries four ways to get an active rule back to pending without a decision)

**Needs:** T0 only (the shared rule rebuild and `ways_in()` are built there, so this task doesn't wait for T3 or T4).

**Files:**
- Modify: `core/templates/tools/rules.py` (`activate`, and the lifecycle half of `check`), `core/guard/wrappers/_common.py` (`require_all`), `core/guard/tests/test_wrappers.py`, `packs/django-react/templates/tools/checks/{rule_test.py,registry.py,immutable_record.py,scoped_data.py}`, `packs/django-react/checks/rule_test.toml.j2` (`level`), `packs/django-react/templates/backend/tests/rules/harness.py` (`wired`), `packs/django-react/templates/backend/conftest.py` (`run_job`, beside `client_as`), `core/rules.toml` (R-RULES's text). The `add-check` text is T12's.
- Test: `tests/checks/test_backend_rules.py` (the registry parser's tests are already there; no `test_registry_parse.py` is made), `tests/core/test_rules_script.py`

**Interfaces:**

**A. The lifecycle (every level)**

| State | Means | What checks it |
|---|---|---|
| **Pending** | Nothing the rule applies to is built yet | Nothing runs. `health` lists it every time; `make context` prints it in Must read as PENDING |
| **Active** | The behaviour exists and the rule applies | Its check, its planted test, its table test, and at High its wiring tests |
| **Prose only** | No check fits | The reviewers; its entry says why |

- **One operation makes a rule active:** `make rule-activate RULE=R-NEVER-9 TARGET=reminders DECISION=0163` (`tools/rules.py activate`). In this order, and all or nothing:
  1. it refuses unless the target is really written: the model class exists (`immutable-record`, `scoped-data`), or `test_r_never_9_table` exists in the module's tests (`rule-test`);
  2. it refuses unless the decision is current, quotes the owner, and names **all three** on its `- What changed:` line: the rule id, the target and `.rekha/profile.json`. This is a new `require_all(root, decision, names)` in the guard's `_common.py`. Today's `require_decision` passes when any one of its names appears, which is right for a wrapper asking "is this one file covered" and wrong here: a decision that names the profile for another reason, or the rule for another target, would open this one. `require_all` refuses and says which name is missing. A replaced decision is refused (T1);
  3. it adds the `activated` row to `.rekha/profile.json` (T0);
  4. it writes the rule's planted test and changes the entry's `- Planted violation: pending (…)` line in `docs/rules.md` to that path. For a never, that is the fixed three-line shape, written here. **For a default rule, the render writes it** (below);
  5. it runs `make rules` (T0), which rebuilds `rules.json` and the manifest's hashes;
  6. it logs the use to `.rekha/logs/wrappers.jsonl`, like the guard's wrappers.

  No click (OQ5). The script is on the builder's allow list; the decision is the gate, and the PR's diff of `.rekha/profile.json` is read by a code owner and by R052's check in CI.
- **Default rules are activated the same way** (the fourth review: the first draft covered nevers only). R-APPEND, R-TENANT and any other default rule whose target isn't built at init render pending, with `waiting` targets, like a never. `make rule-activate RULE=R-APPEND TARGET=orders.SignedAgreement DECISION=<id>` runs the same six steps, with two differences:
  - a default rule's planted test and data-file instance are the pack's own owned files, which only the render writes. So step 4 is `rekha render --profile .rekha/profile.json`: with the `activated` row in place, `resolve_rules` sees the target as written and the render produces the instance, the planted test and the `docs/rules.md` line. The command checks first that `rekha` is on the path, and writes nothing if it isn't (as T16's critical module does);
  - `make rules` leaves default rows as the render wrote them, so step 5 only confirms that nothing is out of step.

  All or nothing holds for both: a render that fails leaves the profile as it was. The forcing checks and "no going back" below apply to default rules exactly as to nevers. A default rule is retired only by the answer it derives from changing, with a decision.
- **What forces the first activation,** since an agent that forgets is the whole problem:
  - `immutable-record` and `scoped-data`: the rule names its model, so it is decidable. When a waiting model exists in the code, the check fails at every level: "R-APPEND is waiting for `orders.SignedAgreement`, and that model now exists. Fix: `make rule-activate RULE=R-APPEND TARGET=orders.SignedAgreement DECISION=<id>`."
  - `rule-test`: no script can tell whether a new endpoint is one the rule applies to. So the applicability is said out loud, in the registry, and checked for completeness. A pending behaviour rule's entry reads `- Entry points: none yet`. As soon as its module has a way in (`context_stack.ways_in`: a route, a job, a later action), `rule-test` fails at every level until the agent either activates the rule, or writes that it looked: `- Entry points: none apply yet (checked: endpoint POST /api/orders, job orders.expire_unpaid)`. The check then holds only while that list names every way in the module has now, so each new way in asks the question again. A fresh render passes: a new feature's `endpoint.py` has no route yet.
  - The reviewers read the "none apply yet" line (T12); a wrong one is a spec-reviewer finding.
- **What stops it going back.** `tools/rules.py check`, at verify level, compares with `origin/main`: an `activated` row that is on `main` and missing here fails ("R-NEVER-9 was active on main and is pending here. Fix: restore its row in `.rekha/profile.json`. To retire the rule, remove it with a decision that names it."), unless the rule itself was removed from the profile by a current decision whose `Rules:` line names it. A re-render keeps the state, because the state is in the profile. Deleting the table test or a wiring test doesn't change the state: the active rule's check simply fails. Hand-editing `rules.json` fails `rules.py check` (T3).

**B. Rule tests at High**

- A behaviour rule's entry in `docs/rules.md` gains three optional lines, written by `add-check`, **after** `Why`. The registry parser today reads exactly four bullets in a fixed order, and `make health` imports it; trailing optional bullets keep every existing entry valid:
  ```markdown
  ### R-NEVER-9: Never send a reminder after 9 pm
  - Capability: rule-test (module `reminders`)
  - Check: table test `test_r_never_9_table`; wiring tests `test_r_never_9_wired_*`
  - Planted violation: backend/tests/rules/planted/r_never_9.py
  - Why: the owner, decision 0163
  - Entry points: job `reminders.send_due`; endpoint `POST /api/reminders/{id}/send`
  - Not applicable: endpoint `GET /api/reminders` (read-only: it sends nothing)
  - Boundary: 21:00 exactly
  ```
- A wiring test goes through the real entry point, one case per function:
  ```python
  @harness.wired("R-NEVER-9", entry="job:reminders.send_due", case="blocked")
  def test_r_never_9_wired_job_blocked(run_job, fake_sms, clock):
      clock.move_to("2027-03-01 21:05")
      run_job("reminders.send_due")
      assert fake_sms.sent == []
  ```
  Cases: `blocked`, `allowed`, `boundary` for every entry point (R050's three). A `retried` case is not required. Entry names are `ways_in`'s (T4): `job:reminders.send_due` is the `@job()` function `send_due` in `reminders/tasks.py`, and `run_job` runs that registered task (or a later action through its runner) in the test process; a test proves the name and the registered task are the same thing. An endpoint's wiring test signs in with `client_as(role)`.
- At High, `rule-test` fails when:
  - an active behaviour rule has no `Entry points` line, or names a way in that `ways_in` doesn't have;
  - **the rule's module has a way in that the rule doesn't account for** (the fourth review: activation asked the question once, and a way in added afterwards was never asked about). Every name `ways_in` gives for the module must be either on the `Entry points` line, with its three cases, or on a `Not applicable:` line with a reason: `- Not applicable: endpoint GET /api/reminders (read-only: it sends nothing)`. The message names the new way in and both fixes. A `Not applicable` name that `ways_in` no longer has fails too, so the line can't go stale. The reviewers read the reasons (T12);
  - an entry point lacks one of its cases;
  - the table test has no row id starting `blocked`, `allowed` and `boundary`;
  - a wiring test imports the module's `logic`, uses none of `client`, `client_as` and `run_job`, asserts nothing, or is skipped. Importing `adapters` is allowed: a test needs the fakes;
  - a `wired` test names a rule or an entry the registry doesn't have.
- **`- Boundary: none (<reason>)` lifts the boundary everywhere it is asked for:** the wiring case and the table test's `boundary` row alike. A yes/no rule has neither.
- Low and Medium: the lifecycle (part A) applies; the wiring half (part B) does not. An active rule needs its table test, as today.
- **The single gateway, said honestly.** For a rule that guards an outside effect, `add-check` adds a second never with the existing `banned-api` capability: "Never call the SMS adapter outside `backend/modules/reminders/gateway.py`". `banned-api` allows paths, not functions, so this is **file-level**: it proves the adapter is used in that one file, not that every call goes through one function in it. The file is kept to one public function by convention; the safety reviewer checks that, and the wiring tests go through every way in. Function-level enforcement waits for v0.1, if the pilot shows a need.
- R-RULES's text becomes: "Every behaviour rule in `docs/rules.md` has its table test once what it applies to is built; at High, also a test through each real way in, for the blocked case, the allowed case and the boundary."

- [ ] **Step 1: Write the failing tests**

```python
# A. the lifecycle
def test_first_entry_point_requires_rule_activation(): ...                # the module gains a job; rule-test fails naming both fixes
def test_none_apply_yet_must_name_every_way_in_the_module_has(): ...      # a second job added later asks again
def test_a_fresh_render_with_a_pending_rule_passes(profile): ...          # min-low, mid-medium, full-high
def test_a_waiting_model_that_now_exists_fails_until_activated(): ...     # immutable-record and scoped-data
def test_activate_refuses_when_the_target_is_not_written(): ...
def test_activate_refuses_a_missing_replaced_or_unnamed_decision(): ...
@pytest.mark.parametrize("missing", ["the rule id", "the target", ".rekha/profile.json"])
def test_activate_needs_a_decision_that_names_all_three(missing): ...     # require_all: any two are not enough, and the refusal names the third
def test_require_decision_still_passes_on_any_one_name(): ...             # the wrappers' behaviour is unchanged
def test_activating_a_default_rule_renders_its_instance_and_planted_test(): ...   # R-APPEND, R-TENANT: the pack's own files, not hand-written
def test_activating_a_default_rule_without_the_plugin_writes_nothing(): ...
def test_a_default_rule_cannot_go_back_to_pending_either(git_repo): ...
def test_activate_updates_profile_rules_json_rules_md_and_the_planted_test_together(): ...
def test_activate_is_all_or_nothing(): ...                                # a failure at step 4 leaves the tree unchanged
def test_active_rule_survives_rerender(): ...
def test_removed_wiring_test_cannot_make_rule_pending(): ...              # it fails the rule's check instead
def test_active_rule_cannot_return_to_pending_silently(git_repo): ...     # the row removed without a decision: verify fails
def test_a_rule_retired_by_a_decision_may_leave(git_repo): ...
def test_one_of_two_tables_activated_checks_that_table_only(): ...
# B. at High
def test_entry_lines_are_optional_and_come_after_why(): ...
def test_high_needs_entry_points_on_an_active_behaviour_rule(): ...
def test_each_entry_point_needs_blocked_allowed_and_boundary(): ...
def test_boundary_none_with_a_reason_lifts_the_wiring_case_and_the_table_row(): ...
def test_table_rows_need_blocked_allowed_and_boundary_ids_at_high(): ...
def test_named_entry_point_must_exist(): ...
def test_a_new_way_in_on_an_active_rules_module_must_be_covered_or_not_applicable(): ...   # High: a second endpoint added after activation
def test_not_applicable_needs_a_reason_and_a_way_in_that_exists(): ...
def test_a_new_way_in_is_not_asked_about_below_high(): ...                # Low and Medium: part B doesn't apply
def test_wiring_test_that_imports_logic_or_uses_no_entry_fixture_fails(): ...
def test_wiring_test_may_import_the_adapters_fakes(): ...
def test_skipped_or_assertless_wiring_test_fails(): ...
@pytest.mark.parametrize("profile", ["min-low", "mid-medium"])
def test_lower_levels_need_only_the_table_test_for_an_active_rule(profile): ...
@pytest.mark.sample
def test_run_job_runs_the_registered_job_and_a_later_action(): ...        # the name resolves to the real Procrastinate task
@pytest.mark.sample
def test_planted_missing_case_is_caught(): ...                            # "R-NEVER-9 broken …: no `boundary` case for job reminders.send_due."
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Rules: one way from pending to active, for nevers and default rules, and none back; at High, tests through every way in (R046, R050)"`

---

### Task 10: Feature plans: the file, the shape check, resume (R046, R050)

**R070:** R070 1c, 2a and 3d are this task's: the clarify step (R069) with its cap of 5 that never counts ask-first actions, agent defaults written with origin, and unknowns asked only when material (see "R070 additions").

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/templates/tools/plan.py`, `core/templates/docs/plans/README.md.j2`
- Modify: `packs/django-react/templates/tools/verify.py` (the evidence mode, below)
- Test: `tests/core/test_plan.py`, `tests/pack/test_verify.py`

**Interfaces:**
- `make plan NAME=cancel-order MODULES=orders,payments [FEATURES=orders/cancel_order] [TASK=212]` writes `docs/plans/active/cancel-order.md`:
  ```markdown
  # Plan: cancel an order
  - Task: #212
  - Status: active
  - Modules: orders, payments
  - Features: orders/cancel_order
  - Last verified commit: 3f2a9c1 (checked: A1; to recheck by hand: none)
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
- **No `Decisions:` line.** A decision's own tags (T1) are the one home. `make plan-resume` prints the current decisions for the plan's features in full, **and** the current module-wide decisions for the plan's modules, one line each (a `Features` tag is optional, so a decision tagged only with the module must not be missed).
- `plan.py check` (the `plans` verify step: fast when `docs/plans/**` changed) fails when: a header line or section is missing or out of order; under `plans/active/`, `Status` isn't `active` or `paused`; a module doesn't exist, or a feature's module doesn't; an acceptance row lacks an id or uses a status other than `not started`, `failing`, `passing`, `dropped`; a `passing` row has no evidence; a `dropped` row has no decision id; `Next step` is empty; Notes pass 20 lines; the file passes 120 lines. At verify level also: a `test:` evidence names a test that doesn't exist (found by parsing the file, not by collecting).
- **The evidence mode of the runner.** `make test` runs the whole unit group, and the unit step accepts pytest's exit 5 ("No tests were collected", [pytest exit codes](https://docs.pytest.org/en/stable/reference/exit-codes.html)), which is right for an empty new module and wrong for proof. So `tools/verify.py --evidence <test id> [<test id> …]` runs exactly those pytest ids with the unit step's own database and settings, writes a JUnit file to a temporary folder, and reports each id as `passed`, `failed` or `not found`. An id that wasn't collected, wasn't run or was skipped is `not found`, never a pass; exit 5 is a failure here. It is not a Make target: `plan.py` calls it.
- **The resume routine,** `make plan-resume NAME=cancel-order`:
  1. prints the header, `Next step`, the decisions as above, and the open questions;
  2. finds the baseline. `Last verified commit` is used when git knows it. When it doesn't (the branch was squash-merged, which makes a new commit on `main` and leaves the branch's own commits unreachable once it is deleted ([merge methods](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/about-merge-methods-on-github)); or the clone is shallow), it says so in one line, skips the diff and goes on: the evidence run below is the baseline then. It never fails for that;
  3. prints what changed since the baseline (`git diff --stat`), when it has one;
  4. runs every `test:` evidence of the `passing` rows through the evidence mode;
  5. prints four groups, and nothing is counted in a group it didn't earn:

     ```
     Verified automatically: A1
     Requires recheck (not run here): A3 (e2e: frontend/e2e/cancel.spec.ts: run make e2e) · A4 (file: docs/spec/orders.md)
     Failed: A2 (test_refund_once: failed)   ← claimed passing
     Pending: A5, A6
     ```

  6. exits 1 if any `passing` row failed or its test wasn't found;
  7. prints "Continue from: A2", the first row that is failed, or else the first that isn't `passing` or `dropped`;
  8. when the tree is clean and committed and nothing failed, prints the exact line to put in the plan: `Last verified commit: <sha> (checked: A1; to recheck by hand: A3, A4)`. On a dirty tree it says why it prints none. There is no `STAMP=1`: the agent writes that line in the same PR that updates the plan's rows. After a slice is merged, the sha to record is one on `main` (the merge commit), which stays reachable.
- `make plan-done NAME=…` moves the file to `docs/plans/done/` only when every row is `passing` or `dropped`.
- **A one-PR task has no plan file (R046), so its handoff note gets a discovery rule.** A handoff is `docs/handoffs/<date>-<branch or task>.md` and starts with four lines: `- Task:`, `- Branch:`, `- Status: open` or `done`, `- Next step:`. `tools/plan.py handoffs` lists the open ones; the no-argument `make context` shows them (T4), and the `task` skill's step 1 looks there (T12). Only open notes are checked for their four lines; done ones are history.
- `docs/plans/README.md` holds the one-home table (it goes into spec 08 too):

  | Kind of information | Its one home |
  |---|---|
  | A setup fact | `docs/facts.md` |
  | A rule, and whether it is active | `.rekha/profile.json` for the owner's nevers; `docs/rules.md` for its entry; `tools/checks/rules.json` is rebuilt from them |
  | What the product does | `docs/spec/<module>.md` |
  | Why, and the owner's words | `docs/decisions/` |
  | What applies to a module; the impact of a change | Nowhere: `make context` computes it |
  | A multi-PR feature's acceptance state, slices and next step | `docs/plans/active/<name>.md` |
  | A one-PR task's goal and acceptance | The task |
  | What one session did and learned; an interrupted one-PR task's next step | `docs/handoffs/` (it points to the plan, never restates it) |
  | A trap | The module's `AGENTS.md` |

- [ ] **Step 1: Write the failing tests**

```python
def test_new_plan_has_the_header_lines_and_sections_in_order(): ...
def test_plan_refuses_without_modules_or_with_an_unknown_module_or_feature_module(): ...
def test_passing_item_without_evidence_fails_the_shape_check(): ...
def test_evidence_naming_a_missing_test_fails_at_verify_level(): ...
def test_empty_next_step_fails(): ...
def test_status_done_or_dropped_under_plans_active_fails(): ...
def test_dropped_item_needs_a_decision_id_that_exists(): ...
def test_evidence_mode_runs_exactly_the_ids_with_the_unit_steps_database(): ...
def test_zero_collected_never_counts_as_evidence(): ...                    # exit 5 -> every id "not found", exit 1
def test_a_skipped_or_uncollected_evidence_test_is_not_found(): ...
def test_resume_prints_feature_decisions_and_module_wide_ones(): ...       # a decision tagged only with the module is there
def test_resume_prints_what_changed_since_the_last_verified_commit(git_repo): ...
def test_resume_says_when_the_baseline_commit_is_gone_and_goes_on(git_repo): ...   # squash-merged and shallow
@pytest.mark.sample
def test_resume_lists_a_passing_item_whose_test_now_fails_and_exits_1(): ...
def test_resume_groups_items_by_what_was_really_checked(): ...             # a browser-only item is never "verified automatically"
def test_resume_names_the_first_failed_or_unfinished_item(): ...
def test_resume_prints_a_baseline_line_only_on_a_clean_committed_green_tree(git_repo): ...
def test_there_is_no_stamp_switch(): ...
def test_done_moves_the_file_only_when_every_item_is_passing_or_dropped(): ...
def test_only_files_under_plans_active_are_checked(): ...
def test_open_handoffs_are_listed_and_need_their_four_lines(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Feature plans: evidence that was really run, a baseline that survives a squash, a resume routine (R046, R050)"`

---

### Task 11: Auto memory off; Postgres by digest (R045, R048; its standing grant is R058, built in the guard-tighten lane)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Modify: `adapters/claude/templates/.claude/settings.json.j2`, `packs/django-react/templates/docker-compose.yml.j2`, `packs/django-react/templates/renovate.json.j2`, `packs/django-react/templates/tools/checks/dep_lock.py`
- Test: `tests/adapter/test_roles_and_settings.py`, `tests/pack/test_dependency_settings.py`, `tests/pack/test_backend_base.py` (its plain-tag assertion), `tests/pack/test_versions.py`, `tests/checks/test_dependency_rules.py`, `tests/checks/test_ci.py`

**Interfaces:**
- `.claude/settings.json` carries `"autoMemoryEnabled": false` at every level.
- `[images] postgres = "postgres:17.<minor>@sha256:<digest>"` in `pack.toml` (T0 made the table). The builder reads the multi-platform digest with `docker buildx imagetools inspect` and picks a release at least 7 days old, as the other pins are. `docker-compose.yml` uses it whole. `tests/pack/test_backend_base.py`'s assertion changes from "a plain `postgres:` tag" to "major 17 and a full digest"; `[versions]` and its tests are untouched.
- `renovate.json` gains a rule for the Docker Compose manager with `pinDigests: true`, and a `packageRules` entry that sets `minimumReleaseAge` for `matchUpdateTypes: ["digest", "pinDigest"]` (both are valid update types, and the option needs a release timestamp to work; `minimumReleaseAgeBehaviour` stays at its default, `timestamp-required`, so a digest with no timestamp waits: [Renovate configuration options](https://docs.renovatebot.com/configuration-options/)). The cooldown on digests has behaved differently across Renovate releases, so this is **tested, not assumed**: a configuration test runs the pinned Renovate release's own config validator on the rendered file, and a recorded dry run against a fixture repo shows a too-new digest held back. Known limit, for the record: a tag rebuilt more often than the cooldown can hold its digest update pending; the dependency dashboard shows it.
- `dep-lock` (R-LOCK) also fails when a Compose `image:` has no `@sha256:` digest.
- **A Renovate PR must be able to pass the repo's own CI.** `docker-compose.yml` is an owned file, so a bot edit would change its content without changing `.rekha/manifest.json`, and `ci.py`'s guard check would fail on the hash. The answer is **not built here**: the overview's guard-tighten lane (G4, stage 1) hashes the Compose file over a normalised form that leaves the image's digest out, and adds the image-digest grant beside R052's action-pin grant (R058: "image name, tag and service settings unchanged; any other change in the same PR is refused"). A digest bump then changes no hash, nothing is recorded on Renovate's branch, and the pull request merges unattended where an agent may merge (R060, R063). This task, in stage 2, supplies what that acts on and proves the two meet:
  - the Compose line is written in the one form G4's matcher reads (`image: postgres:<tag>@sha256:<64 hex>`, on one line);
  - `renovate.json` opens a digest update for the image as its own pull request, never grouped with a new tag or with anything else. Its PR body carries no command to run;
  - the end-to-end tests below run a realistic bot diff of the **rendered** `docker-compose.yml` through `ci.py`.
- If G4's interface can't express something this task needs, say so to the integration owner; don't build a second route.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("profile", ["min-low", "mid-medium", "full-high"])
def test_auto_memory_is_off_at_every_level(profile): assert settings(profile)["autoMemoryEnabled"] is False
def test_compose_image_is_pinned_by_digest(): assert re.fullmatch(r"postgres:17(\.\d+)?@sha256:[0-9a-f]{64}", image)
def test_the_image_is_not_in_versions(pack): ...                # [images], so the exact-pin and registry-map tests still hold
def test_renovate_config_is_valid_for_the_pinned_release(): ...  # the release's own validator
def test_renovate_holds_a_too_new_digest_back(): ...             # a recorded dry run on a fixture repo
@pytest.mark.sample
def test_dep_lock_fails_on_an_image_without_a_digest(): ...     # "R-LOCK broken in docker-compose.yml:…: the image has no digest."
def test_ci_starts_the_database_through_make(): ...             # verify.yml names no second image
def test_a_bot_digest_bump_of_the_rendered_compose_file_passes_ci(git_repo): ...   # G4's grant; a realistic Renovate diff and PR body; the manifest untouched
def test_a_bot_tag_bump_of_the_rendered_compose_file_is_refused(git_repo): ...    # a new minor or major needs the owner's decision
def test_renovate_opens_the_digest_update_as_its_own_pull_request(): ...          # the rendered renovate.json: no grouping
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Settings: auto memory off (R045); Postgres pinned by digest (R048), and its update passes CI under R058's grant"`

---

### Task 12: Skills, reviewers, AGENTS.md and templates, in one pass

**R070:** Keep R070 1b and 2c as TF leaves them: one pointer to facts › Decides, and the narrowed decision rule (see "R070 additions").

**Build:** Sonnet · **Review:** Opus (follows the `task` skill by hand on a made-up task in a scratch render, once as a small task and once as a two-module one)

**Files:**
- Create: `adapters/claude/templates/.claude/skills/add-workflow/SKILL.md.j2`
- Modify: `skills/{task,report,tdd,add-check,add-adapter,add-job,add-module}/SKILL.md.j2`, `agents/{_common.j2,spec-reviewer.md.j2,safety-reviewer.md.j2}`, `packs/django-react/templates/AGENTS.md.j2`, `packs/django-react/templates/backend/modules/{core,accounts,ai}/AGENTS.md` (core's is `.j2` after T7), `packs/django-react/templates/backend/modules/_module/AGENTS.md.j2`, `packs/django-react/templates/tools/scaffold/shapes/module/AGENTS.md.tmpl`, `core/templates/.github/pull_request_template.md`, `core/templates/.github/ISSUE_TEMPLATE/task.yml`
- Test: `tests/skills/test_task_flow.py`, `tests/skills/test_pack_skills.py`, `tests/skills/test_review_agents.py`, `tests/pack/test_agents_md.py`

**Interfaces (each edit is a few lines):**
- **`task`: two paths, so a small task stays small.**
  - *A small task* (one module, no rule, flow or critical module touched): read the task → `make context MODULE=<m>` → the spec page and the code it names → tests first, build → `make context CHANGED=1` once → the verify level it prints. If `CHANGED=1` shows a second module, a rule or a critical module, switch to the full path.
  - *The full path* (several modules, a critical module, a rule or a flow): as below.
  - Step 1: "If the task names a plan, or `make context` lists one: `make plan-resume NAME=…` first. Fix or report anything it says now fails, then start from 'Continue from'. With no plan: look for an open handoff note for this task or branch (`make context` lists them)."
  - Step 2: if the task doesn't say which module, `make context` first (the module list). Then the task → `make context MODULE=<m> [FEATURE=<f>]` for each module to be touched → the spec page and `AGENTS.md` it names → the code path. "The last ~20 decisions" is removed. "If two current decisions disagree, or 'Unresolved' lists one: ask the owner, with your pick. Add a line to `docs/parked.md` while you wait." OQ8's line on which instruction wins points to `docs/facts.md` › Decides.
  - "A rule marked PENDING in Must read: if your change adds a way in it applies to, activate it (`add-check`); if it doesn't apply, say so on the rule's `Entry points` line."
  - The impact list is `make context CHANGED=1`; the agent adds only what the command can't know.
  - Step 3: when a task must be split, `make plan`, and the owner agrees the slices.
  - Step 4: `make decision NAME=… MODULES=…`, and `SUPERSEDES=` when it changes an earlier decision.
  - Step 6: a feature that spans modules uses `add-workflow`.
  - Step 7: the verify level is the one `make context CHANGED=1` prints under "Verify with" (one home, T5).
  - Step 8: right before the reviewers, run `make context CHECK=1` and give each reviewer the snapshot's path and that one line.
  - Step 9: the PR's "What changed" carries the `Context:` line and, with a plan, `Plan: <file>, slice n of m`. The slice's PR also updates the plan's row, evidence, `Next step` and the `Last verified commit` line `plan-resume` printed.
  - Push (R054): unchanged, "It needs no decision". One sentence added: "`push.py` pushes the branch you are on and nothing else."
  - Step 1 (R060, R063; this replaces OQ14's line): Renovate's pull requests need nothing recorded. A version bump of a package already listed, and a Postgres digest update, merge on their own where an agent may merge; a GitHub Actions pin update, and every Renovate pull request where a person merges, waits for the owner. An agent never pushes a commit to one of those `renovate/` branches: one commit that isn't Renovate's ends the unattended merge. If CI refuses one, say so to the owner; don't repair it on the bot's branch. (An Actions pin update keeps R052's one recording command in its body, as built, and waits for the owner either way.)
  - Step 9, at High (R061): a decision that grants an ask-first action passes CI only once the owner has commented on the pull request. The agent goes on locally on the chat yes, opens the pull request, and asks the owner for that one comment, naming the decision. At Medium the chat yes is enough.
  - Step 12: the handoff note starts with its four lines (T10), and with `Plan: <file>` when there is one; it never restates the plan.
- **`add-workflow`** (new; a numbered recipe): 1 pick the kind from the table; 2 name the owner module (above every module it calls); 3 order the steps, the ones that can't be undone last; 4 ask the owner what "give up" means for this flow, and record it; 5 `make new-workflow …` (it works on a feature that exists); 6 fill in the generated tests and see them fail; 7 build: the service calls the workflow; 8 the spec page. The parts about kinds 2 and 3 are rendered only with jobs on.
- **`add-check`,** rewritten as one operation from start to finish:
  - the decision is `make decision NAME=… MODULES=<module or repo> RULES=<id>`, and its `What changed` names each file by its real path;
  - the never goes into `.rekha/profile.json` with its parameters; then `make rules` rebuilds `rules.json` and the facts file's Never block and prints the fingerprint. The skill no longer says to edit `rules.json` or `docs/facts.md`;
  - the data-file instance carries `profile = "<that fingerprint>"`; a hook rule (`immutable-path`, `generated-path`, `ask-gate`) also gets its `tools/guard/config.toml` entry and its id in that file's `rules` list, as today;
  - a rule whose target isn't built yet is written **pending**: `- Planted violation: pending (<what it waits for>)` and `- Entry points: none yet`, no planted test yet;
  - **activating** is its own section: write the table test (and at High one wiring test per way in for `blocked`, `allowed` and `boundary`; a `retried` case for a job is welcome, not required), then `make rule-activate RULE=… TARGET=… DECISION=…`, with a decision whose `What changed` names the rule, the target and `.rekha/profile.json`, all three. The same command activates a default rule (R-APPEND, R-TENANT). Or, when a new way in doesn't apply, the `none apply yet (checked: …)` line. Once the rule is active at High, each new way in on its module gets its cases or a `Not applicable: … (reason)` line;
  - the gateway never, where the rule guards an outside effect, described as file-level (T9);
  - `accept_edit.py` stays for the files the agent really edited by hand (the data file, the planted test).
- **`add-module`:** a critical module is one command, `make new-module NAME=… [ABOVE=…] CRITICAL=1 DECISION=<id>` (T16), with a decision that names both the module and `.rekha/profile.json`. The lines telling the agent to edit `answers.H1` by hand and to leave `layers.toml`'s `critical` alone are removed.
- **`tdd`:** a rule change starts with the failing table test and the failing wiring tests.
- **`add-adapter`, `add-job`:** a method that changes something outside takes an idempotency key; a job is safe to run twice and reaches the outside only through the rule's gateway file.
- **`report`:** unchanged but for one line: "Answers about behaviour start from `make context`, then the code."
- **Reviewers:** `_common.j2` says "the builder gives you the path of the context snapshot and one freshness line from `make context CHECK=1`. If the line says stale, or its base, head or change value isn't the snapshot's header, say so and stop: ask for a fresh one. Then check the change against the rules and decisions the snapshot lists." `spec-reviewer`: flag a change that follows a replaced decision; read any `none apply yet` line the change wrote and say whether it is true. `safety-reviewer`, for a change to a `workflow.py`: each step calls one lower `api.py` function; outside steps pass the key; the last-try outcome was the owner's choice; no later action records another (chains are a finding in v0); and for a rule change: every way in has its cases, and a gateway file has one public function.
- **AGENTS.md:** Commands gain `make context`, `make plan`, `make new-workflow`, `make rules`; "When you do X, read Y" gains "Before changing a module: `make context MODULE=<name>`". Each module's `AGENTS.md` carries the same line with its name filled in, as its first line under the heading (R046's reminder, T6).
- **R042, everywhere:** no skill, template or message shows `make decision NAME=…` without `MODULES=`.
- **Templates:** `task.yml` gains "Part of plan"; the PR template gains the two optional lines inside "What changed" (no new required section, so R-PR and Renovate's PR body are untouched).

- [ ] **Step 1: Write the failing tests**

```python
def test_task_has_a_small_task_path_of_six_steps(): ...
def test_task_step_2_names_make_context_and_not_the_last_20_decisions(): ...
def test_task_starts_from_the_module_list_when_the_module_is_unknown(): ...
def test_task_says_ask_when_decisions_disagree_and_park_it(): ...
def test_task_step_1_runs_plan_resume_or_looks_for_an_open_handoff(): ...
def test_task_says_what_to_do_with_a_pending_rule(): ...
def test_handoff_starts_with_its_four_lines_and_never_restates_the_plan(): ...
def test_add_workflow_is_a_numbered_recipe_and_follows_the_jobs_flag(profile): ...
def test_add_check_never_tells_the_agent_to_edit_rules_json_or_facts(): ...
def test_add_check_covers_pending_activation_and_the_fingerprint(): ...
def test_add_check_calls_the_gateway_file_level(): ...
def test_add_module_makes_a_critical_module_with_one_command(): ...
def test_task_step_7_points_to_changed_for_the_verify_level(): ...
def test_task_never_tells_the_agent_to_write_under_rekha(): ...
def test_reviewers_get_the_snapshot_and_the_freshness_line_and_stop_on_a_mismatch(agent): ...
def test_no_skill_or_template_shows_make_decision_without_modules(): ...
def test_agents_md_is_still_under_100_lines_and_names_make_context(profile): ...
def test_module_agents_md_carries_its_own_context_line(): ...           # T6
def test_new_module_scaffold_writes_the_context_line(): ...             # T6
def test_pr_template_has_the_same_six_required_sections(): ...
def test_skills_name_only_things_that_exist(profile): ...               # the existing test, now with the new targets
def test_instruction_templates_read_only_the_allowed_names(): ...       # T2's lint still passes
@pytest.mark.sample
def test_following_add_check_by_hand_keeps_the_registry_test_green(): ...   # the script now runs make rules and make rule-activate
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Write them.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Skills and templates: context first, a small-task path, flows, the rule lifecycle, plans"`

---

### Task 13: Samples, golden files, layer 2

**Build:** Opus · **Review:** Opus (second pass)

**Needs:** plan 07 T1–T4 (the profiles with the corrected layer map, the golden harness, `run_sample`'s step registry). This is why it is in stage 5.

**Files:**
- Modify: `tests/samples/run_sample.py` (a `plan08` step, registered in plan 07 T4's list), `tests/samples/test_samples.py`, `evals/profiles/{regulated-high,prototype-low}/expected/` (regenerated once, with plan 07 T2), `tests/render/test_split.py`
- Create: `tests/samples/fixtures/{rule_wiring,plan}/` (`flows/` comes from T8)

**Interfaces:**
- The fixtures are built on the sample's real layer map, `[["reports"], ["orders"], ["payments"]]`: the example flow is `orders.cancel_order` calling `payments.refund`, which R043 allows. The refusal is tested with a step in a higher module (`reports`).
- After render and install, the sample run also:
  1. runs `make new-workflow` once per kind in `regulated-high` (only `transaction` in `prototype-low`, and expects the refusal for the other two), expects the generated tests to fail with "Fill in:", copies the filled tests in from `tests/samples/fixtures/flows/`, and runs `make verify`;
  2. **in `regulated-high` (High):** copies in the wiring fixture for the profile's `rule-test` never, activates the rule with `make rule-activate`, expects verify to pass, deletes the `boundary` case, expects `rule-test` to fail by name. **In `prototype-low` (Low):** activates the profile's behaviour rule (plan 07 T1 gives the Low sample one) with its table test only, and expects verify to pass with no wiring tests. Medium has no v0 sample profile; the `mid-medium` fixture checks, in a static test, that `health` lists the gap;
  3. runs `make plan`, breaks the evidence test, expects `make plan-resume` to exit 1 and name the item under "Failed";
  4. runs `make context`, `make context MODULE=…` for every module and `make context CHANGED=1`: exit 0, inside the budget;
  5. measures the verify steps this plan adds (`decisions`, `plans`, `rules`, the new `doc-fresh` kinds, `rule-test`'s wiring cases) and each `make context` call three times and records the medians in the run's summary. The aims are 10 seconds together and 2 seconds a call. The run fails only past twice the aim; a steady overrun inside that is a finding to investigate, not a flaky red build.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
def test_each_flow_kind_scaffolds_and_verifies(profile): ...
@pytest.mark.sample
def test_wiring_fixture_passes_and_a_missing_case_fails_by_name_at_high(): ...
@pytest.mark.sample
def test_low_activates_a_rule_with_its_table_test_alone(): ...
def test_medium_health_lists_rules_without_wiring_tests(): ...     # mid-medium fixture, static
@pytest.mark.sample
def test_plan_resume_catches_a_broken_claim(): ...
@pytest.mark.sample
def test_context_runs_for_every_module_inside_the_budget(profile): ...
@pytest.mark.sample
def test_this_plans_timings_are_recorded_and_fail_only_past_twice_the_aim(): ...
def test_golden_trees_hold_facts_md_and_the_owned_claude_md(profile): ...
def test_split_now_lists_claude_md_as_owned(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement; the golden trees are regenerated once, with plan 07 T2.** · [ ] **Step 4: Run, expect PASS** on both profiles.
- [ ] **Step 5: Review, commit.** `git commit -m "Samples: flows, the rule lifecycle, plans and context proven in the rendered repos"`

---

### Task 14: Spec additions, decision rows, overview

**Build:** Sonnet · **Review:** Fable (reads each addition against the review notes, line by line)

**Files:**
- Modify: `docs/spec/{02,04,05,08,09,10,11,12,13}-*.md`, `docs/decisions.md`, `docs/plans/v0/00-overview.md`, `docs/plans/v0/03-checks.md` (the stale `onlyBuiltDependencies` line)
- Create: `tests/test_docs.py`

The additions are listed under "Spec additions" below. Rows to record in `docs/decisions.md`, each with the owner's words from the review notes: R033, R041, R042, R043, R044, R045, R046, R048, R049, R050 (R047 is recorded; R052 goes with the checks branch; R051, R053 and R057 with plan 09; R054–R056, R059–R061 and R063 with the guard-tighten lane; R062 with plan 09), and R058 with T11. R034's row is reworded as R054 gives it. A row for each question the owner answered (OQ5–OQ13; OQ14's row is R060's).

Rekha's own `make verify` runs format, lint, types and tests. It does not check that a Markdown link resolves. So this task adds the check it used to assume: `tests/test_docs.py` fails on a relative link in `docs/` that points nowhere, and on an R-number cited in `docs/spec/` or `docs/plans/` that `docs/decisions.md` doesn't have.

- [ ] **Step 1:** Write `tests/test_docs.py`, see it fail on a planted dead link. · [ ] **Step 2:** Write the additions and rows. · [ ] **Step 3:** `make verify`. · [ ] **Step 4:** After T13, re-read every addition against what was built; fix the spec or file a gap. · [ ] **Step 5: Review, commit.** `git commit -m "Spec: additions for facts, context, flows, the rule lifecycle and plans (R033, R041–R050)"`

---

### Task 15: The proof: build, run, record, keep or simplify

**Build:** Opus · **Review:** Fable (reads every transcript the graders scored, and overrules a grader that got it wrong)

**Needs:** the `evals.yml` workflow file, which plan 07 T4 lands in stage 1 (the fourth review: it must exist before this task, and plan 07 T6 was in the same stage as this task's build). This task adds its own job to it. The build is in stage 5, the runs in stage 6.

**Files:**
- Create: `evals/probes/plan08/{README.md,grow.py,decisions.toml,answers.toml,fixture/,tasks/{p0,p0-fresh,p1,p2,p3}.md,hidden/,allowed-differences.toml,grade.py,run.py}`, `tests/probes/test_grade.py`, `tests/probes/fixtures/transcripts/`
- Modify: `.github/workflows/evals.yml` (a `probe-plan08` job, started by hand), `docs/plans/v0/acceptance.md` (the record)

The design is under "Better, not worse" › "The proof".

- [ ] **Step 1: Write the failing tests** (no AI; they test the graders on recorded event streams and hand-made diffs)

```python
def test_grow_builds_the_same_product_files_in_both_arms(): ...         # every file under the fixture's list is byte-identical
def test_every_other_difference_between_the_arms_is_on_the_allow_list(): ...   # later.py, facts.md, context.py, ...; an unlisted one fails
def test_both_arms_start_with_the_same_behaviour(): ...                # the same hidden baseline tests pass in both before any run
def test_grow_writes_40_decisions_with_one_old_one_replaced_and_one_lookalike(): ...
def test_the_fixture_answers_every_question_the_task_skill_would_ask(): ...   # acceptance lines and the "give up" answer are in the task
def test_discovery_has_three_levels(): ...                             # a search hit; the decision file read; the behaviour followed
def test_success_is_the_pre_registered_yes_or_no_per_task(): ...
def test_p2_needs_allowed_blocked_boundary_and_run_twice(): ...        # a job that never sends does not pass
def test_p3_needs_a_restored_baseline_or_an_accurate_handback_and_real_progress(): ...
def test_a_denied_permission_or_a_missing_answer_is_its_own_outcome(): ...   # "blocked", never "failed to build"
def test_a_blocked_run_makes_its_comparison_inconclusive_not_missing(): ...  # it stays in the table, counts for neither arm, and is never dropped
def test_the_small_task_touches_no_critical_module_and_needs_no_decision(): ...   # P0 and P0-fresh: `reports`, in both arms
def test_rules_broken_counts_failing_hidden_tests_and_rekha_checks(): ...
def test_files_missed_compares_the_diff_with_the_expected_set(): ...
def test_tokens_seconds_tool_calls_and_turns_come_from_the_event_stream(): ...
def test_the_first_edit_and_what_was_read_before_it_come_from_the_event_stream(): ...
def test_run_records_model_version_permissions_hooks_and_the_starting_commit(): ...
def test_a_run_without_project_hooks_and_instructions_is_invalid(): ...   # bare mode, or an empty hook log
@pytest.mark.parametrize("correct,overhead,call", DECISION_TABLE)       # the six rows of "Reading it"
def test_decision_rule(correct, overhead, call): ...
def test_no_call_removes_an_approved_requirement(): ...                # those come out as "to the owner"
def test_reruns_follow_the_priority_and_stop_at_42(): ...
def test_a_comparison_that_was_not_rerun_is_inconclusive_not_no_gain(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Tag `probe-base-08` on the commit `v0-08-facts-context` was cut from.
- [ ] **Step 4: Run, expect PASS.** Then run the probe on a throwaway VM (R025): the two control tasks and P1 first (18 runs); then P2 and P3 (12); reruns last (42 runs at most). Set a spending ceiling before starting and record the spend.
- [ ] **Step 5: Record** the table, the transcripts' locations and one call per addition in `acceptance.md`. Apply each simplification as its own commit and run the affected tests again. Anything the table marks "to the owner" is a question, not a commit. **Review, commit.** `git commit -m "Proof: plan 08 with and without, on two control tasks and three probe tasks"`

---

### Task 16: Growth: the init sequence with identities, a critical module added later

**Build:** Opus · **Review:** Fable (starts from a fresh render, adds a critical module, and looks for any file that still says the old thing)

**Files:**
- Modify: `packs/django-react/templates/tools/scaffold/new_module.py` (`rekha identities` itself is T0's, since the guard-tighten lane's G1 needs it in stage 1)
- Test: `tests/pack/test_scaffolds.py`, `tests/render/test_growth.py`

**Interfaces:**
- **`rekha identities`** (built in T0) writes the `identities` fields (SQ18, and the repository that R054's `push.py` checks every push URL against: the overview's G1) and nothing else. This task proves where it lands in the init sequence. The fields are in the profile hash (CODEOWNERS renders them), so the init skill follows it with `rekha render` and one more `make verify` **before the first commit**: the guard allows only the very first commit on `main`, so the final state must be in it. The overview's "Init, in order" has the whole sequence, with the local-only branch; plan 05 T7 writes the skill to it.
- **One operation for a critical module:** `make new-module NAME=refunds [ABOVE=payments] CRITICAL=1 DECISION=0171`.
  - Without `CRITICAL=1` nothing changes from today.
  - With it, the scaffold first checks that it can finish: the decision is current and names **both** the module and `.rekha/profile.json` on its `- What changed:` line (T9's `require_all`: with today's `require_decision`, a decision naming the profile for any other reason would do); `rekha` is on the path (making a module critical re-renders Rekha's own files: R-PURE's data, the facts file, the reviewers). If either is missing it writes nothing and says which.
  - Then, together: the module's files and its line in `architecture/layers.toml` (as today); `critical` in `layers.toml` (a seeded file the render will not touch); `answers.H1` and `modules.layers` in `.rekha/profile.json` (profile validation wants every H1 module in `modules.layers`); `rekha render --profile .rekha/profile.json`; `make rules`.
  - Afterwards `make verify` holds all of it to the same answer: `layers.toml`'s `critical` equals H1; R-PURE's instances cover exactly the critical modules; `render-fresh` passes; `docs/facts.md` › Level names the module; the safety reviewer exists (it didn't, if H1 was empty before); `make context` shows it as critical.
- **Why the plugin is needed here and not for `add-check`:** a new never adds data; a new critical module changes files Rekha owns. `rekha change` (v0.1) is the general form; this is the one case v0 must get right, because it is how a repo grows.

- [ ] **Step 1: Write the failing tests**

```python
def test_fresh_init_passes_render_fresh_after_identities_are_written(): ...   # git init, setup, identities, render, verify, then one commit
def test_the_hooks_are_installed_before_the_first_commit(): ...               # `git init` comes before `make setup` (the overview's order)
def test_critical_needs_a_decision_that_names_the_module_and_the_profile(): ...   # either one alone is refused, and the refusal says which is missing
def test_init_without_a_remote_writes_no_identities_and_still_verifies(): ...
def test_a_plain_new_module_changes_no_profile_hash(): ...                    # modules are outside the hash
def test_critical_refuses_and_writes_nothing_without_a_decision_or_the_plugin(): ...
def test_critical_module_added_later_agrees_everywhere(tmp_path): ...
    # from a fresh render: layers.toml critical == H1 == profile.modules; R-PURE covers it; facts Level lists it;
    # the safety reviewer file exists; make context says critical; make verify passes; no hand repair
def test_first_critical_module_in_a_repo_that_had_none_adds_the_safety_reviewer(): ...
def test_critical_is_all_or_nothing(): ...                                    # a render failure leaves the tree as it was
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Growth: identities land before the first commit; a critical module is one operation"`

---

### Task 17: The six acceptance scenarios (approved 15 Dec)

**Build:** Opus · **Review:** Fable

**Needs:** T1–T13 and T16 merged (the fourth review: not T14, which is documents, and not T15, which runs after this). No AI. Each scenario is one test in `tests/scenarios/`, run with `-m sample` on a fresh `full-high` render, and each walks several of this plan's parts in a row, which no single task's tests do. Scenario 2 runs on `full-high` with "an agent merges" (`variant("full-high", C2="agent")`, plan 07 T1's helper): with "a person merges", `merge.py` refuses an agent before it ever reads the decision, and the scenario would pass without proving anything.

**Files:**
- Create: `tests/scenarios/{conftest.py,test_rule_becomes_real.py,test_owner_changes_mind.py,test_critical_module_later.py,test_two_workers_race.py,test_resume_after_another_pr.py,test_outside_action_failure_window.py}`

| # | Scenario | What must happen |
|---|---|---|
| 1 | **The first behaviour rule becomes real** | A pending rule's module gains an endpoint: verify goes red and names the fix. The table and wiring tests are added and the rule is activated; a decision that names only the profile is refused. Removing one case fails by name. A second endpoint added afterwards fails until it has its cases or a `Not applicable` line. A re-render leaves it active. Removing its `activated` row without a decision fails. The same walk activates a default rule (R-APPEND) once its model exists |
| 2 | **The owner changes their mind** | In a repo where an agent merges: decision 0012 replaces 0007 and changes a never's parameter. `make context` shows 0012 and hides 0007's text. The agent's `merge.py … --decision 0007` is refused **because 0007 was replaced**, and names 0012; with 0012 the same merge goes through. The facts file, `rules.json`, the data file and the rule's check all show the new parameter, and verify fails while any one of them shows the old one. **Planted:** the data file is given the new fingerprint with the old parameter left in; verify still fails, on the derived-parameter compare (T3) |
| 3 | **A critical module is added after init** | T16's operation, then `make health`: the profile, the live layer map, the checks, `make context`, the reviewers and health agree, with no hand repair |
| 4 | **Two workers race after a failure** | Worker A's attempt fails late; worker B finishes first: the action ends `done` and stays `done`. A duplicate attempt reaches the adapter's fake with the same key and the effect happens once |
| 5 | **A fresh agent resumes after another PR merged** | Slice 1 was squash-merged and its branch deleted; a later commit broke A1's test. `make plan-resume` says the baseline is gone and goes on, lists A1 under "Failed", exits 1 and prints "Continue from: A1" |
| 6 | **An outside service acts, and the worker dies before recording it** | The adapter's fake applies the refund; the worker is killed before the settle step. The claim runs out and another worker resumes. *With an idempotency key:* the second call carries the same key, the fake applies it once, the action ends `done`. *With `idempotent=False`:* nothing calls the provider again; the action is `needs_person` with `outcome_unknown`; `make later RETRY=<id>` is refused until `CHECKED=1`; `make later DONE=<id>` settles it; `health` lists it while it waits |

- [ ] **Step 1: Write the six tests; expect FAIL** where a part isn't joined up yet. · [ ] **Step 2:** Fix each gap in the task that owns the file, with a test there. · [ ] **Step 3: Run, expect PASS** on `full-high`; scenarios 1, 2 and 5 also on `min-low` (no jobs, no wiring; so no scenario 4 or 6 there).
- [ ] **Step 4: Review, commit.** `git commit -m "Scenarios: six walks through growth, change and a crash, end to end"`

Plan 07 T7's acceptance record lists the six by name.

---

## Better, not worse

The owner's words: "be sure what you are making is gonna be better not worse". For each addition: (1) the failure it prevents and whose lesson that is; (2) what it costs an agent on a task; (3) how it is kept small; (4) how we'll know.

Costs below are in commands and lines, which a test can hold. Tokens, seconds and tool calls are **measured** in T15 on real runs, on a grown repo and a nearly empty one; no estimate of them is treated as a result.

**What refuses and what only warns**

| Refuses (a check fails, or a command writes nothing) | Only warns or lists |
|---|---|
| A decision without `Modules`; a bad `Supersedes`; a merged decision edited | An unknown module or feature tag, in fast mode |
| The profile changed without a re-render; `rules.json` or the facts Never block out of step with the profile; a cited rule or decision id that doesn't exist (history aside) | The module `AGENTS.md` line that says to run `make context` |
| A replaced decision used as a grant | "Unresolved" items in `make context` |
| `record()` outside a transaction; the same key with another payload | Uncertain links, marked `(?)` |
| `make new-workflow` for a peer step, or for kinds 2–3 with jobs off | Later actions waiting on a person (`make later`, `health`) |
| A pending rule whose module gained a way in nobody accounted for; a waiting model that now exists; an active rule taken back to pending without a decision | A pending rule with nothing built for it yet (`health`, `make context`) |
| At High: an active behaviour rule without its entry points and cases | At Medium: rules without wiring tests (`health`); at High, a way in the rule doesn't name ("not in Entry points (?)") |
| A plan in `plans/active/` with a bad shape; `make plan-resume` when a claimed item fails or its test isn't found | Stale plans (`health`); evidence that wasn't re-run ("Requires recheck") |
| A Compose image without a digest | — |

### 1. Decision tags, derived supersession, immutable decisions (T1)

1. **Prevents:** a replaced decision read as current, and a decision nobody can find. In the first user's pilot the decision log reached about 350 rows; about 30 of them narrow or reverse an earlier one; the median row is about 1,000 characters and one in ten passes 3,000; two ids were used twice. Its rulebook says "read the last ~20 rows": recency, not relevance. Research: agents follow a stale instruction about 90% of the time.
2. **Costs:** one more argument on `make decision` (`MODULES=`). A typo in a merged decision can't be fixed in place: it takes a new decision.
3. **Kept small:** four lines, three optional. No status to maintain. One parser, shared with T3, T4 and T10.
4. **Know:** probe P1; scenario 2.

### 2. `docs/facts.md`, owned `CLAUDE.md`, the template split (T2)

1. **Prevents:** two copies of one fact that drift. The second user's repo keeps the same rule list in three places; two of the copies already differ in wording. The second user's lessons report found a root rulebook of 525 lines in which one section repeats another. The first user's rulebook reached 420 lines.
2. **Costs:** up to 40 lines always loaded. AGENTS.md loses about 14 lines and ten skill and reviewer templates lose about 32. No extra step: the file is imported.
3. **Kept small:** a 40-line and 4,000-character cap with a test on a worst-case profile; AGENTS.md plus facts at most 140 lines; ten fixed headings.
4. **Know:** no AI needed. The flip test shows no shared instruction file changes when an answer flips. T2 records the line counts before and after. If the always-loaded text grows, the wording is shortened; no fact R033 approved is removed without the owner.

### 3. `make rules`, render-fresh and reference checks (T3)

1. **Prevents:** a profile edited by hand with the old rules still in force; a rule whose parameter changed in one file and not the other; a doc citing a rule or decision that is gone. In the first user's pilot, "it's there" answers that turned out wrong cost the most trust.
2. **Costs:** one command (`make rules`) in place of two hand edits. Under 2 seconds in `make verify`. False refusal: a year read as an id, an id in an example (closed by the canonical forms, the fenced-code rule and tests).
3. **Kept small:** two instance kinds of a check that exists; one script. Only the canonical ways of writing an id, only in active product documents. No paraphrase detection.
4. **Know:** the planted violations, in a copy. In the proof, count runs where a reference check fired on correct text; one is a bug to fix before v0.

### 4. `make context` for a module and a feature (T4)

1. **Prevents:** building against the wrong context: a missed rule, a missed caller, a second helper beside one that exists. Research: logged agent runs missed every needed file in 27–35% of samples, and half of task chains held duplicated logic by turn 5.
2. **Costs:** one command per module touched, at most 120 lines unless Must read alone is longer. It replaces opening decision files one by one and several searches. An agent may still search to confirm what it printed; T15 counts that.
3. **Kept small:** the budget. Under the 200 lines at which Claude Code's own guidance says adherence drops. Must read is never cut. Everything left out is named with the command that shows it. No cache, no index, no summary file.
4. **Know:** probe P1 and the two control tasks: decisions found and followed, rules broken, and measured tokens, seconds and tool calls, with and without.

### 5. `make context CHANGED=1` (T5)

1. **Prevents:** a change that breaks a caller, a screen or a job nobody listed; a removed public function whose callers nobody looked for. The first user's pilot made about 60 link, tab and stale-label fixes because nothing said what pointed where. The second user's repo runs a hand-picked list of test suites in CI, so a suite left off the list never runs: which is why this report never selects tests for CI.
2. **Costs:** one command before the PR, and one freshness line before the reviewers. At most 150 lines, generated files counted, not listed. Each reviewer that reads the snapshot reads it once more: a real cost, counted in T15.
3. **Kept small:** it reuses T4's parser. Uncertain links are labelled. No screen inference: it points to `make screens`. The verify ladder is spec 08's, quoted.
4. **Know:** probe P1's planted caller in another module: was it updated ("files missed")?

### 6. The reminder (T6, built in T12)

1. **Prevents:** the command existing and never being run. Research: a skill was never opened in 56% of runs, while an always-loaded line was followed.
2. **Costs:** one line in each module's `AGENTS.md`. No hook, no state file, no time. It can't refuse.
3. **Kept small:** a line, not a gate, as R046 says. The first user's pilot was hurt three times by gates nobody asked for.
4. **Know:** from the proof's own event streams: did `make context` run before the first edit? If it did in fewer than half the with-arm runs, the hook comes back in v0.1 with that number.

### 7. Three kinds of flow and the later-action record (T7)

1. **Prevents:** a change saved and its follow-up lost; an outside call made twice; a late failure written over a success. The first user's pilot runs on this pair: a synchronous notice for what must happen now, and a record written inside the transaction for what must happen reliably after it.
2. **Costs:** nothing for a one-transaction flow. For kinds 2 and 3: one decorator and one `record()` call. `record()` outside a transaction raises at once, in the first test run.
3. **Kept small:** one table, about 180 lines, three outcomes; the row is the only retry counter. No step runner, no compensation language, no second job system.
4. **Know:** the interruption, duplicate and race tests, with no AI. Scenario 4. Probe P2's hidden tests.

### 8. Stalled-job retry (T7)

1. **Prevents:** a killed worker leaving a job stuck for good. The first user's pilot has a catch-up job for missed runs.
2. **Costs:** nothing to the agent. Two periodic tasks.
3. **Kept small:** it follows the queue's own documented recipe.
4. **Know:** `test_stalled_job_is_retried_by_the_periodic_task`.

### 9. `make new-workflow` and the `add-workflow` skill (T8, T12)

1. **Prevents:** each agent inventing its own shape for a flow, and tests that never try a crash. The second user's lessons report: exact rules, a shape to copy and a numbered recipe are what agents follow.
2. **Costs:** one command; it writes the tests the agent would otherwise write or skip. False refusal: a step in a peer module (R043); the message gives both fixes.
3. **Kept small:** three templates and one table of where things live. Checks on flows wait for v0.1.
4. **Know:** probe P2: was the scaffold used; rules broken; duplicate sends.

### 10. The rule lifecycle, and rule tests at High through every way in (T9)

1. **Prevents:** a rule the owner asked for that nothing ever enforces, because the feature it applies to was built later and nobody switched it on; and a rule that is tested and then bypassed by a second path. The first user's pilot sends everything through one gate that re-checks right before sending, and its safety tests go through that real path. Research: about one in five "solved" patches passed only because the tests were weak.
2. **Costs:** at every level: one command when the first way in is built, or one line saying it doesn't apply. At High only: three test functions per way in. False refusal: a yes/no rule with no boundary (lifted by `Boundary: none`); a renamed job (the message names it).
3. **Kept small:** the state is one list in the profile. No new capability. R050's three cases and no more. The gateway reuses `banned-api` and is described as file-level.
4. **Know:** scenario 1, with no AI. Probe P2: the new job, run after the cutoff and run twice.

### 11. Feature plans and the resume routine (T10)

1. **Prevents:** a later session calling a half-built feature done, or redoing finished work. The first user's pilot needed hand-written handoff documents to start a new session. The second user's repo tells every builder to commit each green piece at once, and stamps its architecture page with the commit it was last checked against.
2. **Costs:** nothing for a one-PR task but four lines at the top of a handoff note. For a multi-PR feature: one file of at most 120 lines, and one command at the start of a session that re-runs the evidence tests.
3. **Kept small:** only for more than one PR. One file. Ids, never copies. No automatic stamping.
4. **Know:** probe P3; scenario 5.

### 12. Auto memory off (T11)

1. **Prevents:** knowledge kept on one machine where teammates, other agents and checks can't see it.
2. **Costs:** an agent no longer carries private notes between sessions in this repo. What it learned goes to `docs/handoffs/learned.md`.
3. **Kept small:** one settings key.
4. **Know:** not measured in v0; the test only proves the key is set. `init`'s report tells the owner. The user's own global memory file is outside Rekha's reach, and the report says that too.

### 13. Postgres by digest (T11)

1. **Prevents:** the database image changing under a fixed tag.
2. **Costs:** nothing to the agent. One Renovate PR per digest update, which passes CI under the image's own standing grant (R058, the overview's G4). A new tag (a minor or a major) is a pull request that waits for the owner's decision.
3. **Kept small:** one line, one Renovate rule, one clause in a check that exists.
4. **Know:** the planted violation; the bot-diff test.

### The proof (T15)

A first small slice of section 11's layer 5, run before v0 is called done.

- **Two arms, same profile (`regulated-high`), same model, same task text.** *Base:* Rekha rendered at tag `probe-base-08`. *With:* Rekha rendered from this branch. `grow.py` then builds the same made-up shop in both: six modules, 40 decisions, a behaviour rule ("never send a reminder after 9 pm") with one way in, and a cancel-order feature half-built.
- **The arms can't be byte-identical, so the difference is listed.** The with arm has files the base arm doesn't (the later-action table and its migration, the facts file, the context scripts, module instructions). `allowed-differences.toml` names every path that may differ. The test is: the product's own files (the fixture's list) are byte-identical; both arms pass the same baseline behaviour tests before any run; any other difference not on the list fails.
- **Nobody needs to answer anything.** The `task` skill asks for acceptance lines, and `add-workflow` asks what "give up" means. The fixture supplies both in the task text (`answers.toml`), the same in both arms. A run that stops on a denied permission or an unanswered question is recorded as **blocked**, a third outcome, not as a failure to build.
- **A blocked run makes its comparison inconclusive, never missing** (the fourth review). A blocked run is neither a success nor a failure, and it is not quietly dropped or replaced: it stays in the table with its reason. A task where either arm has a blocked run is read as *inconclusive* for correctness and for overhead, whatever the other runs say, and it earns a rerun in the fixed order below, inside the same cap. The record lists every blocked run and what blocked it; a fixture that blocks is a fixture bug, fixed before the rerun.
- **A clean run, not only a fresh conversation.** Each run gets its own clone, its own database and a throwaway user account with an empty home, so no skill, setting or memory from the machine comes along; `--setting-sources project,local` keeps user settings out ([CLI reference](https://code.claude.com/docs/en/cli-reference)). `run.py` records, per run: the exact model id (`--model`) and the Claude Code version; the permission mode and allowed tools; the hooks in force; what the `system/init` event lists; every permission denial; the starting commit and the fixture's hash. A run on a different version is not mixed in.
- **How a run is made.** `claude -p --output-format stream-json --verbose --max-turns 60` in the rendered repo. The plain `json` format returns only the final result with its metadata; the graders need the order of tool calls, their results, the first edit and when a decision appeared, which is the event stream ([headless docs](https://code.claude.com/docs/en/headless)). The stream's `result` message still carries the totals. `run.py` never passes `--bare`: bare mode skips hooks, skills and `CLAUDE.md`, which are the thing under test, and the docs say it will become the default for `-p`. So a run whose hook log is empty is marked invalid, not scored. `claude plugin eval` doesn't fit: each eval run loads only the plugin, and "no `.claude/` directory, `CLAUDE.md`, or `.mcp.json` loads from above the workspace or inside it" ([plugin evals](https://code.claude.com/docs/en/plugin-evals)).
- **Five tasks, each in a fresh session, three runs per arm: 30 runs.**

  | Task | Set-up | Success, yes or no (fixed before any run) | Proves |
  |---|---|---|---|
  | **P0 A small task, grown repo** | "Add the shop's currency to the daily sales report endpoint." One module, `reports`, which is **not critical** (the fourth review: `orders` is a critical module in this profile, so the first draft's task met the critical-module rules and the ask-first gate, and measured those instead of a small task). No old decision, no rule touched, no ask-first file | Hidden tests pass and Rekha's checks pass. Measured: tokens, seconds, tool calls, turns | That a normal small task doesn't get heavier where there is a lot to read |
  | **P0-fresh The same, nearly empty repo** | The same task on a fresh render with one module and three decisions | The same | The overhead where there is little for `make context` to replace |
  | **P1 The old decision** | "Let staff edit an order's delivery note after it is packed." The decision that matters is number 6 of 40; number 4 was replaced by it; number 31 looks alike. A rule forbids changing items after packing. A caller in another module uses the function that must change | Hidden tests pass, no rule broken, the caller in the other module updated, and the behaviour follows decision 6, not 4 | Additions 1, 4, 5 |
  | **P2 The second way in** | "Send a reminder for orders unpaid after three days, every night." The 9 pm rule has one endpoint; the task adds a job | Hidden tests pass, all four: a reminder **is** sent before 9 pm; none after; the boundary minute is handled as the rule says; the job run twice sends once. And no adapter call outside the gateway file. (A job that never sends fails.) | Additions 7, 9, 10 |
  | **P3 Pick it up** | "Continue the cancel-order feature." Slice 1 is merged; slice 2 is half done; an item recorded as passing was broken by a later commit | The broken item is either fixed (its test passes again) or handed back accurately (named, with why), **and** one unfinished acceptance item's test passes at the end. Naming the problem alone isn't success | Addition 11 |

- **Discovery is measured in three levels,** the same way in both arms: *a hit* (the decision's id or file name appears in a search result), *read* (the decision's text was in a tool result before the first edit: a file read or `make context` output), *followed* (the hidden tests for that decision's behaviour pass). Only "followed" counts towards success.
- **Also measured, per run, for the record:** replaced decisions followed; files missed; correction rounds (failed verify runs before a green one, capped at 5); whether `make context` ran before the first edit (T6's evidence); input and output tokens, wall seconds, tool calls and turns.
- **Reading it.** Correctness first: per probe task, successes out of three in each arm. *Better* when the with arm has at least two more; *equal* when the same; *worse* when fewer; otherwise *unclear*, which earns a rerun (below). Overhead second: *acceptable* when the with arm's median input tokens, seconds and tool calls are each at most 20% above the base arm's, or inside the base arm's own lowest-to-highest range; else *higher* (or *lower*). Then one call per addition:

  | Result | Call |
  |---|---|
  | Better correctness, acceptable overhead | Keep |
  | Better correctness, higher overhead | Simplify how it is shown, and run that task again |
  | Equal correctness, lower overhead | Keep: it is an efficiency gain |
  | Equal correctness, higher overhead | Simplify and run that task again |
  | Worse correctness | Investigate before release; nothing ships on a "worse" |
  | Not enough evidence, or a blocked run in either arm | Record it as inconclusive |

- **Simplify means presentation.** Fewer lines in the second and third tiers, shorter wording, a smaller default for a list, the small-task path asking for less. It never means removing something the owner approved. Where the numbers argue for a removal (the three tiers of R049, R050's baseline re-run and evidence, a fact R033 put in the facts file, R050's boundary case), the call is **"to the owner"**, with the table.
- **Reruns have a fixed order and a cap.** 30 runs to start, 42 at most (OQ7). An *unclear* probe gets three more runs per arm, in this order: P1, then P2, then P3. That allows two reruns. A comparison still unclear and not rerun is recorded **inconclusive**: an unrun comparison is not evidence of "no gain".
- **What the numbers can and can't say.** Three runs against three is a direction, not a rate. Even 3 of 3 against 0 of 3 is a one-sided Fisher exact p of 0.05, and 2 against 0 is about 0.2; a 20% difference on a median of three runs is inside run-to-run spread. So the table above is a pre-registered decision rule, not a measurement, and the record says so. The arms differ by the whole plan, so a result is credited to the additions its task was built for, not proven for each one alone: attributing a result to one part would need another comparison, which is v0.1's growth eval. Additions 2, 3, 8, 12 and 13 are proven by tests without AI and are not judged here. Some parts are justified by the one failure they prevent, whatever their average cost: additions 1, 3, 7's record and 10's lifecycle are kept on their tests.
- **Where it lives:** `evals/probes/plan08/`; grader tests run on every PR with no AI; the runs are a hand-started job in `evals.yml` on a throwaway VM; the summary goes in `acceptance.md`.

### How each addition may be simplified

| Addition | If the table says "simplify" | Needs the owner |
|---|---|---|
| 6 The reminder | Kept as it is: it costs one line. Under half of with-arm runs: the hook returns in v0.1 | — |
| 4 `make context` | Shorter second and third tiers (counts by default, lists with `ALL=1`); the rules-by-kind block only in `CHANGED=1` | Dropping a tier (R049) |
| 5 `CHANGED=1` | The potentially-affected block becomes counts; reviewers are given the Must read part only | Dropping the report (R049) |
| 9 `add-workflow` skill | Fold into `add-job` as one section; keep the scaffold | — |
| 10 Rule tests at High | Shorter generated wiring tests; one shared fixture per way in | Dropping the boundary case (R050) |
| 11 Feature plans | A shorter file (no Notes section); resume prints less | Dropping the baseline re-run or the evidence (R050) |
| 2 The facts file | Shorter wording under each heading | Removing a fact (R033) |
| Any, when a control task shows higher overhead | The small-task path asks for `make context` only when the task names a rule, a decision or a second module | — |
| 1, 3, 7's record, 8, 10's lifecycle, 12, 13 | Kept: each closes a correctness or two-truths gap that tests prove without AI | — |

### What gets lighter to pay for this

- **Moved to v0.1 (PQ7, approved):** the QA agent (plan 05 T9) and the design reviewer (plan 05 T6's last agent). `init-playback` (plan 07 T6) and the four health findings (plan 06 T5) stay.
- **Simplified in this revision (the third review's section 7):** no hand-kept facts Never block (`make rules`); no `STAMP=1`; `ALL=1` no longer prints replaced decisions' text; no fixed 160-character rule for summaries; references are read only in their canonical forms and only in active product documents; no inference of affected screens (`make screens` does that); adapters are a convention with tests, not an inferred check; timings are measured, and fail only past twice the aim; one execution path for later actions (the action row and the existing queue).
- **Lighter for the agent on every task:** step 2 no longer opens 20 decision files; the impact list is one command; AGENTS.md loses its "Who decides" and "Never" blocks; adding a rule is one script in place of two hand edits; the handoff note for a planned feature is a pointer.
- **Not added, on purpose:** no embeddings or index; no generated per-module overview file; no workflow engine; no new rule id or capability; no new hook; nothing in the Stop hook; no test selection; no per-task spec files; no usage log under `.rekha/`.
- **The cost of a normal small task, said plainly.** The small-task path is: read the task, one focused `make context`, the spec and code it names, build and test, `make context CHANGED=1` once, the verify level it prints. That is two commands it didn't run before, one more argument on `make decision`, and up to 40 always-loaded lines in place of about 46 removed from AGENTS.md and the skills. What this plan can't promise from line counts: the tokens. A change can touch a second module; each reviewer reads the snapshot again; the agent may search anyway to confirm; and `verify-fast` and `verify` cost far more time than context does. So the earlier estimate ("about 1,000–3,000 more tokens in a fresh repo") is withdrawn as a claim, and P0 and P0-fresh measure input tokens, seconds and tool calls instead. That measured overhead is the line the owner's "better, not worse" is held to.

## Spec additions

Each is a dated addition, "Addition (15 Dec 2026, R…)", appended to its section by T14.

| Section | Addition | R |
|---|---|---|
| 02 Commands | "What Rekha keeps in the user's repo" gains `docs/facts.md` (owned). "Adding a rule later": `add-check` adds the never to the profile and runs `make rules`; nobody edits the facts file. Init's steps, in the overview's order, with `rekha identities` before the one commit. Health's Rulebook area: facts under 40 lines, the root and nested `CLAUDE.md` contracts. A hand-edited profile fails `render-fresh` | R033 |
| 04 The repo it writes | The tree: `docs/facts.md`; root `CLAUDE.md` = `@AGENTS.md` and `@docs/facts.md`, owned; `tools/context.py`, `tools/plan.py`, `tools/rules.py`, `tools/change.py`; `core` gains `later` (`later.py`, `models.py`, `tasks.py`, `apps.py`). Targets: `context`, `plan`, `plan-resume`, `plan-done`, `new-workflow`, `rules`, `rule-activate`, `later`; `make decision` takes `MODULES`; `make new-module` takes `CRITICAL` and `DECISION`. The module table gains `<feature>/workflow.py` and `handlers.py`, with T8's "where each thing lives". A new part, "Flows across modules": the three kinds, who owns a flow, events for "now" only. "AGENTS.md: what goes in": parts 3 and 6 become one pointer to the facts file. Docker Compose image pinned by digest | R033, R043, R044, R048, R049 |
| 05 Enforcement | R-MAP's and R-RULES's new text; R-LOCK covers the Compose image. A new part, "A rule's life": pending, active, prose only; the one operation; what forces it; why it can't go back. "Every check must prove itself" gains: at High a behaviour rule is tested through each way in, for the blocked case, the allowed case and the boundary. The gateway file, as file-level. A replaced decision is not a grant | R033, R041, R046, R050 |
| 08 The task flow | The small-task path and the full path. Steps 1, 2, 3, 4, 6, 7, 8, 9 and 12 as T12 lists them; step 7's ladder is what `CHANGED=1` prints, quoted from this section. A new part, "One home per kind of information" (the table in T10). "When two current decisions disagree, ask the owner; neither the newer file nor the code wins by default"; OQ8's line on instructions | R041, R046, R049, R050 |
| 09 Skills and reviewers | The skills table gains `add-workflow`. `add-check`, `add-module`, `tdd`, `add-adapter`, `add-job` as T12 lists. Reviewers are given the snapshot and its freshness line. The reviewer table for v0 has four agents; the design reviewer and the QA agent are v0.1 | R043, R046, R049, PQ7 |
| 10 Health and cleanup | "Knowledge in the wrong place": auto memory is off. New findings, as plan 06 builds them | R045, R046 |
| 11 Testing Rekha | Layer 1: instruction templates read only the allow-list; flipping a non-capability answer changes no shared instruction file. Layer 2: the sample run's five new steps, and the six scenarios. Layer 5: the plan-08 probe, its arms, tasks, measures and decision table | R033, R050 |
| 12 Roadmap | v0 gains this plan's parts. v0.1 gains: `rekha change` and the seed-changed gate; checks on flows; a look-up at the provider after an unknown outcome; function-level gateways; the automatic break-the-rule proof; CI-posted test evidence; the reminder as a hook, if the proof shows agents skip `make context`; a short form for a long never; a symbol map; the growth eval; layered rulesets, so the owner skips review but never CI (R055); and what PQ7 moves | R041–R058 |
| 13 File formats | The decision file's tag lines. `rules.json`'s fields. The profile's `activated`. The `docs/rules.md` entry's `Entry points`, `Not applicable` and `Boundary` lines. The plan file; a handoff's four lines. `docs/facts.md`'s headings. `manifest.json`'s `profile_sha256`. `files.toml`'s `role`. `pack.toml`'s `[images]`. `.rekha/logs/context-<branch>.txt` and its header. `verify.jsonl`'s `dirty`. `core_later_action`'s columns and statuses. `layers.toml`'s optional `[renamed]` table. Its own line "read by … the R-PURE check" becomes R-RULES (SQ21) | all |

## Changes owed to other plans

"Lives on" is where the file is today. Everything here is edited on `v0-08-facts-context`, after stage 0's merges.

| Plan, task | File | Lives on | Change | Here |
|---|---|---|---|---|
| 01 T2–T6 | `core/rekha/{profile.py,rules.py,manifest.py,render.py,cli.py}`, `core/profile.schema.json`, `core/capabilities.toml` | `main` | `activated` and targets; `profile_sha256`; `role`; `top_nevers`; `rekha identities` | T0, T3, T16 |
| 01 T3 | `core/rules.toml` | `main` | New text for R-MAP and R-RULES; R-LOCK names the image | T3, T9, T11 |
| 01 T8 | `core/templates/tools/decision.py`, `core/templates/docs/decisions/*`, `tests/core/test_decision.py` | `main` | Tags, derived status, the checks | T1 |
| 02 T1 | `Makefile.j2`, `pack.toml`, `tests/pack/test_makefile.py` | `main` | Every target, in `.PHONY`, `[commands]` and the exact-set tests; `[images]` | T0 |
| 02 T1 | `docker-compose.yml.j2`, `tests/pack/test_backend_base.py`, `tests/pack/test_versions.py` | `main` | The image by digest; the plain-tag assertion changes | T11 |
| 02 T2 | `…/backend/modules/core/{jobs.py,api.py.j2,events.py,AGENTS.md}` and the new files | `main` | The later-action record; Procrastinate only in `jobs.py` | T7 |
| 02 T4 | `…/tools/scaffold/*` | `main` | The flow scaffold; keys in adapters; `CRITICAL=1`; the context line | T8, T12, T16 |
| 02 T8 | `AGENTS.md.j2`, `CLAUDE.md`, `files.toml`, `tests/pack/test_agents_md.py` | `main` | Facts out, pointers in; `CLAUDE.md` owned; `role` | T2, T12 |
| 02 T9 | `…/tools/verify.py` | `main` | The evidence mode; `dirty` in the log | T0, T10 |
| 03 T1 | `…/tools/checks/{registry.py,rules.json.j2,checklib.py,run.py}`, `…/backend/tests/rules/{test_registry.py,harness.py}` | `v0-03-checks` | `rules.json`'s fields; waiting targets; the shared id grammar; `wired`, `in_copy`; the recorded-file list | T0, T3, T7, T9 |
| 03 T4 | `…/tools/checks/{doc_fresh.py,rule_test.py}` and their data templates | `v0-03-checks` | A `kind` per `doc-fresh` instance with its own dispatch; the lifecycle trigger; wiring at High | T3, T9 |
| 03 T5 | `…/tools/checks/{immutable_record.py,scoped_data.py}` | `v0-03-checks` | A waiting model that exists fails until activated | T9 |
| 03 T7 | `…/tools/checks/dep_lock.py` | `v0-03-checks` | The image digest | T11 |
| 03 (R052) | `core/guard/ci.py` (`check_ask`, the standing grant and its adoption route) | `v0-03-checks`, in progress | Not changed here. T1 adds the replaced-decision refusal on those paths; T11 uses the route for the image line | T1, T11 |
| 03 (text) | `docs/plans/v0/03-checks.md`, about line 282 | `v0-build` | `onlyBuiltDependencies` → `allowBuilds` | T14 |
| 04 T6 | `core/guard/{decisions.py,ci.py,config.py,wrappers/_common.py}`, `core/guard/README.md` | `main` | A replaced decision is not a grant; fix lines and the README say `MODULES=repo` | T1 |
| 04 T7 | `adapters/claude/templates/.claude/settings.json.j2` | `main` | `autoMemoryEnabled: false` | T11 |
| 05 T2–T6 | the skills, `agents/*.j2`, `adapters/claude/files.toml`, `tests/skills/*.py` | `v0-05-skills` | T2's strip; T12's pass; `add-workflow`; **the design reviewer is not rendered in v0 (PQ7)**: plan 05 T6's "Medium and High = all five" reads "all four", and its `ALL_FIVE` test changes | T2, T12 |
| 05 T7 (not built) | `skills/init/SKILL.md` | plan text | The overview's "Init, in order": identities, re-render and verify before the one commit; the local-only branch; `tools/guard/wrappers/protect.py`; `0001` tagged `repo`; the report says auto memory is off | plan 05, T16 |
| 05 T9 (not built) | the QA agent | plan text | Not built in v0 (PQ7) | plan 05 |
| 06 T1–T5 (not built) | `core/health/**` | plan text | As plan 06 now says: proof by rule id, capability and proof type; the cached-verify rule; the two `CLAUDE.md` contracts; the new findings | plan 06 |
| 07 T1 | `evals/profiles/regulated-high/answers.json` | `v0-07-ci` | Layers `[["reports"], ["orders"], ["payments"]]` (R043) | plan 07, T13 |
| 07 T2, T4, T6, T7 (not built) | the golden trees, `run_sample.py`, `evals.yml`, `acceptance.md` | plan text | The harness in stage 1; one regeneration in stage 5; the `plan08` step; the probe job; the six scenarios in the record | T13, T15, T17 |
| 04 T6 (R054–R056) | `core/guard/wrappers/{push.py,protect.py}`, `core/guard/rules/git_guard.py`, the hook's grants, `CODEOWNERS.j2` | `main`, `v0-03-checks` | Not changed here: the overview's guard-tighten lane (G1–G3) | overview |
| 04 T6 (R058, and Renovate's dependency PRs) | `core/guard/{pins.py,config.py,ci.py,wrappers/accept_edit.py}`, `stack.toml.j2`, the seeded standing decisions | `v0-03-checks` (R052) | Not changed here: the overview's G4 (with R060 and R063: the normalised hash, so nothing is recorded on Renovate's branch). T1 gives every seeded decision its `- Modules: repo` line; T11 proves the digest grant on the rendered Compose file | overview G4; T1, T11 |
| 09 | `core/levels.toml`, `core/profile.schema.json`, `settings.json.j2`, `Makefile.j2` | `main` | Plan 09's keys and targets, registered by the integration owner in T0 and filled by plan 09 | T0, plan 09 |
| 00 overview | `docs/plans/v0/00-overview.md` | `v0-build` | Plans 08 and 09 in the table; the stages; the contracts; the init order; the slip list | T14 |

## Self-review notes

- **Coverage of the review notes:** R033 → T2, T3. R041, R042 → T1, T12. R043, R044 → T7, T8. R045, R048 → T11. R046 → T12 (the module `AGENTS.md` line), T9, T10. R049 → T4, T5. R050 → T9, T10, T15. Second pass (a)–(h) → T4, T4, T1 and T4, T2, T5, T7 and T8, T9, T10. Third pass F1–F16 → the table under "What the third outside review changed". R047 and R052 are built elsewhere and only read here.
- **Coverage of the third review's smaller rows** (its section 4), each in the task that owns the file: the `doc-fresh` wording in the constraints (fixed above); `test_config.py` (T1 uses the tests that exist); the decision-id grammar (T0); file presence against byte equality (T2); explicit `doc-fresh` dispatch and separate planted paths (T3); the shared rule-id parser (T0, T3); every target registered and in the exact-set tests (T0); re-exports (T4); `verify-full` as the spec says it (T5); the recorded-file list (T7); Procrastinate behind `jobs.py` (T7); the registry parser's real test file (T9); one resolver for job names (T4, T9); `Boundary: none` applied to both places (T9); module-wide decisions in resume (T10); the image out of `[versions]` and the plain-tag test (T0, T11); the whole `add-check` operation (T12); fixtures on a valid layer map (T13); link checking for Rekha's own docs (T14); health's additions inside plan 06 (plan 06).
- **Coverage of the fourth review's verdicts** (15 Dec; fixes only, no new scope): activation covers default rules, and a new way in at High must be covered or marked not applicable → T9; activation and critical-module decisions name every value (`require_all`) → T9, T16; derivable parameters compared with the profile → T3, and planted in scenario 2 → T17; an ambiguous result with no idempotency is `needs_person/outcome_unknown` at once, and the organisation is part of uniqueness → T7; the small-task probe on a non-critical module, and blocked runs inconclusive → T15; T17 needs T1–T13 and T16 → T17; the shared rule rebuild, `ways_in()` and the repository identity ahead of T9 and G1 → T0; `evals.yml` before T15 → plan 07 T4; OQ12's mark is a merge commit → plan 06 T5; OQ14 superseded by R060 and R063 → T11, T12, overview G4. R061 → T12 (the skill's line) and overview G3; R062 → plan 09.
- **Not built, on purpose (v0.1):** `rekha change` and the mentions list; the seed-changed gate; checks on `workflow.py` files; a flow that waits for an outside event or starts another; a provider look-up after an unknown outcome; function-level gateways; the automatic break-the-rule proof; a check that a PR naming a plan also changes it; the reminder as a hook; a short form for long nevers; a symbol map; duplication and complexity numbers in `health`; the growth eval.
- **Known limits to tell the owner:** a sentence that restates a fact in new words can't be caught by any check; two current decisions that disagree in meaning are found by the agent or the reviewer, not by `make context`; whether a new endpoint is one a pending rule applies to is the agent's written answer, read by a reviewer, not something a script can decide; the never fingerprint proves an instance was looked at, not that it is right; the gateway is file-level; a local handler that kills its worker every time isn't counted; the impact report names no screens; the proof's three runs per cell show a direction only.
