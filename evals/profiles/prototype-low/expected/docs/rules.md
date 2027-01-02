---
last_verified: 2026-12-20
---
# Rules

Every rule this repo keeps, one entry each: what it says, the kind of check that holds it, the planted violation that proves the check works, and why it exists. `make health`, the reviewer and the R-RULES check read this file.

- **Add or change a rule** with the add-check skill: the owner's yes, then `make decision`, then the check, its planted test and the entry here.
- **Pending** means the check waits for code that doesn't exist yet. When that code lands, `make rule-activate RULE=<id> TARGET=<what it waits for>` turns it on. Nothing turns it back.
- **Prose only** means no check fits, so the reviewer reads it on every change.
- **Entry points** are the ways in that a rule about behaviour holds in, each tested: ``- Entry points: endpoint `POST /api/orders/{id}/cancel`; job `orders.expire` ``. One it can't be broken through goes on a line of its own, with why: ``- Not applicable: endpoint `GET /api/orders` (it only reads)``. `make context MODULE=<module>` lists a module's ways in.

## The owner's rules

<a name="r-never-1"></a>
### R-NEVER-1: Never call the slot-calendar service outside the bookings module
- Capability: banned-api (pattern `slot_calendar`; allowed `backend/modules/bookings/**`)
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_never_1.py
- Why: the owner, decision 0001

<a name="r-never-2"></a>
### R-NEVER-2: Never promise a collection time the shop hasn't confirmed
- Capability: prose only (Promises are written by people in free text; no pattern catches them)
- Check: none; the reviewer reads it
- Planted violation: none (prose only)
- Why: the owner, decision 0001

