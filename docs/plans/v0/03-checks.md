# Checks Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every commit-time and CI-time rule of section 05 is rendered as a working check with a planted violation that proves it fires, plus pre-commit and the PR workflow that run them.

**Architecture:** Each capability is a small runner in `tools/checks/<capability>.py` that reads its instances from `tools/checks/<capability>.toml` (rendered from the profile) and prints section 05's error format. Each rule's planted violation is a three-line pytest file calling a shared harness, so `add-check` can add a rule by hand and a later render writes the same bytes (SQ11). Hook-time rules are plan 04; this plan owns their planted files only where the overview says so.

**Tech Stack:** ruff (banned-api, security and TODO rules), import-linter, eslint-plugin-boundaries, ESLint restricted syntax, pytest, Vitest + MSW, Playwright + axe, Postgres triggers, gitleaks, pip-audit, OSV-Scanner, Semgrep, pre-commit, GitHub Actions.

**Spec:** `docs/spec/05-enforcement.md` (all), `09-skills-and-reviewers.md` (UI checks), `06-extension.md` (capability → check map), `13-file-formats.md` (`pack.toml`, `layers.toml`, `docs/rules.md`); overview (rule ownership, SQ6, SQ7, SQ11, SQ13, SQ14, SQ16, SQ21).

## Global Constraints

- "Every check must prove itself": a planted violation per rule; no empty rules; the error says the fix, in this shape:
  ```
  R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
  Fix: use core.api.now(). Why: docs/rules.md#r-clock
  ```
- Levels: L = every level, M = medium and up, H = high only; answer rules (R-AI, R-APPEND, R-TENANT, R-PII) apply at every level.
- Planted violations live in `backend/tests/rules/planted/<rule slug>.py`.
- Boundary rules stay coarse: downward imports and `api.py`-only access. Both linters are generated from `architecture/layers.toml`, and a test checks they match it.
- Dependency settings by level: cooldown 1 / 3 / 7 days; CVE audit weekly / every PR / every PR + nightly; ruff security rules / + Semgrep / + security review.
- CI: `pull_request`, never `pull_request_target`; a read-only token; no secrets for outsider-triggered runs. CI runs `make verify` and `make e2e`.
- Moment budgets: pre-commit "seconds"; PR CI under 10 minutes.
- Build order: tier 1 (what `regulated-high` renders) in T1–T8; tier 2 (Low and Medium variants) in T9.
- R010, R006, no cost figures. Branch `v0-03-checks`.

## Review Focus

1. **Demo data that looks like personal data.** Seed logins on `example.test` and phone numbers in the reserved 555 range are not R-PII findings; a real-looking address or number is. → T4 `test_reserved_demo_values_are_allowed`.
2. **A check's tool is missing.** If Semgrep, gitleaks or OSV-Scanner isn't installed, the step fails and names the install command; it never passes silently. → T7 `test_missing_tool_fails_with_install_hint`.
3. **A banned name in a comment, a string or a doc.** `# don't call datetime.now()` and the planted folder itself are not violations. → T2 `test_comments_strings_and_planted_folder_are_ignored`.
4. **A renamed folder.** If a rule's allowed path or target glob no longer matches anything, verify fails for that rule by name. → T1 `test_rule_matching_no_files_fails`.
5. **A pattern with special characters.** A never whose pattern is `stripe.Charge`, `a+b` or `re.compile(` is matched literally and can't break the TOML or the regex. → T2 `test_patterns_are_literal`.

## How a check is tested here

As in plan 02: a static test in `tests/checks/` (render, assert files), then tests inside the rendered tree, run with `-m sample`. For every rule the order is: write the planted test → see it fail because the check doesn't exist → write the check → planted test passes (the check caught the violation) and `make verify` still passes on the clean tree.

---

## File structure

