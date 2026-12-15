# Health Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make health` in a rendered repo answers "is the setup still true?" with a level (1–3 in v0), a score by area and a worst-first list where every finding has its fix; plus the nightly workflow that runs the full verify, the audits and a weekly health check, and files one issue on failure.

**Architecture:** Stdlib-only Python in the plugin's `core/health/`, copied to `tools/health/` (section 02), with no AI and no dependence on the plugin. Each check is a small function registered with an id, an area and a level; the runner collects `Finding`s and derives the level. It reuses the checks' own code (`tools/checks/`, `tools/guard/`) instead of repeating their logic.

**Tech Stack:** Python 3.13 standard library, pytest, `gh` for server-side reads and issue filing, GitHub Actions.

**Spec:** `docs/spec/10-health-and-cleanup.md` (levels, areas, nightly), `02-commands.md` (`/rekha:health` areas), `05-enforcement.md` (moment 7, budgets), `11-testing-rekha.md` (layer 2 step 5); overview (health JSON, logs, SQ10, SQ16, SQ20).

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
- R010, R006, no cost figures. Branch `v0-06-health`.

## Review Focus

1. **`gh` can't answer.** With a GitHub remote but `gh` missing or logged out, server-side guards are "unknown" and level 1 is not reached; the fix says `gh auth login`. Only a repo with no GitHub remote gets "not applicable". → T3 `test_server_side_states`.
2. **A hand-edited registry.** A malformed `docs/rules.md` entry gives one finding naming the line; the run continues. → T2 `test_malformed_registry_is_a_finding`.
3. **One check crashes.** That check is reported as failed ("check crashed", with the exception's last line), every other check still runs, and the exit code is 2. → T1 `test_crashing_check_does_not_stop_the_run`.
4. **Run from somewhere else.** From a subfolder or a git worktree, health finds the repo root and that worktree's files. → T1 `test_finds_root_from_subfolder_and_worktree`.
5. **A manifest entry whose file is gone.** A deleted hook or settings file is a level-1 finding with the fix (`rekha render`, or restore from git), not a traceback. → T3 `test_missing_owned_file`.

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
- Create: `core/health/{run.py,model.py,registry.py,repo.py,output.py}`, `core/health/tests/test_runner.py`
- Modify: `core/files.toml` (`[[tree]] src = "health"`, `dest = "tools/health"`, owned), `packs/django-react/templates/Makefile.j2` (`health` → `uv run python tools/health/run.py $(if $(ONLY),--only $(ONLY)) $(if $(MIN_LEVEL),--min-level $(MIN_LEVEL))`)

**Interfaces:**
- `Finding(id: str, area: str, level: int | None, status: Literal["fail","na","pending","info"], what: str, where: str, fix: str)`.
- `@check(id: str, area: str, level: int | None)` registers `fn(repo: Repo) -> list[Finding]`; returning `[]` means passed. Areas: `guards`, `verify`, `rules`, `rulebook`, `freshness`, `dev-env`, `security`, `containment`, `speed`, `knowledge`.
- `Repo(root)`: `profile`, `manifest`, `rules` (parsed registry), `guard_config`, `exceptions`, `run(argv, timeout) -> Completed`, `today`; `find_root(start: Path) -> Path` (walks up to `.rekha/profile.json`; in a worktree, that worktree's root).
- `run_checks(repo, only: str | None = None) -> Report(findings, passed_ids, crashed_ids)`; `level_of(report) -> int`: the highest N such that no check of level ≤ N has a `fail` finding or crashed; `na`, `pending` and `info` never lower it.
- `area_scores(report) -> dict[str, tuple[int, int]]` (passed, applicable; `na` checks aren't applicable).
- CLI: `run.py [--json] [--only ID] [--min-level N] [--reuse-verify]`; exit 0, or 1 if the level is below `--min-level`, or 2 if a check crashed. Text output: the level and its name, "Level 4: not checked in v0", one line per area (`Guards 7/8`), then findings worst first (lowest level first, `fail` before `pending` before `info`), each as `what — where. Fix: …`. JSON: overview's shape.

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
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest core/health/tests/test_runner.py -q` · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Health: runner, findings, levels, output"`

---

### Task 2: Rules area (registry cross-check, prose-only and pending lists)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/checks/rules.py`, `core/health/tests/test_rules_area.py`

**Interfaces:**
- Consumes: `tools/checks/registry.parse` (plan 03 T4), `tools/checks/rules.json`, `tools/checks/run.py empty`, the planted suite.
- Checks: `rules.registry-readable` (L2), `rules.every-rule-has-a-check` (L2: every non-prose rule has an instance and a planted file), `rules.planted-still-caught` (L2: runs `pytest backend/tests/rules/planted` and the guard planted cases; the number of passing planted tests must equal the number of active rules; a skipped planted test is a failure), `rules.none-empty` (L2), `rules.prose-only` (`info`, listed every time with its reason), `rules.pending` (`pending`, listed every time with what's missing).

- [ ] **Step 1: Write the failing tests**

```python
def test_malformed_registry_is_a_finding(repo): ...        # names docs/rules.md:<line>; other checks still run
def test_rule_without_planted_file_fails_level_2(repo): ...
def test_skipped_or_missing_planted_test_fails(repo): ...
def test_count_mismatch_names_the_rule(repo): ...
def test_prose_only_and_pending_are_listed_but_do_not_fail(repo): ...
def test_empty_rule_finding_carries_the_checks_own_fix(repo): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Health: rules area"`

---

### Task 3: Level 1 — Guarded

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/health/checks/guards.py`, `core/health/tests/test_guards.py`

**Interfaces:**
- Consumes: `.rekha/manifest.json`, `tools/guard/wrappers/protect.py --check --json`, `.claude/settings.json`, `.rekha/roles.toml`.
- Checks (all L1): `guards.owned-unchanged` (every owned file exists with the manifest's hash and mode; an entry carrying `decision` whose hash matches is fine; fix names `accept_edit.py` or `rekha render`), `guards.hooks-installed` (settings names the three shims; shims executable; git hooks installed by pre-commit for both stages), `guards.deny-rules` (settings' deny list contains everything `roles.toml` and R-SECRETS call for), `guards.claude-stubs` (every `AGENTS.md` has `CLAUDE.md` = `@AGENTS.md`), `guards.server-side` (one finding per item `protect.py` reports as `off` → `fail`; `not-available-on-plan` → `na`, with "pre-push and the nightly run are the floor"; `unknown` → `fail` with the `gh` fix; no GitHub remote → `na`), `guards.codeowners` (M and up).

- [ ] **Step 1: Write the failing tests**

```python
def test_clean_render_reaches_level_1_without_a_remote(rendered): ...
def test_edited_owned_file_fails_and_a_decided_edit_passes(repo): ...
def test_missing_owned_file(repo): ...
def test_hook_that_lost_its_executable_bit_fails(repo): ...
def test_removed_deny_rule_fails_naming_the_rule(repo): ...
@pytest.mark.parametrize("gh_state,status", [("on", None), ("off", "fail"), ("not-available-on-plan", "na"), ("unknown", "fail"), ("no-remote", "na")])
def test_server_side_states(gh_state, status, repo): ...
def test_missing_claude_stub_fails_with_the_path(repo): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: is there any way to be level 1 with a guard actually off?), commit.** `git commit -m "Health: level 1, guarded"`

---

### Task 4: Level 2 — Verified

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/health/checks/verify.py`, `core/health/tests/test_verify_area.py`

**Interfaces:**
- `verify.passes` (L2): runs `make verify`; with `--reuse-verify`, accepts the last `.rekha/logs/verify.jsonl` line if its `head` equals `git rev-parse HEAD`, the tree is clean and `ok` is true. `verify.within-budget` (L2): the run took under 600 s. `speed.verify-trend` (`info`): median of the last 10 runs per level against the 10 before; flagged when 25% slower. `speed.hooks` (`info`): from `.rekha/logs/hooks.jsonl`, hooks whose median exceeds their budget (1 s, 2 s, 10 s) or that blocked more than 20% of calls.

- [ ] **Step 1: Write the failing tests**

```python
def test_failing_verify_fails_level_2_with_the_failing_step(repo, fake_make): ...
def test_over_budget_fails_with_the_slowest_steps_listed(repo): ...
def test_reuse_needs_same_head_and_clean_tree(repo): ...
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
- Section 10 items that are v0.1 and not built: the watchdog, re-checks with a watermark, the cleanup sweep and ledger checks, the weekly cleanup agent, level 4. "Wrapper scripts used rather than the raw commands" belongs to level 4's containment and waits with it.
