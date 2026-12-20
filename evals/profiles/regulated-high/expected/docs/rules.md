---
last_verified: 2026-12-20
---
# Rules

Every rule this repo keeps, one entry each: what it says, the kind of check that holds it, the planted violation that proves the check works, and why it exists. `make health`, the reviewers and the R-RULES check read this file.

- **Add or change a rule** with the add-check skill: the owner's yes, then `make decision`, then the check, its planted test and the entry here.
- **Pending** means the check waits for code that doesn't exist yet. When that code lands, `make rule-activate RULE=<id> TARGET=<what it waits for> DECISION=<id>` turns it on, with the owner's decision; leave `DECISION` out for a never the owner gave in the interview, unchanged since (decision 0001 is the yes). Nothing turns it back.
- **Prose only** means no check fits, so the reviewers read it on every change.

## The owner's rules

<a name="r-never-1"></a>
### R-NEVER-1: Never call the payment provider outside payments
- Capability: banned-api (pattern `payment_provider`; allowed `backend/modules/payments/**`)
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_never_1.py
- Why: the owner, decision 0001

<a name="r-never-2"></a>
### R-NEVER-2: Never change a signed agreement
- Capability: immutable-record (table `orders.SignedAgreement`)
- Check: a Postgres trigger, AppendOnly in the model's migration, refuses UPDATE, DELETE and TRUNCATE on the table (backend/tests/rules/test_append_only.py checks it is there); tools/checks/run.py immutable-record: no ORM call, raw SQL or migration changes or deletes its rows, and nothing switches the trigger off
- Planted violation: pending (the model orders.SignedAgreement isn't written yet)
- Why: the owner, decision 0001

<a name="r-never-3"></a>
### R-NEVER-3: Never send an order reminder after 9 pm
- Capability: rule-test (module `orders`)
- Check: tools/checks/run.py rule-test: docs/rules.md is read, and each behaviour rule needs a test_<rule slug>_table in its module that pytest runs, parametrized over its cases
- Planted violation: pending (the table test for R-NEVER-3 in module orders isn't written yet)
- Why: the owner, decision 0001
- Entry points: none yet

## Rekha's defaults

<a name="r-secrets"></a>
### R-SECRETS: Never read `.env` files or print secrets
- Capability: deny-read, secret-scan
- Check: the pack's deny-read check; tools/checks/run.py secret-scan: gitleaks (pinned, installed by make setup, its sha256 checked at every run) with its default rules over every file git would commit, its findings redacted; gitleaks:allow comments and .gitleaksignore files change nothing
- Planted violation: backend/tests/rules/planted/r_secrets_scan.py
- Why: a Rekha default, on from Low

<a name="r-git"></a>
### R-GIT: No force-push, no `--no-verify`, no commits to main
- Capability: git-guard
- Check: the pack's git-guard check
- Planted violation: none
- Why: a Rekha default, on from Low

<a name="r-merge"></a>
### R-MERGE: Agents never merge
- Capability: merge-guard
- Check: the pack's merge-guard check
- Planted violation: none
- Why: a Rekha default, on from Low; follows answer C2

<a name="r-tests"></a>
### R-TESTS: Never skip or delete a test to get green
- Capability: test-integrity
- Check: the pack's test-integrity check
- Planted violation: none
- Why: a Rekha default, on from Low

<a name="r-gen"></a>
### R-GEN: Never edit generated files
- Capability: generated-path
- Check: plan 04's hook (tools/guard/hook.py pre-tool-use) blocks any edit to a generated file; tools/checks/generated_path.py plants a write to each generated glob, and backend/tests/rules/planted sends it through the hook
- Planted violation: backend/tests/rules/planted/r_gen.py
- Why: a Rekha default, on from Low

<a name="r-migr"></a>
### R-MIGR: Never edit a committed migration
- Capability: immutable-path
- Check: plan 04's hook blocks any edit to a file under the glob once it is on the protected branch (until then it may change); tools/checks/immutable_path.py plants an edit to a file that is on main, and the planted test sends it through the hook (it skips while no such file is committed)
- Planted violation: backend/tests/rules/planted/r_migr.py
- Why: a Rekha default, on from Low

<a name="r-done"></a>
### R-DONE: Never finish with failing checks
- Capability: stop-check
- Check: the pack's stop-check check
- Planted violation: none
- Why: a Rekha default, on from Low

<a name="r-guards"></a>
### R-GUARDS: Guard files change only with a decision
- Capability: guard-owners
- Check: tools/checks/run.py guard-owners: .github/CODEOWNERS (and any other CODEOWNERS GitHub would read) makes the owner, and only the owner, code owner of every guard path (the agent's settings, Rekha's files, the guard and the checks, the workflows, git hooks, every name `make` reads, the pre-commit config, pnpm-workspace.yaml, renovate.json, and the decisions unless an agent merges at Medium or High, R056), judged as GitHub does, the last matching line winning and lines split as GitHub splits them; the placeholder owner left until init step 10 fails once the repo is on GitHub. The pull request workflow also runs tools/guard/ci.py from the base branch, which fails an owned file changed without a decision
- Planted violation: backend/tests/rules/planted/r_guards.py
- Why: a Rekha default, on from Medium

<a name="r-layers"></a>
### R-LAYERS: Modules import only lower modules' public API
- Capability: boundary
- Check: tools/checks/run.py boundary: import-linter contracts built from architecture/layers.toml, and the frontend's eslint-plugin-boundaries rules
- Planted violation: backend/tests/rules/planted/r_layers.py
- Why: a Rekha default, on from Medium

<a name="r-clock"></a>
### R-CLOCK: Read time only through `core`, or as a passed-in argument in pure logic
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_clock.py
- Why: a Rekha default, on from Medium

<a name="r-env"></a>
### R-ENV: Read environment variables only in the config file
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_env.py
- Why: a Rekha default, on from Medium

<a name="r-logs"></a>
### R-LOGS: Logged errors carry the traceback
- Capability: log-shape
- Check: tools/checks/run.py log-shape: every log call at warning or above inside an except block passes exc_info, or is logger.exception
- Planted violation: backend/tests/rules/planted/r_logs.py
- Why: a Rekha default, on from Medium

<a name="r-pii"></a>
### R-PII: No personal data in logs, fixtures or prompts
- Capability: pii-guard (places `logs`, `fixtures`, `prompts`; data `personal`, `health-children`)
- Check: tools/checks/run.py pii-guard: a scan of tests, fixtures, seed data and prompts for real-looking email, phone, id and card values, and of backend code for personal fields reaching a log line, an error or a prompt; modules/core/logging.py masks emails and phone numbers in every log line
- Planted violation: backend/tests/rules/planted/r_pii.py
- Why: a Rekha default, on from Low; follows answer B2

<a name="r-ai"></a>
### R-AI: Only the AI module calls providers; a prompt goes live only after a passing eval run at live settings (model, temperature, tools), several runs per case; failing safety cases block; image and audio jobs need a recorded manual eval with an evidence folder
- Capability: boundary, ai-gate
- Check: tools/checks/run.py boundary: import-linter contracts built from architecture/layers.toml, and the frontend's eslint-plugin-boundaries rules; tools/checks/run.py ai-gate: every job in backend/modules/ai/live.toml has an eval record at its live model, temperature and tools, with at least 3 runs per case, every case passed and no safety case failed, the sha256 of the prompt text it ran, and a manual eval's evidence folder under docs/research/
- Planted violation: backend/tests/rules/planted/r_ai.py, backend/tests/rules/planted/r_ai_gate.py
- Why: a Rekha default, on from Low; follows answer B4

<a name="r-tenant"></a>
### R-TENANT: Every query is scoped to one organisation
- Capability: scoped-data
- Check: ScopedModel's managers refuse queries outside scoped(organisation) and see one organisation's rows inside it (backend/tests/rules/test_tenant_leak.py checks every model and manager); tools/checks/run.py scoped-data: every model outside accounts and core is a ScopedModel, with no unscoped manager, no raw SQL, and its keys to shared tables hidden
- Planted violation: backend/tests/rules/planted/r_tenant.py
- Why: a Rekha default, on from Low; follows answer E3

<a name="r-append"></a>
### R-APPEND: Named records are never changed or deleted
- Capability: immutable-record (table `orders.SignedAgreement`)
- Check: a Postgres trigger, AppendOnly in the model's migration, refuses UPDATE, DELETE and TRUNCATE on the table (backend/tests/rules/test_append_only.py checks it is there); tools/checks/run.py immutable-record: no ORM call, raw SQL or migration changes or deletes its rows, and nothing switches the trigger off
- Planted violation: pending (the model orders.SignedAgreement isn't written yet)
- Why: a Rekha default, on from Low; follows answer B5

<a name="r-stage"></a>
### R-STAGE: No new feature switches or "off by default" without the owner
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_stage.py
- Why: a Rekha default, on from Low; follows answer S1

<a name="r-ask"></a>
### R-ASK: Ask-first items wait for the owner
- Capability: ask-gate
- Check: plan 04's hook blocks a change to what is on the ask-first list (a new migration that does more than add tables or columns, at Medium and up; at High also the production settings and make add-dep; a never's own paths and commands) until a decision on the branch quotes the owner and names it (R034), and tools/guard/ci.py fails a pull request that changes a listed file without one (R052); tools/checks/ask_gate.py plants each one, and the planted test sends them through the hook, where no decision grants them, and expects the block
- Planted violation: backend/tests/rules/planted/r_ask.py
- Why: a Rekha default, on from Medium

<a name="r-nav"></a>
### R-NAV: Every screen is in the screen map, and the reverse; one canonical page per entity; every role has a home screen
- Capability: nav-map
- Check: tools/checks/run.py nav-map: nav.ts is read as plain data and compared with the route files (lazy halves too), the roles, role_screens.json, the menu snapshots, each route's requireScreen guard and the API's auth (closed by default; only require_screen and require_role narrow it), and no screen's path or label is written outside nav.ts and links.ts (as a string, a link's text or name, a page heading or a hand-made item's label); frontend/src/app/nav.test.ts and the Playwright spec e2e/rules/roles.spec.ts check the same in the router and the browser, and backend/tests/rules/test_api_roles.py calls every API route as every role
- Planted violation: backend/tests/rules/planted/r_nav.py
- Why: a Rekha default, on from Low

<a name="r-links"></a>
### R-LINKS: Links only through `links.ts` and typed routes; no raw paths
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_links.py
- Why: a Rekha default, on from Low

<a name="r-roles"></a>
### R-ROLES: Each role sees exactly its menus and tabs, and the server agrees
- Capability: nav-map
- Check: tools/checks/run.py nav-map: nav.ts is read as plain data and compared with the route files (lazy halves too), the roles, role_screens.json, the menu snapshots, each route's requireScreen guard and the API's auth (closed by default; only require_screen and require_role narrow it), and no screen's path or label is written outside nav.ts and links.ts (as a string, a link's text or name, a page heading or a hand-made item's label); frontend/src/app/nav.test.ts and the Playwright spec e2e/rules/roles.spec.ts check the same in the router and the browser, and backend/tests/rules/test_api_roles.py calls every API route as every role
- Planted violation: backend/tests/rules/planted/r_roles.py
- Why: a Rekha default, on from Low

<a name="r-a11y"></a>
### R-A11Y: No serious accessibility failures
- Capability: a11y (level `aa`)
- Check: tools/checks/run.py a11y: labels, alt text, button names, keyboard reach, focus rings (classes and CSS), reduced motion and 44px targets read from the code; frontend/e2e/rules/a11y.spec.ts runs axe on every screen as each role that has it (serious and critical findings fail), and keyboard.spec.ts walks the first flow by keyboard
- Planted violation: backend/tests/rules/planted/r_a11y.py
- Why: a Rekha default, on from Low

<a name="r-tokens"></a>
### R-TOKENS: Styles only from the design tokens and shared components
- Capability: design-tokens
- Check: tools/checks/run.py design-tokens: every string, class and style of the frontend's code and CSS is read, with no arbitrary Tailwind value, no style prop, no raw colour or font, and no raw button, input, select, textarea or table outside src/shared/ui
- Planted violation: backend/tests/rules/planted/r_tokens.py
- Why: a Rekha default, on from Medium

<a name="r-states"></a>
### R-STATES: Every screen handles loading, empty and error
- Capability: ui-states
- Check: tools/checks/run.py ui-states: each route's imports are followed, and a screen that shows data must declare and render loading, empty and error (the shared LoadingState, EmptyState and ErrorState); frontend/src/app/states.test.tsx renders each screen slow, empty and failing
- Planted violation: backend/tests/rules/planted/r_states.py
- Why: a Rekha default, on from Medium

<a name="r-pure"></a>
### R-PURE: Critical rules live only in `logic.py`, which is pure
- Capability: banned-api (modules `orders`, `payments`)
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_pure.py
- Why: a Rekha default, on from Low; follows answer H1

<a name="r-rules"></a>
### R-RULES: Every behaviour rule in `docs/rules.md` has its table test once what it applies to is built; at High, also a test through each real way in, for the blocked case, the allowed case and the boundary
- Capability: rule-test
- Check: tools/checks/run.py rule-test: docs/rules.md is read, and each behaviour rule needs a test_<rule slug>_table in its module that pytest runs, parametrized over its cases
- Planted violation: backend/tests/rules/planted/r_rules.py
- Why: a Rekha default, on from Low

<a name="r-deps"></a>
### R-DEPS: Agents add only real, established packages
- Capability: dep-gate (gate `ask`)
- Check: the pack's dep-gate check
- Planted violation: none
- Why: a Rekha default, on from Low

<a name="r-cooldown"></a>
### R-COOLDOWN: New releases wait before install
- Capability: dep-cooldown (days `7`)
- Check: tools/checks/run.py dep-cooldown: uv's exclude-newer, pnpm's minimumReleaseAge and Renovate's minimumReleaseAge equal the level's cooldown, nothing switches pnpm's lockfile age check off, uv.lock holds no file uploaded inside the cooldown, every per-package exemption has an exception, and so has every package locked from a git repository or a URL; pnpm's settings are all in pnpm-workspace.yaml (no include, config packages or pnpmfile); pnpm refuses a too-new pnpm-lock.yaml entry at each locked install
- Planted violation: backend/tests/rules/planted/r_cooldown.py
- Why: a Rekha default, on from Low

<a name="r-lock"></a>
### R-LOCK: Installs are locked and container images pinned by digest; package build code runs only when allowed
- Capability: dep-lock (source_builds `false`)
- Check: tools/checks/run.py dep-lock: every Python project and pnpm workspace has its lockfile, not git-ignored, in step with it (`uv lock --check --offline`, `pnpm install --frozen-lockfile --lockfile-only --offline`) and hashing every file; install scripts run only for allowBuilds' packages (no include, config packages or pnpmfile sets them elsewhere), and at High uv never builds from source
- Planted violation: backend/tests/rules/planted/r_lock.py
- Why: a Rekha default, on from Low

<a name="r-cve"></a>
### R-CVE: Known vulnerabilities are triaged, not ignored and not blindly bumped
- Capability: dep-audit (audit `pr+nightly`)
- Check: tools/checks/dep_audit.py (network; the workflows, at the level's pace): OSV-Scanner (pinned, sha256-checked) over uv.lock and pnpm-lock.yaml, each finding fixed or excepted, logged in .rekha/logs/audit.json; tools/checks/run.py dep-audit (offline): every exception has a reason, the day it was written, an expiry at most 90 days later and a decision, and recorded reports are triaged
- Planted violation: backend/tests/rules/planted/r_cve.py
- Why: a Rekha default, on from Low

<a name="r-sast"></a>
### R-SAST: Common AI-written flaws are caught
- Capability: sast (semgrep `true`)
- Check: tools/checks/run.py sast: ruff's security rules (S) over the backend, migrations and generated files too, `# noqa` ignored; from Medium, Semgrep (pinned, its own environment) with tools/checks/scanners/semgrep.yml over the backend and the frontend, `# nosemgrep` ignored
- Planted violation: backend/tests/rules/planted/r_sast.py
- Why: a Rekha default, on from Low

<a name="r-rolesplit"></a>
### R-ROLESPLIT: No role holds untrusted text, production data or keys, and a way to act, all at once
- Capability: role-split
- Check: the pack's role-split check
- Planted violation: none
- Why: a Rekha default, on from Low

<a name="r-pr"></a>
### R-PR: PRs have every required section filled
- Capability: pr-shape
- Check: tools/checks/pr_shape.py, in the pull request workflow: the PR's body (read from the event file, never through a shell) has each of section 08's seven headings with something written under it; a section holding only the template's placeholder (an HTML comment) or a word like N/A is empty, and only Defaulted and Picks made for you may say None. tools/checks/run.py pr-shape checks a body saved as `*.pr.md` the same way
- Planted violation: backend/tests/rules/planted/r_pr.py
- Why: a Rekha default, on from Low

<a name="r-todo"></a>
### R-TODO: Every TODO has a task id or a date
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_todo.py
- Why: a Rekha default, on from Low

<a name="r-map"></a>
### R-MAP: AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists.
- Capability: doc-fresh
- Check: tools/checks/run.py doc-fresh: every AGENTS.md is under 100 lines, names only paths, modules and make targets that exist, and has its CLAUDE.md; docs past their last_verified limit are reported
- Planted violation: backend/tests/rules/planted/r_map.py
- Why: a Rekha default, on from Low