```
packs/django-react/pack.toml                       [capabilities.*] for all 30 ids
packs/django-react/checks/<capability>.toml.j2     instance data
packs/django-react/planted/<capability>.py.j2      the three-line planted test
packs/django-react/templates/tools/checks/{run,report,<capability>}.py
packs/django-react/templates/backend/tests/rules/{harness.py,test_registry.py,test_empty_rules.py}
packs/django-react/templates/backend/tests/architecture/test_layers_match.py
packs/django-react/templates/frontend/{eslint.rules.gen.js.j2,e2e/rules/*.spec.ts}
packs/django-react/templates/{.pre-commit-config.yaml.j2,.github/workflows/verify.yml.j2,.github/CODEOWNERS.j2}
tests/checks/test_*.py
```

---

### Task 1: Harness, runner, registry test, empty-rule check

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `templates/tools/checks/{run.py,report.py,rules.json.j2}`, `templates/backend/tests/rules/{harness.py,test_registry.py,test_empty_rules.py}`, `templates/backend/tests/rules/planted/__init__.py`
- Modify: `packs/django-react/pack.toml` (all 30 capability tables), `templates/tools/verify_steps.toml.j2`, `templates/pyproject.toml.j2` (pytest collects `planted/r_*.py`)
- Test: `tests/checks/test_harness.py`

**Interfaces:**
- Produces (rendered repo):
  - `report.broken(rule_id: str, path: str, line: int | None, what: str, fix: str) -> str` (the format above; `Why: docs/rules.md#<rule id lower-cased>`).
  - `Violation(rule, path, line, what, fix)`; each runner exposes `check(instances: list[dict], files: list[Path] | None) -> list[Violation]` and `targets(instance: dict) -> list[str]` (the globs it looks at).
  - `python tools/checks/run.py <capability> [--rule ID] [FILE…]` exits 1 and prints one `broken(...)` block per violation; `python tools/checks/run.py empty` fails for any active instance whose `targets` match no file.
  - `harness.plant(files: dict[str, str])`: a context manager that writes each file at its real path, refuses to overwrite an existing file, and removes them on exit, pass or fail. `harness.expect_broken(capability, rule_id, files)` plants, runs the check, and asserts exit 1 and output starting `"<rule_id> broken in "`. `harness.planted_<capability>(rule_id)` builds the breaking example from the instance's params.
  - `test_registry.py`: every rule in `.rekha/profile.json` (resolved list is written by the render to `tools/checks/rules.json`, owned) has a `docs/rules.md` entry, an instance in its capability's data file and its planted file, and the reverse; `pending` and `prose only` entries are exempt and must say why.
  - `pack.toml` capability tables: `template`, `planted`, optional `dest`, `planted_dest`, or `provided_by = "guard"` for the capabilities whose logic is plan 04's (`deny-read`, `git-guard`, `merge-guard`, `stop-check`, `test-integrity`, `generated-path`, `immutable-path`, `ask-gate`, `dep-gate`, `role-split`); those keep a `planted` template that calls the guard.

- [ ] **Step 1: Write the failing tests**

```python
def test_broken_message_is_the_spec_format():
    assert broken("R-CLOCK", "backend/modules/orders/checkout/service.py", 42, "datetime.now() used", "use core.api.now()") == (
        "R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.\n"
        "Fix: use core.api.now(). Why: docs/rules.md#r-clock")
def test_plant_removes_files_even_when_the_body_raises(): ...
def test_plant_refuses_to_overwrite(): ...
def test_pack_declares_all_30_capabilities(): assert set(pack.capabilities) == set(core_capability_ids)
def test_registry_test_fails_when_a_planted_file_is_missing(): ...      # delete r_never_1.py → fails naming R-NEVER-1
def test_registry_test_fails_for_a_rule_added_only_to_the_profile(): ...
def test_rule_matching_no_files_fails(): ...                            # rename the allowed folder → "R-NEVER-1 broken: its pattern matches no files"
def test_pending_rules_are_exempt_and_listed(): ...
def test_planted_tests_are_collected_by_pytest(): ...                   # r_*.py under planted/
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/checks/test_harness.py -q`
- [ ] **Step 3: Implement.** `tools/checks/*.py` are copied, stdlib plus the tool they wrap. Add verify steps `checks` (every runner, levels verify and full; fast mode passes changed files) and `empty-rules`.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: can any planted test pass without the check running?), commit.** `git commit -m "Checks: harness, runner, registry and empty-rule tests"`