<a name="r-never-3"></a>
### R-NEVER-3: Never take a booking for a time that has passed
- Capability: rule-test (module `bookings`)
- Check: tools/checks/run.py rule-test: docs/rules.md is read, and each behaviour rule needs a test_<rule slug>_table in its module that pytest runs, parametrized over its cases
- Planted violation: pending (the table test for R-NEVER-3 in module bookings isn't written yet)
- Why: the owner, decision 0001
- Entry points: none yet

## Rekha's defaults

<a name="r-secrets"></a>
### R-SECRETS: Never read `.env` files or print secrets
- Capability: deny-read, secret-scan
- Check: the pack's deny-read check; tools/checks/run.py secret-scan: gitleaks (pinned, installed by make setup, its sha256 checked at every run) with its default rules over every file git would commit, its findings redacted; gitleaks:allow comments and .gitleaksignore files change nothing
- Planted violation: backend/tests/rules/planted/r_secrets_scan.py
- Why: a Rekha default

<a name="r-git"></a>
### R-GIT: No force-push, no `--no-verify`, no commits to main
- Capability: git-guard
- Check: the pack's git-guard check
- Planted violation: none
- Why: a Rekha default

<a name="r-tests"></a>
### R-TESTS: Never skip or delete a test to get green
- Capability: test-integrity
- Check: tools/checks/run.py test-integrity: a change adds no skip, xfail, only or todo marker, and a deleted test file is named; a change is compared with main (tools/checks/against_main.py), and the planted test makes one in a scratch repo
- Planted violation: backend/tests/rules/planted/r_tests.py
- Why: a Rekha default

<a name="r-gen"></a>
### R-GEN: Never edit generated files
- Capability: generated-path
- Check: tools/checks/run.py generated-path: a generated file changes only together with what it is made from; a change is compared with main (tools/checks/against_main.py), and the planted test makes one in a scratch repo
- Planted violation: backend/tests/rules/planted/r_gen.py
- Why: a Rekha default

<a name="r-migr"></a>
### R-MIGR: Never edit a committed migration
- Capability: immutable-path
- Check: tools/checks/run.py immutable-path: a file under the glob that is on main never changes; a change is compared with main (tools/checks/against_main.py), and the planted test makes one in a scratch repo
- Planted violation: backend/tests/rules/planted/r_migr.py
- Why: a Rekha default

<a name="r-layers"></a>
### R-LAYERS: Modules import only lower modules' public API
- Capability: boundary
- Check: tools/checks/run.py boundary: import-linter contracts built from architecture/layers.toml, and the frontend's eslint-plugin-boundaries rules
- Planted violation: backend/tests/rules/planted/r_layers.py
- Why: a Rekha default

<a name="r-clock"></a>
### R-CLOCK: Read time only through `core`, or as a passed-in argument in pure logic
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_clock.py
- Why: a Rekha default; a warning, never a failure

<a name="r-env"></a>
### R-ENV: Read environment variables only in the config file
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_env.py
- Why: a Rekha default; a warning, never a failure

<a name="r-logs"></a>
### R-LOGS: Logged errors carry the stack trace
- Capability: log-shape
- Check: tools/checks/run.py log-shape: every log call at warning or above inside an except block passes exc_info, or is logger.exception
- Planted violation: backend/tests/rules/planted/r_logs.py
- Why: a Rekha default; a warning, never a failure

<a name="r-ask"></a>
### R-ASK: Ask-first items wait for the owner
- Capability: ask-gate
- Check: tools/checks/run.py ask-gate: a migration that changes or deletes what is stored, and a never's own files, come with a decision that quotes the owner and names the file; a change is compared with main (tools/checks/against_main.py), and the planted test makes one in a scratch repo. A never's commands are refused by the guard (.claude/guard/guard.py)
- Planted violation: backend/tests/rules/planted/r_ask.py
- Why: a Rekha default

<a name="r-nav"></a>
### R-NAV: Every screen is in the screen map, and the reverse, and people can reach it; one canonical page per entity; every role has a home screen
- Capability: nav-map
- Check: tools/checks/run.py nav-map: nav.ts is read as plain data and compared with the route files (lazy halves too), the roles, role_screens.json, the menu snapshots, each route's requireScreen guard and the API's auth (closed by default; only the accounts module's guards for a screen or a role narrow it), a page no menu shows names the screen it is reached from, shares a role with it and can be reached (from the shell, the public pages and the menus' screens, through the links each page's files use, or from outside with openedFrom), no link helper and no file of src/features or src/shared is left over, no route file hides the ones under it, and no screen's path or label is written outside nav.ts and links.ts (as a string, a link's text or name, a page heading or a hand-made item's label); frontend/src/app/nav.test.ts and the Playwright spec e2e/rules/roles.spec.ts check the same in the router and the browser, e2e/rules/links.spec.ts follows one of each kind of link from every screen to the page of one thing, which must show what the link names, and a backend test calls every API route as every role
- Planted violation: backend/tests/rules/planted/r_nav.py
- Why: a Rekha default

<a name="r-links"></a>
### R-LINKS: Links only through `links.ts` and typed routes; no raw paths
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_links.py
- Why: a Rekha default; a warning, never a failure

<a name="r-roles"></a>
### R-ROLES: Each role sees exactly its menus and tabs, and the server agrees
- Capability: nav-map
- Check: tools/checks/run.py nav-map: nav.ts is read as plain data and compared with the route files (lazy halves too), the roles, role_screens.json, the menu snapshots, each route's requireScreen guard and the API's auth (closed by default; only the accounts module's guards for a screen or a role narrow it), a page no menu shows names the screen it is reached from, shares a role with it and can be reached (from the shell, the public pages and the menus' screens, through the links each page's files use, or from outside with openedFrom), no link helper and no file of src/features or src/shared is left over, no route file hides the ones under it, and no screen's path or label is written outside nav.ts and links.ts (as a string, a link's text or name, a page heading or a hand-made item's label); frontend/src/app/nav.test.ts and the Playwright spec e2e/rules/roles.spec.ts check the same in the router and the browser, e2e/rules/links.spec.ts follows one of each kind of link from every screen to the page of one thing, which must show what the link names, and a backend test calls every API route as every role
- Planted violation: backend/tests/rules/planted/r_roles.py
- Why: a Rekha default

<a name="r-a11y"></a>
### R-A11Y: No serious accessibility failures
- Capability: a11y (level `aa`)
- Check: tools/checks/run.py a11y: labels, alt text, button names, keyboard reach, focus rings (classes and CSS), reduced motion and 44px targets read from the code; frontend/e2e/rules/a11y.spec.ts runs axe on every screen as each role that has it (serious and critical findings fail), and keyboard.spec.ts walks the first flow by keyboard
- Planted violation: backend/tests/rules/planted/r_a11y.py
- Why: a Rekha default

<a name="r-tokens"></a>
### R-TOKENS: Styles only from the design tokens and shared components
- Capability: design-tokens
- Check: tools/checks/run.py design-tokens: every string, class and style of the frontend's code and CSS is read, with no arbitrary Tailwind value, no style prop, no raw colour or font, and no raw button, input, select, textarea or table outside src/shared/ui
- Planted violation: backend/tests/rules/planted/r_tokens.py
- Why: a Rekha default; a warning, never a failure

<a name="r-states"></a>
### R-STATES: Every screen handles loading, empty and error
- Capability: ui-states
- Check: tools/checks/run.py ui-states: each route's imports are followed, and a screen that shows data must declare and render loading, empty and error (the shared LoadingState, EmptyState and ErrorState; a form that only sends shows none); frontend/src/app/states.test.tsx renders each screen slow, empty and failing
- Planted violation: backend/tests/rules/planted/r_states.py
- Why: a Rekha default; a warning, never a failure

<a name="r-rules"></a>
### R-RULES: Every behaviour rule in `docs/rules.md` has its table test once what it applies to is built; where something is at stake (docs/facts.md), also a test through each real way in, for the blocked case, the allowed case and the boundary
- Capability: rule-test
- Check: tools/checks/run.py rule-test: docs/rules.md is read, and each behaviour rule needs a test_<rule slug>_table in its module that pytest runs, parametrized over its cases
- Planted violation: backend/tests/rules/planted/r_rules.py
- Why: a Rekha default

<a name="r-cooldown"></a>
### R-COOLDOWN: New releases wait before install
- Capability: dep-cooldown (days `3`)
- Check: tools/checks/run.py dep-cooldown: uv's exclude-newer, pnpm's minimumReleaseAge and Renovate's minimumReleaseAge equal the repo's cooldown, nothing switches pnpm's lockfile age check off, uv.lock holds no file uploaded inside the cooldown, every per-package exemption has an exception, and so has every package locked from a git repository or a URL; pnpm's settings are all in pnpm-workspace.yaml (no include, config packages or pnpmfile); pnpm refuses a too-new pnpm-lock.yaml entry at each locked install
- Planted violation: backend/tests/rules/planted/r_cooldown.py
- Why: a Rekha default

<a name="r-lock"></a>
### R-LOCK: Installs are locked and container images pinned by digest; package build code runs only when allowed
- Capability: dep-lock (source_builds `true`)
- Check: tools/checks/run.py dep-lock: every Python project and pnpm workspace has its lockfile, not git-ignored, in step with it (`uv lock --check --offline`, `pnpm install --frozen-lockfile --lockfile-only --offline`) and hashing every file; install scripts run only for allowBuilds' packages (no include, config packages or pnpmfile sets them elsewhere), and at High uv never builds from source
- Planted violation: backend/tests/rules/planted/r_lock.py
- Why: a Rekha default

<a name="r-cve"></a>
### R-CVE: Known vulnerabilities are triaged, not ignored and not blindly bumped
- Capability: dep-audit (audit `pr`)
- Check: tools/checks/dep_audit.py (network; the workflows: every pull request, and each night where something is at stake): OSV-Scanner (pinned, sha256-checked) over uv.lock and pnpm-lock.yaml, each finding fixed or excepted, logged in .rekha/logs/audit.json, and new_packages.py refuses an added package whose first release is under 90 days old; tools/checks/run.py dep-audit (offline): every exception has a reason, the day it was written, an expiry at most 90 days later and a decision, and recorded reports are triaged
- Planted violation: backend/tests/rules/planted/r_cve.py
- Why: a Rekha default

<a name="r-sast"></a>
### R-SAST: Common AI-written flaws are caught
- Capability: sast (semgrep `false`)
- Check: tools/checks/run.py sast: ruff's security rules (S) over the backend, migrations and generated files too, `# noqa` ignored; where something is at stake, Semgrep (pinned, its own environment) with tools/checks/scanners/semgrep.yml over the backend and the frontend, `# nosemgrep` ignored
- Planted violation: backend/tests/rules/planted/r_sast.py
- Why: a Rekha default

<a name="r-pr"></a>
### R-PR: PRs have every required section filled
- Capability: pr-shape
- Check: tools/checks/pr_shape.py, in the pull request workflow: the PR's body (read from the event file, never through a shell) has each of section 08's seven headings with something written under it; a section holding only the template's placeholder (an HTML comment) or a word like N/A is empty, and only Defaulted and Picks made for you may say None. tools/checks/run.py pr-shape checks a body saved as `*.pr.md` the same way
- Planted violation: backend/tests/rules/planted/r_pr.py
- Why: a Rekha default

<a name="r-todo"></a>
### R-TODO: Every TODO has a task id or a date
- Capability: banned-api
- Check: tools/checks/run.py banned-api: ruff's banned-api rule for Python names, ESLint for the frontend, a comment scan for TODOs; an owner's never is read as what it names (a package, a function, a web address in the strings that build it, a setting, words)
- Planted violation: backend/tests/rules/planted/r_todo.py
- Why: a Rekha default; a warning, never a failure

<a name="r-map"></a>
### R-MAP: AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists.
- Capability: doc-fresh
- Check: tools/checks/run.py doc-fresh: every AGENTS.md is under 100 lines, names only paths, modules and make targets that exist, and has its CLAUDE.md; docs past their last_verified limit are reported
- Planted violation: backend/tests/rules/planted/r_map.py
- Why: a Rekha default
