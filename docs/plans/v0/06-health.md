# Health Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make health` in a rendered repo answers "is the setup still true?" with a level (1–3 in v0), a score by area and a worst-first list where every finding has its fix; plus the nightly workflow that runs the full verify, the audits and a weekly health check, and files one issue on failure.

**Architecture:** Stdlib-only Python in the plugin's `core/health/`, copied to `tools/health/` (section 02), with no AI and no dependence on the plugin. Each check is a small function registered with an id, an area and a level; the runner collects `Finding`s and derives the level. It reuses the checks' own code (`tools/checks/`, `tools/guard/`) instead of repeating their logic.

**Tech Stack:** Python 3.13 standard library, pytest, `gh` for server-side reads and issue filing, GitHub Actions.

**Spec:** `docs/spec/10-health-and-cleanup.md` (levels, areas, nightly), `02-commands.md` (`/rekha:health` areas), `05-enforcement.md` (moment 7, budgets), `11-testing-rekha.md` (layer 2 step 5); overview (health JSON, logs, SQ10, SQ16, SQ20; the stages); `review-notes.md` (the third pass, F4; R047, R055, R056); plans 08 and 09 for the formats health reads (`rules.json`, the profile's `activated`, `verify.jsonl`'s `dirty`, the reader's `hello` and `stats`).

## Global Constraints

- v0 builds levels 1–3. Level 4 (role split at run time, the box, budgets, the watchdog) is v0.1 and is printed as "not checked in v0".
- Level 1 Guarded: "Hooks and deny rules installed and unchanged; the server-side guards this profile calls for are on." Ones the GitHub plan can't provide count as "not available", with pre-push and the nightly run as the floor.
- Level 2 Verified: "`make verify` passes within its time budget; every planted violation is still caught; no rule matches zero files." Budget: 10 minutes.
- Level 3 Current: "Docs within their `last_verified` limit; the API client is fresh; dependencies audited; no expired exceptions; AGENTS.md under its line limit and every path in it exists."
- "Each level needs the ones below it."
- "Each finding has the same shape as a check's error: what's wrong, where, and the fix."
- `make health`: no AI. Prose-only rules and pending rules are listed every time.
- Nightly: on failure it files one issue; "a failure that's already open is updated, not duplicated". Alerts go to a GitHub issue (R022; E8 is defaulted in v0).
- A CI scratch repo marks GitHub-side checks "not applicable" and must still reach level 3 (section 11).
- **Health proves coverage, it doesn't count it** (third review, F4). A rule is covered when each of its capabilities has the kind of proof that capability needs, found by rule id. Two numbers being equal proves nothing: at High the sample has 35 active rules and 30 planted files, because some rules are proven in the guard's own tests and some have two proofs.
- **A remembered verify result counts only for the same content, at a level that covers the request.** `full` covers `verify`, which covers `fast`. Same commit, a tree that was clean when it ran and is clean now. It is the newest applicable run that is looked at: an older pass never answers for a newer failure (the fourth review).
- **A wiring proof is every required case, passed in a real run** (the fourth review): one skipped or uncollected case fails it.
- **A negative test never edits the working tree.** A test that needs an owned file changed, a profile out of step or a document citing a missing rule runs against an isolated copy of the rendered tree (the `copy` fixture of T1; the same rule as plan 08's `harness.in_copy()`), so two health tests can't spoil each other and a planted file can't be left behind.
- **Health says what is true about admins and CI, without failing on it where the owner chose it** (R047, R055): "protected for everyone but repository admins", "admins can update main" with more than one admin, and "the required check has never run".
- Health reuses the checks' own code for anything a check already decides (`tools/checks/`, `tools/rules.py`, `tools/plan.py`, `tools/guard/roles.py`): one home per rule.
- Stages (overview): T1 in stage 2; T2–T5 in stage 3; T6 in stage 4. The `health` Make target and its file entries are registered by the integration owner in plan 08 T0; this plan's lanes don't edit shared files.
- R010, R006, no cost figures. Branch `v0-06-health`.

## Review Focus

1. **`gh` can't answer.** With a GitHub remote but `gh` missing or logged out, server-side guards are "unknown" and level 1 is not reached; the fix says `gh auth login`. Only a repo with no GitHub remote gets "not applicable". → T3 `test_server_side_states`.
2. **A hand-edited registry.** A malformed `docs/rules.md` entry gives one finding naming the line; the run continues. → T2 `test_malformed_registry_is_a_finding`.
3. **One check crashes.** That check is reported as failed ("check crashed", with the exception's last line), every other check still runs, and the exit code is 2. → T1 `test_crashing_check_does_not_stop_the_run`.
4. **Run from somewhere else.** From a subfolder or a git worktree, health finds the repo root and that worktree's files. → T1 `test_finds_root_from_subfolder_and_worktree`.
5. **A manifest entry whose file is gone.** A deleted hook or settings file is a level-1 finding with the fix (`rekha render`, or restore from git), not a traceback. → T3 `test_missing_owned_file`.
6. **The right number of proofs for the wrong rules.** One rule has two planted tests and another has none: the counts match and a rule is unproven. → T2 `test_two_proofs_for_one_rule_do_not_cover_another`.
7. **A green result from another level or another tree.** The last log line is a passing `fast` run, or a passing `verify` on a dirty tree that has since been committed. Neither proves `make verify` passes now. → T4 `test_reuse_needs_a_covering_level_and_the_same_clean_content`.
8. **The root file checked by the nested rule.** The root `CLAUDE.md` imports two files, a nested one imports one; checking both against one pattern either fails the root or lets a nested file import anything. → T3 `test_root_and_nested_claude_files_have_their_own_contracts`.

---

## File structure

```
core/health/                          → tools/health/ (owned, copied)
  run.py  model.py  registry.py  repo.py  output.py
  checks/{guards,verify,rules,rulebook,freshness,security,containment,dev_env,info}.py
  nightly.py  report_issue.py
  tests/test_*.py
core/templates/.github/workflows/nightly.yml.j2
tests/health/test_rendered_health.py
```

---

### Task 1: The runner, findings, levels, output

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/{run.py,model.py,registry.py,repo.py,output.py}`, `core/health/tests/{conftest.py,test_runner.py}`
- Shared files, through the integration owner (registered in plan 08 T0): `core/files.toml` (`[[tree]] src = "health"`, `dest = "tools/health"`, owned), `packs/django-react/templates/Makefile.j2` (`health` → `uv run python tools/health/run.py $(if $(ONLY),--only $(ONLY)) $(if $(MIN_LEVEL),--min-level $(MIN_LEVEL)) $(if $(SEEN),--seen)`)

**Interfaces:**
- `Finding(id: str, area: str, level: int | None, status: Literal["fail","na","pending","info"], what: str, where: str, fix: str)`.
- `@check(id: str, area: str, level: int | None)` registers `fn(repo: Repo) -> list[Finding]`; returning `[]` means passed. Areas: `guards`, `verify`, `rules`, `rulebook`, `freshness`, `dev-env`, `security`, `containment`, `speed`, `knowledge`, `jobs`.
- Test fixtures (`core/health/tests/conftest.py`): `repo`, a rendered tree that tests only read; `copy`, a fresh copy of it in a temporary folder for any test that changes, adds or removes a file. No health test writes into `repo`.
- `Repo(root)`: `profile`, `manifest`, `rules` (parsed registry), `guard_config`, `exceptions`, `run(argv, timeout) -> Completed`, `today`; `find_root(start: Path) -> Path` (walks up to `.rekha/profile.json`; in a worktree, that worktree's root).
- `run_checks(repo, only: str | None = None) -> Report(findings, passed_ids, crashed_ids)`; `level_of(report) -> int`: the highest N such that no check of level ≤ N has a `fail` finding or crashed; `na`, `pending` and `info` never lower it.
- `area_scores(report) -> dict[str, tuple[int, int]]` (passed, applicable; `na` checks aren't applicable).
- CLI: `run.py [--json] [--only ID] [--min-level N] [--reuse-verify] [--seen]` (`--seen` is T5's mark for merged decisions); exit 0, or 1 if the level is below `--min-level`, or 2 if a check crashed. Text output: the level and its name, "Level 4: not checked in v0", one line per area (`Guards 7/8`), then findings worst first (lowest level first, `fail` before `pending` before `info`), each as `what — where. Fix: …`. JSON: overview's shape.

- [ ] **Step 1: Write the failing tests**

```python
def test_level_needs_the_levels_below(): ...                # a level-1 fail with levels 2–3 clean → level 0
def test_na_pending_and_info_do_not_lower_the_level(): ...
def test_area_score_ignores_not_applicable(): ...
def test_findings_are_sorted_worst_first(): ...
def test_every_finding_has_what_where_and_fix(): ...        # constructing one with an empty fix raises
def test_crashing_check_does_not_stop_the_run(): ...
def test_finds_root_from_subfolder_and_worktree(tmp_path): ...
def test_only_runs_one_check(): ...
def test_exit_codes(): ...                                   # 0; 1 below --min-level; 2 on a crash
def test_json_matches_the_overview_shape(): ...
def test_text_output_says_level_4_is_not_checked_in_v0(): ...
def test_health_imports_only_the_standard_library_and_repo_tools(): ...
def test_no_health_test_writes_into_the_shared_rendered_tree(): ...   # the `repo` fixture's files are read-only; a write raises
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest core/health/tests/test_runner.py -q` · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Health: runner, findings, levels, output"`

---

**T1 as built (17 Dec, our picks):** a level counts as reached only if at least one check at that level applied and none failed (so an empty run never claims "Level 3"); `ONLY=` gives no level (exit 1 if that check failed, 2 if it crashed); findings print grouped Failing, Pending, For your information, Not applicable, lowest level first, ties in registration order. The agents' picks since the owner last looked (R068/R070, spec lines "Current behaviour (agent default, …)") are T5's: an info check under knowledge using the same merge-commit mark as merged decisions. Health's own tests get a when-changed step in the rendered verify, like the guard's: T6's. Guard "Fix:" lines and the AGENTS.md command line point to `make health` again once T3's level-1 checks land (T3).

### Task 2: Rules area (coverage by rule id, capability and proof type; the pending and prose-only lists)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/checks/rules.py`, `core/health/tests/test_rules_area.py`

**Interfaces:**
- Consumes: `tools/checks/registry.parse` (plan 03 T4), `tools/checks/rules.json` (with `state`, `capabilities`, `waiting`, plan 08 T0), the capability data files, `tools/checks/run.py empty`, the planted suites, `tools/rules.py check` (plan 08 T3).
- **What proves a rule.** For every active rule and each of its capabilities, health needs the proof that capability calls for:

  | Proof type | Where it is | For |
  |---|---|---|
  | `planted` | a test in `backend/tests/rules/planted/` named for the rule's slug | every capability with a `planted` template in `pack.toml` |
  | `guard-planted` | a case in the guard's planted run (`tools/guard/planted.py`), by rule id | the guard's rules and the `immutable-path`, `generated-path` and `ask-gate` nevers |
  | `table` | the rule's table test | `rule-test` |
  | `wiring` | every required case, added up from a real run: for each way in on the rule's `Entry points` line, `blocked`, `allowed` and `boundary` | `rule-test` at High (R046, R050) |

- **The wiring proof is a sum, taken from the run itself** (the fourth review). `required_cases(rule)` lists what the rule needs: each way in its `Entry points` line names, times the three cases (a `Boundary: none (<reason>)` line lifts that one; a way in under `Not applicable:` needs none, plan 08 T9). Health runs the wiring tests (`pytest -m wired`), and the harness reports each test's rule, entry, case and outcome from that run. The `wiring` triple is `passed` only when every required case has a test that ran and passed. One case that was skipped, deselected or never collected fails the whole proof and is named: "R-NEVER-9 (rule-test, wiring): no passed `boundary` case for job `reminders.send_due` (skipped)". A test file that merely exists proves nothing.

  `required(rules_json, level) -> set[(rule_id, capability, proof_type)]` is the one function that says what is needed; `found(repo) -> dict[(rule_id, capability, proof_type), "passed" | "failed" | "skipped"]` reads the planted runs' results by test id. A triple that is required and not `passed` is a finding that names it: "R-NEVER-2 (banned-api): its planted test was skipped".
- Checks: `rules.registry-readable` (L2); `rules.every-rule-has-a-check` (L2: every required triple has an instance in its capability's data file, or in the guard's config, and a proof file); `rules.planted-still-caught` (L2: runs `pytest backend/tests/rules/planted` and the guard's planted cases, then compares `required` with `found`; a skipped proof is a failure; no count is compared); `rules.in-step` (L2: `tools/rules.py check` passes: `rules.json` and the facts file's Never block match the profile); `rules.none-empty` (L2); `rules.lifecycle` (L2: a pending rule whose `waiting` target now exists, by the checks' own test from plan 08 T9); `rules.prose-only` (`info`, listed every time with its reason); `rules.pending` (`pending`, listed every time with what it waits for); `rules.wiring-gap` (`info`, Medium only: active behaviour rules without wiring tests, R046).

- [ ] **Step 1: Write the failing tests**

```python
def test_malformed_registry_is_a_finding(repo): ...        # names docs/rules.md:<line>; other checks still run
def test_rule_without_planted_file_fails_level_2(repo): ...
def test_skipped_or_missing_proof_fails_and_names_rule_capability_and_type(repo): ...
def test_two_proofs_for_one_rule_do_not_cover_another(repo): ...   # counts equal, one rule unproven -> fail, the rule named
def test_a_guard_rule_is_proven_by_the_guards_planted_case(repo): ...
def test_wiring_proof_is_required_at_high_only(repo): ...          # High: a missing boundary case fails; Medium: an info finding; Low: nothing
@pytest.mark.parametrize("gap", ["one case skipped", "one case deselected", "one case not collected", "one case failed", "a second way in with no cases"])
def test_one_missing_entry_point_case_fails_the_wiring_proof_by_name(gap, copy): ...   # the other cases pass; the proof still fails
def test_wiring_cases_are_read_from_the_run_not_from_file_names(copy): ...
def test_a_not_applicable_way_in_and_a_lifted_boundary_need_no_case(copy): ...
def test_required_is_exact_for_the_three_fixture_profiles(): ...   # min-low, mid-medium, full-high: the expected triples, listed in the test
def test_rules_json_out_of_step_with_the_profile_fails(copy): ...  # on an isolated copy
def test_pending_rule_whose_target_exists_fails(copy): ...
def test_prose_only_and_pending_are_listed_but_do_not_fail(repo): ...
def test_empty_rule_finding_carries_the_checks_own_fix(repo): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Health: rules area, coverage by rule id, capability and proof type"`

---

### Task 3: Level 1 — Guarded

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/health/checks/guards.py`, `core/health/tests/test_guards.py`

**Interfaces:**
- Consumes: `.rekha/manifest.json`, `tools/guard/wrappers/protect.py --check --json`, `.claude/settings.json`, `.rekha/roles.toml`.
- Checks (all L1): `guards.owned-unchanged` (every owned file exists with the manifest's hash and mode; an entry carrying `decision` whose hash matches is fine; an entry marked `normalised` is hashed with the guard's `pins.normalised`, the same function the render and CI use, so a Renovate version or digest bump is not drift: the overview's G4; fix names `accept_edit.py` or `rekha render`), `guards.hooks-installed` (settings names the three shims; shims executable; git hooks installed by pre-commit for both stages), `guards.deny-rules` (settings' deny list contains everything `roles.toml` and R-SECRETS call for), `guards.claude-root` (the root `CLAUDE.md` is exactly the two import lines, `@AGENTS.md` and `@docs/facts.md`, and both files exist: plan 08 T2), `guards.claude-nested` (every other `AGENTS.md` has a `CLAUDE.md` beside it that is exactly `@AGENTS.md`), `guards.server-side` (one finding per item `protect.py` reports as `off` → `fail`; `not-available-on-plan` → `na`, with "pre-push and the nightly run are the floor"; `unknown` → `fail` with the `gh` fix; no GitHub remote → `na`; at High the items include the `rekha/approvals` status being required and pinned to GitHub Actions: the overview's G3, R061), `guards.codeowners` (M and up; when the owner chose "an agent merges", `docs/decisions/` is expected to be absent from it and the guard's own files present: R056).
- **What admins can do, said plainly, from what is really there** (R055; from `protect.py --check --json`, the overview's G2). The update ruleset, with its admin bypass on pull requests only, is created whatever the merge choice (C2), so it is expected in every repository with a remote. `guards.admin-bypass` (`info`, every time) is **built from the protections observed, one sentence each**, never a fixed text: with the ruleset and a `pull_request` bypass it reads "protected for everyone but repository admins: an admin can merge a pull request past reviews and checks, and can't push to main directly"; with a bypass of `always`, or no update ruleset, it says that an admin can push to main directly, and `guards.server-side` fails with `protect.py --apply` as the fix. A protection health couldn't read is said to be unread, not assumed. `guards.admins` (`info`: "admins can update main: 2 accounts have admin rights" when there is more than one), `guards.agent-not-admin` (`fail` when the agent's account has admin rights).
- **CI that never runs** (R047): `guards.ci-runs` (M and up, `info`, printed first among the `info` lines): the required check has reported on no pull request or commit of the default branch in the last 30 days, while protection requires it and branches must be up to date. "The required check `verify` has never run, so nothing can merge except by an admin; pre-push and the nightly run are the floor. Fix: check that Actions is enabled and the workflow file is on `main`." The owner's pick was that health says this plainly; it doesn't lower the level, because a repo whose plan can't run Actions would otherwise never reach level 1. No GitHub remote → `na`.

- [ ] **Step 1: Write the failing tests**

```python
def test_clean_render_reaches_level_1_without_a_remote(rendered): ...
def test_edited_owned_file_fails_and_a_decided_edit_passes(repo): ...
def test_a_version_or_digest_bump_of_a_normalised_file_is_not_drift_and_a_new_package_is(repo): ...
def test_high_reports_an_approvals_status_that_is_not_required(repo): ...
def test_missing_owned_file(repo): ...
def test_hook_that_lost_its_executable_bit_fails(repo): ...
def test_removed_deny_rule_fails_naming_the_rule(repo): ...
@pytest.mark.parametrize("gh_state,status", [("on", None), ("off", "fail"), ("not-available-on-plan", "na"), ("unknown", "fail"), ("no-remote", "na")])
def test_server_side_states(gh_state, status, repo): ...
def test_missing_claude_stub_fails_with_the_path(repo): ...
def test_root_and_nested_claude_files_have_their_own_contracts(copy): ...   # root with one line fails; nested with two lines fails
def test_admin_bypass_is_always_said_and_never_lowers_the_level(repo): ...
@pytest.mark.parametrize("observed", ["ruleset with a pull_request bypass", "ruleset with an always bypass", "no update ruleset", "the ruleset could not be read"])
def test_the_admin_sentences_are_built_from_what_was_observed(observed, repo): ...
@pytest.mark.parametrize("c2", ["person", "agent-low-risk", "agent"])
def test_the_update_ruleset_is_expected_at_every_merge_choice(c2, repo): ...
def test_more_than_one_admin_says_admins_can_update_main(repo): ...
def test_an_agent_account_with_admin_rights_fails_level_1(repo): ...
def test_required_ci_that_never_ran_is_said_plainly_with_the_fix(repo): ...   # info; the level is unchanged
def test_decisions_out_of_codeowners_is_right_only_when_an_agent_merges(repo): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: is there any way to be level 1 with a guard actually off?), commit.** `git commit -m "Health: level 1, guarded"`

---

### Task 4: Level 2 — Verified

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/checks/verify.py`, `core/health/tests/test_verify_area.py`

**Interfaces:**
- `verify.passes` (L2): runs `make verify`. With `--reuse-verify` it looks at **one** line of `.rekha/logs/verify.jsonl`: the newest *applicable* one, which is the newest line whose `level` covers the request (`verify` or `full`; a `fast` line is never applicable) and whose `head` equals `git rev-parse HEAD`. That line is reused only if `ok` is true, its `dirty` is false (the tree was clean when it ran, plan 08 T0) and the tree is clean now. An older passing run never answers for a newer failing one. Anything else, or a line without `dirty`, and it runs `make verify`. The finding says which it did: "reused the verify run of 14:02 at this commit" or "ran make verify". `verify.within-budget` (L2): the run took under 600 s. `speed.verify-trend` (`info`): median of the last 10 runs per level against the 10 before; flagged when 25% slower. `speed.hooks` (`info`): from `.rekha/logs/hooks.jsonl`, hooks whose median exceeds their budget (1 s, 2 s, 10 s) or that blocked more than 20% of calls.

- [ ] **Step 1: Write the failing tests**

```python
def test_failing_verify_fails_level_2_with_the_failing_step(repo, fake_make): ...
def test_over_budget_fails_with_the_slowest_steps_listed(repo): ...
@pytest.mark.parametrize("line,reused", [("verify, same head, clean then and now", True), ("full, same head, clean", True), ("fast, same head, clean", False), ("verify, another head", False), ("verify, dirty when it ran", False), ("verify, dirty now", False), ("verify, no dirty field", False), ("verify, failed", False), ("verify passed, then a newer verify failed at the same head", False), ("verify passed, then a newer fast line", True), ("verify failed, then a newer full passed", True)])
def test_reuse_needs_a_covering_level_and_the_same_clean_content(line, reused, repo): ...
def test_slow_or_often_blocking_hooks_are_info_findings(repo): ...
def test_missing_logs_are_not_an_error(repo): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Health: level 2, verified"`

---

### Task 5: Level 3 — Current

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/checks/{rulebook,freshness,security,containment,dev_env,info}.py`, `core/health/tests/test_current.py`

**Interfaces:**
- Consumes: `tools/checks/doc_fresh.py`, `tools/checks/dep_audit.py`, `tools/checks/exceptions.py`, `tools/api.py --check`, `tools/worktree_env.py`.
- Checks (L3 unless marked): `rulebook.agents-md` (under 100 lines; every path and command exists; no rule line repeated), `freshness.docs` (docs past `limits.doc_fresh_days`), `freshness.api-client`, `freshness.tool-versions` (installed Python, Node and pinned packages match the profile's `versions`), `security.dep-audit` (id `dep-audit` for `ONLY=`: runs the audit when the network answers; otherwise accepts an audit log at most 7 days old; neither → `fail` "couldn't audit"), `security.exceptions` (expired ones fail; open ones listed as `info` with expiry), `security.cooldown-lock` (the settings of R-COOLDOWN and R-LOCK in place), `security.vendored` (vendored files match the manifest hash), `containment.role-split`, `containment.no-key-files` (no tracked `.env*` file; gitleaks over the tree), `dev-env.worktree` (this worktree's database name and ports don't collide with another listed by `git worktree list`), `knowledge.learned` and `knowledge.parked` (`info`: counts of entries in `docs/handoffs/learned.md` and rows in `docs/parked.md`).
- **From plan 08** (the four findings the owner kept, PQ7), each reusing that plan's own script:
  - `rulebook.facts` (L3): `docs/facts.md` exists, is at most 40 lines and 4,000 characters, and has its ten headings;
  - `freshness.render` (L3): the profile's hash equals the manifest's `profile_sha256` ("the profile changed and the repo wasn't rendered again"), by the `render-fresh` kind of `doc-fresh`;
  - `knowledge.plans` (`info`): plans in `docs/plans/active/` that `tools/plan.py` calls stale, and items it lists as "Needs recheck";
  - `jobs.later-actions` (`info`; `na` when jobs are off or the database isn't reachable): from `manage.py later_actions --json`, actions that need a person (with `outcome_unknown` first) and actions waiting for more than a day.
- **Merged decisions** (R056; OQ12 in plan 08): `knowledge.decisions-merged` (`info`, never lowers the level): every decision file that reached `origin/main` since the owner's mark, one line each: id, title, modules, and the commit that merged it. **The mark is a merge commit, not a decision number:** numbers aren't in merge order (two branches each take "the next free one", and the lower can merge later), so a number would hide a decision. `make health SEEN=1` writes the commit of `origin/main` it has just listed up to into `~/.rekha/<repo>/decisions-seen`, outside the repo; agent roles are denied that form of the command (the adapter's settings), so only the owner moves the mark. The list is the decision files added on the first-parent history from the mark to `origin/main`. With no mark, or a mark that is no longer in `origin/main`'s history, the last 14 days are listed and health says why.
- **The production reader** (plan 09): `containment.prod-reader`: `na` when the choice is `none`; otherwise it asks the reader over its socket. No reader account on the computer → `info`: "production reads are off: the reader isn't set up (R062). Fix: the one-time setup in `docs/deploy.md`, by the owner." An account and no answer → `info`: "production reader: not running. Fix: the owner starts it (`make prod-reader` prints the command)." With an answer: the reader's `stats` as `info` (reads and refusals per day, last 14 days), and a second `info` line when today's reads are more than three times the median of the last seven days with any, and more than 20. Health never reads the reader's log or its folder: they belong to the reader's account, and health runs as the owner's. `containment.role-split` runs `tools/guard/roles.py`, which now also fails on an unsafe answer flow, on a production address in the session (a variable, libpq's own variables and files, a signed-in hosting CLI's token), and, when the reader is in use, on an account with password-less `sudo` (plan 09 T10).

- [ ] **Step 1: Write the failing tests**

```python
def test_clean_render_reaches_level_3(rendered, fake_network_ok): ...
def test_stale_doc_fails_with_its_date_and_the_two_fixes(repo): ...       # "re-check against the code, or delete"
def test_stale_api_client_fails_with_make_api(repo): ...
def test_expired_exception_fails_and_open_one_is_info(repo): ...
def test_audit_offline_with_fresh_log_passes_and_with_old_log_fails(repo): ...
def test_changed_vendored_file_fails_naming_the_pinned_commit(repo): ...
def test_tracked_env_file_fails(repo): ...
def test_agents_md_repeated_rule_line_fails(repo): ...
def test_worktree_port_clash_is_reported_with_both_folders(repo): ...
def test_only_dep_audit_runs_just_the_audit(repo): ...
def test_facts_file_too_long_or_missing_a_heading_fails(copy): ...
def test_profile_changed_without_a_render_fails(copy): ...
def test_stale_plans_and_recheck_items_are_info(repo): ...
def test_later_actions_needing_a_person_are_listed_unknown_outcomes_first(repo): ...
def test_later_actions_are_not_applicable_without_jobs_or_a_database(repo): ...
def test_merged_decisions_are_listed_since_the_mark_and_seen_moves_it(repo, tmp_path): ...
def test_the_mark_is_a_commit_so_a_lower_numbered_decision_merged_later_is_listed(repo, tmp_path): ...
def test_a_mark_that_left_the_history_falls_back_to_14_days_and_says_so(repo, tmp_path): ...
def test_without_a_mark_the_last_14_days_are_listed(repo): ...
def test_prod_reader_not_running_is_info_with_the_fix(repo): ...
def test_no_reader_account_says_production_reads_are_off(repo): ...
def test_prod_reader_stats_and_a_jump_are_info(repo, fake_reader): ...
def test_prod_reader_is_not_applicable_when_the_choice_is_none(repo): ...
def test_a_production_address_in_the_session_fails_role_split(repo, monkeypatch): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Health: level 3, current"`

---

### Task 6: Nightly workflow and issue filing

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/health/{nightly.py,report_issue.py}`, `core/health/tests/test_nightly.py`, `core/templates/.github/workflows/nightly.yml.j2`
- Test: `tests/health/test_rendered_health.py`

**Interfaces:**
- `report_issue.file(key: str, title: str, body: str, *, gh=run_gh) -> str`: finds an open issue labelled `rekha-nightly` whose body carries the marker `<!-- rekha:<key> -->`; updates it with a dated comment if found, otherwise creates it; `report_issue.resolve(key)` comments "fixed" and closes it when the same check passes again. Bodies carry step names and log tails, passed through the redacting patterns of `tools/guard` first.
- `nightly.py [--weekly]`: `make verify-full` → key `nightly-verify`; the audit when the level's pace includes nightly (High) or on `--weekly` (Low) → key `nightly-audit`; on `--weekly`, `make health MIN_LEVEL=3` → key `weekly-health`. One issue per key. Exit 1 if anything failed.
- `nightly.yml`: `schedule` (daily; the weekly run on Mondays passes `--weekly`), `workflow_dispatch`; `permissions: contents: read, issues: write`; steps `make setup`, `uv run python tools/health/nightly.py`. `docs/deploy.md` gains one paragraph: how to run `tools/health/nightly.py` from a local scheduler when CI can't run.

- [ ] **Step 1: Write the failing tests**

```python
def test_second_failure_updates_the_same_issue(fake_gh): ...
def test_pass_after_failure_says_fixed_and_closes(fake_gh): ...
def test_one_issue_per_key(fake_gh): ...
def test_issue_body_has_no_secret_looking_text(fake_gh): ...
def test_gh_failure_is_reported_and_exit_is_nonzero(fake_gh): ...
def test_audit_pace_follows_the_level(): ...                  # high: nightly; medium: not in nightly (it runs per PR); low: weekly
def test_nightly_workflow_permissions_and_triggers(rendered): ...
@pytest.mark.sample
def test_make_health_reaches_level_3_in_a_fresh_sample(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: section 10's nightly list against the script; steps 3–5 of that list are v0.1 and must be absent, not half-built), commit.** `git commit -m "Health: nightly workflow and issue filing"`

---

## Self-review notes

- Section 02's health areas map to: Guards → T3; Verify → T4; Rules → T2; Rulebook, Freshness, Dev environment → T5. "Rekha isn't behind" is in the `/rekha:health` skill (plan 05 T8), since the repo's copy can't know the plugin's version.
- Third review F4, where each part is fixed: coverage by rule id, capability and proof type → T2; the cached verify result → T4; the root and nested `CLAUDE.md` contracts → T3; negatives on isolated copies → the `copy` fixture used by T2, T3 and T5. R055 → T3; R056 → T3 (CODEOWNERS) and T5 (merged decisions); plan 08's four findings and plan 09's reader → T5.
- Fourth review (15 Dec), where each part is fixed: the wiring proof adds up every required entry-point case from the run → T2; the cached run is the newest applicable one → T4; the owner's mark is a merge commit (OQ12) → T5; the admin sentences are built from the protections observed, and the update ruleset is expected at every merge choice (our own addition to G2) → T3; R062 (no reader account: production reads are off) → T5.
- Section 10 items that are v0.1 and not built: the watchdog, re-checks with a watermark, the cleanup sweep and ledger checks, the weekly cleanup agent, level 4. "Wrapper scripts used rather than the raw commands" belongs to level 4's containment and waits with it.