---

### Task 2: `banned-api` (R-CLOCK, R-ENV, R-TODO, R-LINKS, R-PURE, R-STAGE, nevers)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `checks/banned_api.toml.j2`, `planted/banned_api.py.j2`, `templates/tools/checks/banned_api.py`, `templates/frontend/eslint.rules.gen.js.j2`
- Test: `tests/checks/test_banned_api.py`

**Interfaces:**
- Instance: `rule`, `side` (`backend|frontend`), `pattern` (a dotted name or literal text), `allowed` (globs), `only_in` (globs; empty = everywhere), `message`, `fix`.
- Backend: the runner calls ruff once per instance with an inline `flake8-tidy-imports.banned-api` entry, excluding that instance's `allowed` globs, so one rule's exception never lifts another rule. R-TODO uses ruff's TODO rules. Frontend: `eslint.rules.gen.js` (owned) holds one `no-restricted-syntax` / `no-restricted-imports` block per instance, scoped with `files` and `ignores`.
- Default instances: R-CLOCK (`datetime.datetime.now`, `datetime.date.today`, `time.time`, `django.utils.timezone.now`; allowed `backend/modules/core/**`; frontend `Date.now`, `new Date()` in `**/logic.ts`), R-ENV (`os.environ`, `os.getenv`; allowed `backend/config/env.py`; frontend `import.meta.env`; allowed `frontend/src/lib/config.ts`), R-LINKS (raw path strings and `href="/…"`; allowed `frontend/src/shared/links.ts`, `frontend/src/app/nav.ts`), R-PURE (`django.db`, `requests`, `httpx`, `os`, `modules.core.clock`; `only_in` `backend/modules/<critical>/**/logic.py`), R-STAGE (SQ14's names).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-CLOCK", "R-ENV", "R-TODO", "R-LINKS", "R-PURE", "R-STAGE", "R-NEVER-1"])
def test_planted_violation_is_caught(rule): assert run_planted("full-high", rule).passed
def test_clean_tree_has_no_violations(): ...
def test_allowed_path_lifts_only_its_own_rule(): ...            # payments may import stripe, still not datetime.now
def test_comments_strings_and_planted_folder_are_ignored(): ...
@pytest.mark.parametrize("pattern", ["stripe.Charge", "a+b", "re.compile(", 'say "hi"'])
def test_patterns_are_literal(pattern): ...                     # data file parses; check runs; only the literal matches
def test_r_pure_covers_only_h1_modules_logic_files(): ...
def test_message_names_file_line_and_fix(): ...
def test_r_clock_and_r_env_are_absent_at_low(): ...             # M rules
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS** (static and `-m sample`, both fixture profiles).
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: banned-api rules with planted violations"`

---

### Task 3: `boundary` (R-LAYERS, R-AI's import half, nevers)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `checks/boundary.toml.j2`, `planted/boundary.py.j2`, `templates/tools/checks/boundary.py`, `templates/backend/tests/architecture/test_layers_match.py`
- Modify: `templates/pyproject.toml.j2` (`[tool.importlinter]` generated from `layers`), `templates/frontend/eslint.config.js.j2` (boundaries zones)
- Test: `tests/checks/test_boundary.py`

**Interfaces:**
- import-linter contracts generated from `layers.toml`: one `layers` contract (top to bottom), one `forbidden` contract per module for imports of another module's non-`api` files, one `forbidden` contract for provider packages outside `modules.ai` *(if B4)*, one per `boundary` never (`from`, `to`). ESLint zones: `shared` → `features` → `app`; no feature imports another.
- `test_layers_match.py` parses `layers.toml`, the import-linter config and the ESLint zones and fails if any of the three names a different set or order.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule,files", [
    ("R-LAYERS", {"backend/modules/accounts/_planted.py": "from modules.orders import api"}),          # upward import
    ("R-LAYERS", {"backend/modules/orders/_planted.py": "from modules.payments.models import Payment"}), # not api.py
    ("R-LAYERS", {"frontend/src/features/a/_planted.ts": 'import "../b/logic"'}),
    ("R-AI",     {"backend/modules/orders/_planted.py": "import anthropic"}),
])
def test_planted_violation_is_caught(rule, files): ...
def test_layers_match_fails_when_a_module_is_added_to_one_side_only(): ...
def test_new_module_scaffold_keeps_all_three_in_step(): ...     # after `make new-module`, test_layers_match passes
def test_r_layers_absent_at_low_but_layers_toml_still_written(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: module and feature boundaries from layers.toml"`

---

### Task 4: Backend test rules (R-LOGS, R-PII, R-RULES, R-MAP)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `checks/{log_shape,pii_guard,rule_test,doc_fresh}.toml.j2`, matching `planted/*.py.j2` and `templates/tools/checks/*.py`, `templates/backend/modules/core/logging.py` (the redacting filter), `templates/backend/modules/core/tests/test_logging.py`
- Test: `tests/checks/test_backend_rules.py`

**Interfaces:**
- `log-shape`: every `logger.error|critical|warning` call inside an `except` block has `exc_info=True`, or is `logger.exception`.
- `pii-guard`: `core.logging.RedactingFilter` masks emails and phone numbers in log records (installed in `settings/base.py`); a scan of fixtures, seed files and `prompts/**` for email, phone and the instance's extra `patterns`. Allowed: the domains `example.com|org|net|test`, `*.test`, `*.invalid`, `localhost`, and phone numbers containing `555`.
- `rule-test` (R-RULES, read section 13's "R-PURE check" as this, SQ21): parse `docs/rules.md`; for every entry whose capability is `rule-test (module M; rule ID)`, a test function named `test_<slug>_table` must exist under `backend/modules/M/**/tests/`. Missing → reported as "rule without a test" and the rule is `pending` (SQ7).
- `doc-fresh` (R-MAP): `AGENTS.md` under 100 lines; every `make <target>` and every backticked path it names exists; every `AGENTS.md` has its `CLAUDE.md` stub. `doc_fresh.stale(root, today, days) -> list[Path]` (docs whose `last_verified` is older than `limits.doc_fresh_days`) is exported for plan 06; in verify stale docs are printed, not failed.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-LOGS", "R-PII", "R-RULES", "R-MAP", "R-NEVER-3"])   # R-NEVER-3: a rule-test never
def test_planted_violation_is_caught(rule): ...
def test_reserved_demo_values_are_allowed(): ...      # seed.py's logins pass; "ravi.k@gmail.com" in a fixture fails
def test_redacting_filter_masks_email_and_phone_in_message_and_args(): ...
def test_rule_without_a_test_is_reported_until_written(): ...
def test_agents_md_naming_a_missing_path_fails_with_that_path(): ...
def test_agents_md_at_100_lines_fails_and_99_passes(): ...
def test_malformed_rules_md_entry_fails_naming_the_line(): ...
def test_r_pii_absent_when_b2_is_none(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** The `docs/rules.md` parser lives in `tools/checks/registry.py`: `parse(text) -> list[Entry(id, text, capability, params, check, planted, why, line)]`, raising `RegistryError(line, message)`; plan 06 imports it.
- [ ] **Step 4: Run, expect PASS.** · [ ] **Step 5: Review, commit.** `git commit -m "Checks: log shape, personal data, rule tests, doc freshness"`

---

### Task 5: Data rules (R-APPEND, R-TENANT, R-AI's go-live half)

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `checks/{immutable_record,scoped_data,ai_gate}.toml.j2`, matching `planted/*.py.j2`, `templates/backend/modules/core/{append_only.py,scoping.py}`, `templates/backend/modules/core/tests/test_{append_only,scoping}.py`, `templates/backend/tests/rules/test_{append_only,tenant_leak,ai_gate}.py`
- Test: `tests/checks/test_data_rules.py`

**Interfaces:**
- `core.api.AppendOnly(model_label: str)`: a migration operation that installs a Postgres trigger refusing `UPDATE` and `DELETE` on the table (and removes it on reverse). `test_append_only.py`: for each `immutable-record` instance (B5 entries and nevers), the table has the trigger and an update and a delete both raise; a table not created yet is `pending`.
- `core.api.ScopedModel` (abstract; an `organisation` foreign key and a default manager that raises `UnscopedQuery` outside `core.api.scoped(org)`), `core.api.scoped(org)` (context manager), `core.api.unscoped(reason: str)` (explicit, logged). `test_tenant_leak.py`: every concrete model outside `accounts` and `core` subclasses `ScopedModel` or is listed in the instance's `exempt`; rows made under organisation A are invisible under B.
- `ai-gate`: `test_ai_gate.py` fails if any job in `modules/ai/live.toml` lacks a record `evals/<job>/v<N>.json` with the live settings, `runs_per_case` ≥ 3, `safety_failed` = 0, and for `kind = "manual"` an existing `evidence` folder. (The go-live wrapper that writes `live.toml` is plan 04 T6.)

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-APPEND", "R-TENANT", "R-AI", "R-NEVER-2"])    # R-NEVER-2: an immutable-record never
def test_planted_violation_is_caught(rule): ...
def test_trigger_blocks_update_delete_and_queryset_bulk_update(): ...
def test_trigger_is_removed_on_migration_reverse(): ...
def test_unscoped_query_raises_with_the_fix_in_the_message(): ...
def test_unscoped_needs_a_reason(): ...
def test_model_without_scoping_fails_the_leak_test_by_name(): ...
def test_live_prompt_without_record_or_with_a_failed_safety_case_fails(): ...
def test_rules_absent_without_their_answers(): ...       # E3 = no, B4 = no, no B5 and no immutable-record never
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: can raw SQL, `bulk_update`, a second manager or a related lookup get round either guard? Add a test for each that can), commit.** `git commit -m "Checks: append-only records, organisation scoping, AI go-live gate"`

---

### Task 6: UI rules (R-NAV, R-ROLES, R-A11Y, R-TOKENS, R-STATES)

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `checks/{nav_map,a11y,design_tokens,ui_states}.toml.j2`, matching `planted/*.py.j2`, `templates/frontend/src/app/nav.test.ts`, `templates/frontend/src/app/states.test.tsx`, `templates/frontend/e2e/rules/{roles.spec.ts,a11y.spec.ts,keyboard.spec.ts}`, `templates/frontend/e2e/rules/__snapshots__/menu.<role>.aria.yml.j2`, `templates/backend/tests/rules/test_api_roles.py`
- Modify: `templates/frontend/eslint.rules.gen.js.j2` (R-TOKENS)
- Test: `tests/checks/test_ui_rules.py`

**Interfaces:**
- `nav-map` (R-NAV): `nav.test.ts` — every route file has a `screens` entry and the reverse; one entry per `canonicalFor`; every role has one `homeFor`. (R-ROLES): one committed aria snapshot of the menu per role; `roles.spec.ts` signs in as each role, compares the snapshot, clicks every menu item and tab (no 404, no error screen); `test_api_roles.py` calls every Ninja route as every role and compares the status with `require_role`.
- `a11y`: `a11y.spec.ts` runs axe on every screen in `nav.ts` as each role that sees it, with tags `wcag2a, wcag2aa` when F3 = `aa`, failing on `serious` and `critical`; `keyboard.spec.ts` walks the first flow with the keyboard only.
- `design-tokens`: ESLint bans arbitrary Tailwind values (`bg-[#…]`, `p-[13px]`), the `style` prop, and raw `<button>`, `<input>`, `<select>`, `<textarea>`, `<table>` outside `shared/ui`.
- `ui-states`: `states.test.tsx` renders each screen with MSW answering slowly, with an empty list and with a 500, and expects the `Skeleton`, `EmptyState` and `ErrorState` components for every state the entry declares; an entry declaring fewer than all three fails.
- Browser-based planted tests run the same spec against a planted page or a planted copy of `nav.ts`, through `harness.run_playwright(spec, env)`; they carry `@pytest.mark.browser` and run under `make e2e`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-NAV", "R-ROLES", "R-A11Y", "R-TOKENS", "R-STATES"])
def test_planted_violation_is_caught(rule): ...
# plants: a route with no nav entry; a role added to another role's screen; a button with no name;
#         className="p-[13px]"; a screen whose entry declares only ["loading"]
def test_server_and_menu_disagreeing_fails_r_roles(): ...
def test_a11y_tags_follow_f3(): ...
def test_r_tokens_and_r_states_absent_at_low_and_r_a11y_present(): ...
def test_one_menu_snapshot_per_role(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS** (`make verify` and `make e2e` in both rendered fixtures).
- [ ] **Step 5: Review (Opus: each planted case fails for the stated reason, read the Playwright output), commit.** `git commit -m "Checks: screen map, roles, accessibility, tokens, states"`

---

### Task 7: Dependencies and code security (R-COOLDOWN, R-LOCK, R-CVE, R-SAST, R-SECRETS scan)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `checks/{dep_cooldown,dep_lock,dep_audit,sast,secret_scan}.toml.j2`, matching `planted/*.py.j2` and `templates/tools/checks/*.py`, `templates/.rekha/exceptions.toml`, `templates/tools/checks/exceptions.py`, `templates/semgrep.yml` *(M and up)*, `templates/.gitleaks.toml`
- Test: `tests/checks/test_dependency_rules.py`

**Interfaces:**
- `exceptions.load(root) -> list[Exception_(rule, target, reason, expires: date, decision)]`; `exceptions.active(rule, target, today) -> bool`; an entry without `reason`, `expires` or `decision` is itself a violation.
- `dep-cooldown`: uv `exclude-newer`, pnpm `minimumReleaseAge` and Renovate's `minimumReleaseAge` all equal `derived.dep.cooldown_days`; a per-package exception must be in `exceptions.toml` and unexpired.
- `dep-lock`: both lockfiles exist and are in step (`uv lock --check`, `pnpm install --frozen-lockfile --lockfile-only`); pnpm runs install scripts only for the packages `pnpm-workspace.yaml`'s `allowBuilds` map names (rendered empty, `allowBuilds: {}`), and the check refuses `dangerouslyAllowAllBuilds`, `strictDepBuilds: false` and the settings pnpm 12 no longer reads (`onlyBuiltDependencies` and the like), which would look like an allow list and not be one; at High uv `no-build = true`. *(Corrected 2026-12-21, plan 08 T14: this line said `onlyBuiltDependencies` is an explicit list; the build used `allowBuilds`.)*
- `dep-audit`: `dep_audit.run(root) -> list[Finding]` runs pip-audit and OSV-Scanner over both lockfiles, drops findings with an active exception, and writes `.rekha/logs/audit.json` (`{"ts","findings":n}`). Not a verify step: it runs as `make health ONLY=dep-audit` (SQ16) from the workflows at the level's pace.
- `sast`: ruff's `S` rules at every level; Semgrep with `semgrep.yml` at M and up. `secret-scan`: gitleaks over staged files (pre-commit) and the whole tree (CI).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-COOLDOWN", "R-LOCK", "R-CVE", "R-SAST", "R-SECRETS"])
def test_planted_violation_is_caught(rule): ...
# plants: cooldown set to 0 in pnpm-workspace.yaml; a package added to pyproject without relocking;
#         a recorded audit finding with no exception; subprocess with shell=True; a fake key in the gitleaks test format
def test_expired_exception_stops_excusing(): ...
def test_exception_without_reason_expiry_or_decision_is_a_violation(): ...
def test_missing_tool_fails_with_install_hint(): ...        # PATH without semgrep / gitleaks / osv-scanner
def test_audit_writes_its_log(): ...
def test_semgrep_only_at_medium_and_up(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** The audit planted test feeds `dep_audit` a recorded scanner output, so it needs no network. · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: cooldown, lockfiles, CVE triage, code security, secret scan"`

---

### Task 8: Commit and PR moments (pre-commit, `verify.yml`, R-PR, CODEOWNERS)

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `templates/.pre-commit-config.yaml.j2`, `templates/.github/workflows/verify.yml.j2`, `templates/.github/CODEOWNERS.j2` *(M and up, SQ13)*, `checks/pr_shape.toml.j2`, `planted/pr_shape.py.j2`, `templates/tools/checks/pr_shape.py`, `checks/guard_owners.toml.j2`, `planted/guard_owners.py.j2`, `templates/tools/checks/guard_owners.py`
- Test: `tests/checks/test_ci.py`

**Interfaces:**
- pre-commit: stage `pre-commit` runs format, lint, the `checks` runner on staged files, gitleaks, `tools/api.py --check`; stage `pre-push` runs `make verify-fast`. No `--no-verify` escape is documented anywhere.
- `verify.yml`: on `pull_request` and pushes to `main`; `permissions: contents: read`; jobs `verify` (`make setup`, `make verify`) and `e2e` (`make e2e`), then `pr-shape`, the audit when `derived.dep.audit` includes `pr`, and plan 04's `python tools/guard/ci.py`. The job named `verify` is the required check.
- `pr_shape.check(body: str) -> list[Violation]`: each of section 08's six headings (Decision, What changed, Tests, Checked as a user, Reviews, Defaulted) exists and has text other than the template's placeholder; "Defaulted" may say "None".
- `guard_owners`: CODEOWNERS lists `.claude/**`, `.rekha/**`, `tools/guard/**`, `.github/**`, `Makefile`, `.pre-commit-config.yaml`, each owned by `identities.owner_github_login` (a placeholder line with a clear TODO until init step 10 fills it; the check fails while the placeholder remains and a GitHub remote exists).

- [ ] **Step 1: Write the failing tests**

```python
def test_workflow_uses_pull_request_and_a_read_only_token():
    wf = yaml.safe_load(rendered("full-high")/".github/workflows/verify.yml")
    assert "pull_request_target" not in wf[True] and wf["permissions"] == {"contents": "read"}
def test_workflow_runs_make_targets_only(): ...          # every `run:` line starts with `make ` or `uv run python tools/`
def test_audit_step_follows_the_level(): ...             # absent at low, present at medium and high
def test_pre_push_runs_verify_fast(): ...
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-PR", "R-GUARDS"])
def test_planted_violation_is_caught(rule): ...          # a body with an empty Tests section; CODEOWNERS missing tools/guard/**
def test_pr_template_placeholder_text_counts_as_empty(): ...
def test_codeowners_only_at_medium_and_up(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: section 07's "CI agents" rules against the workflow), commit.** `git commit -m "Checks: pre-commit, PR workflow, PR shape, code owners"`

---

### Task 9: Tier 2 — Low and Medium variants, remaining never kinds

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `planted/{immutable_path,generated_path,ask_gate}.py.j2` (they call plan 04's guard through `harness.run_guard(tool_call: dict) -> Decision`)
- Test: `tests/checks/test_variants.py`, `tests/fixtures/profiles/mid-medium.json`, `tests/fixtures/profiles/all-nevers.json` (High, one never per menu row)

**Interfaces:**
- Consumes: `python tools/guard/hook.py pre-tool-use` (04 T1).

- [ ] **Step 1: Write the failing tests**

```python
def test_every_never_kind_renders_and_is_caught():       # one never per menu row, nine kinds
    for kind in NEVER_MENU: assert run_planted("all-nevers", f"R-NEVER-{i}").passed
@pytest.mark.parametrize("profile,present,absent", [
    ("min-low",    {"R-SAST", "R-A11Y", "R-PURE"}, {"R-LAYERS", "R-TOKENS", "R-GUARDS"}),
    ("mid-medium", {"R-LAYERS", "R-TOKENS", "R-GUARDS", "R-ASK"}, set()),
])
def test_level_variants(profile, present, absent): ...
@pytest.mark.sample
def test_medium_profile_verifies_and_catches_its_planted_violations(): ...
def test_prose_only_never_is_in_rules_md_and_has_no_planted_file(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Checks: level variants and the remaining never kinds"`

---

## Self-review notes

- Every rule in section 05's table is in a task here or in plan 04 (overview's ownership table); review-only rules (400 changed lines, no logic in endpoints, no fetching in `View.tsx`) go to the reviewers in plan 05.
- "The ratchet" is deferred to `adopt` by the spec; nothing here.
