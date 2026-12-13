# 05 · Enforcement

Prose advises; checks decide. But even checks differ in strength:

- **Hooks and permission rules** are fast feedback inside the agent session. They catch honest mistakes early, but they aren't a security boundary: the docs call permission rules "not a security boundary" and hook filters "best-effort".
- **Server-side checks** are the real boundary: branch protection, required CI, and code owners on the guard files. A person or an agent can't get around them from a laptop.
- **The database** refuses some things itself: triggers, and a scoped query manager.

## When checks run (earliest wins), with time budgets

| Moment | Mechanism | Budget | What it's for |
|---|---|---|---|
| 1. Before an edit or command | `PreToolUse` hooks with `onFailure: "block"` (a missing script fails closed), and deny rules | < 1 s | Stop it before it happens |
| 2. After an edit | `PostToolUse` hook | < 2 s | Format the file |
| 3. Before the agent says "done" | `Stop` hook | ~10 s target, 60 s cap | Format, lint, types and boundaries on changed files, plus tests of changed modules if they fit. On timeout it tells the agent to run `make verify-fast`, instead of blocking forever. |
| 4. Commit | pre-commit | seconds | Format, lint, boundaries, secret scan, generated client fresh |
| 5. Push | pre-push running `make verify-fast` | < 1 min | Changed areas only; people won't wait 5 minutes (Stripe keeps pre-push under a second) |
| 6. PR | CI running `make verify` + browser tests; required by branch protection | < 10 min | The same command as everywhere else |
| 7. Nightly | Scheduled full run (`make verify-full`) | — | The fallback when CI can't run, e.g. the pilot's billing block; files an issue on failure |
| 8. Always | Database triggers, the scoped query manager | — | Rules the database itself refuses to break |
| 9. Review | Review agents, the QA agent, a person | — | Judgment: what checks can't see |

**The Stop hook counts its own tries.** It uses `stop_hook_active` and a counter, and blocks at most 3 times; then the agent must report the failure. Claude Code overrides any Stop hook after 8 blocks in a row anyway.

## The verify ladder

The pilot's lesson: one full suite every time grew to 20–40 minutes. So there are three levels, all `make` targets, the same for people, agents, hooks and CI.

| Command | Runs | Used by |
|---|---|---|
| `make verify-fast` | Changed files: format, lint, types, boundaries; tests of changed modules | Stop hook, pre-push, urgent fixes (and the report says so) |
| `make verify` | Everything fast: format, lint (typed), types, boundaries, `makemigrations --check`, API client drift, all unit, rule and architecture tests | CI on every PR |
| `make verify-full` | `verify` + browser tests + slow tests, in parallel shards with separate databases | Before merge on big changes; nightly |

`health` tracks each level's time and flags growth.

## The default rules and their checks

**Strictness:** L = every level · M = medium and up · H = high only. *(If …)* = only with that interview answer. **Capability** = the stack-neutral id each pack must implement (section 06).

| Id | Rule | Capability | Check (Django + React pack) | Moment |
|---|---|---|---|---|
| R-SECRETS (L) | Never read `.env` files or print secrets | `deny-read`, `secret-scan` | Deny rules on `.env*`; gitleaks | 1, 4, 6 |
| R-GIT (L) | No force-push, no `--no-verify`, no commits to main | `git-guard` | Hook (parses only the git command's own arguments; works in worktrees and with `git -C`); branch protection | 1, 6 |
| R-MERGE *(if C2 = a person)* | Agents never merge | `merge-guard` | Branch protection requiring a review; hook on `gh pr merge` as early feedback | 1, 6 |
| R-TESTS (L) | Never skip or delete a test to get green | `test-integrity` | Hook and CI flag new skip/xfail/only and deleted test files; an edited test is allowed if the PR's Tests section says why | 1, 3, 6, 9 |
| R-GEN (L) | Never edit generated files | `generated-path` | Hook blocks edits; CI drift check | 1, 6 |
| R-MIGR (L, if DB) | Never edit a committed migration | `immutable-path` | Hook compares against `origin/main`; CI check | 1, 6 |
| R-DONE (L) | Never finish with failing checks | `stop-check` | Stop hook | 3 |
| R-GUARDS (M) | Guard files change only with a decision | `guard-owners` | CODEOWNERS on `.claude/**`, `.rekha/**`, `tools/guard/**`, `.github/**`, `Makefile`, `.pre-commit-config.yaml`; CI fails if an owned file's hash changed with no decision id in the PR | 6 |
| R-LAYERS (M) | Modules import only lower modules' public API | `boundary` | import-linter + eslint-plugin-boundaries, both built from `architecture/layers.toml`; a test that both match it | 4, 6 |
| R-CLOCK (M) | Read time only through `core`, or as a passed-in argument in pure logic | `banned-api` | ruff banned-api; ESLint restricted syntax in `logic.ts` | 4, 6 |
| R-ENV (M) | Read environment variables only in the config file | `banned-api` | ruff banned-api on `os.environ`; ESLint ban on `import.meta.env` elsewhere | 4, 6 |
| R-LOGS (M) | Logged errors carry the traceback | `log-shape` | A test scans logger calls inside `except` | 6 |
| R-PII *(if B2 ≠ none)* | No personal data in logs, fixtures or prompts | `pii-guard` | A redacting log filter with a test; a fixture scan for phone, email and ID patterns | 6 |
| R-AI *(if B4)* | Only the AI module calls providers; a prompt goes live only after a passing eval run **at live settings** (model, temperature, tools), several runs per case; failing safety cases block; image and audio jobs need a recorded manual eval with an evidence folder | `boundary`, `ai-gate` | import-linter forbids provider packages elsewhere; the go-live command refuses without an eval record | 4, 6 |
| R-TENANT *(if E3)* | Every query is scoped to one organisation | `scoped-data` | The default manager raises on unscoped queries; a cross-organisation leak test | 6, 8 |
| R-APPEND *(if B5)* | Named records are never changed or deleted | `immutable-record` | Postgres triggers, with tests that try to break them | 8 |
| R-STAGE *(if S1 = pilot)* | No new feature switches or "off by default" without the owner | `banned-api` / review | A check for new flag definitions; the reviewer asks | 6, 9 |
| R-ASK (H) | Ask-first items wait for the owner | `ask-gate` | Hooks set to "ask" where mechanical (new migration files, dependency files, settings); for unattended agents, an async route instead (section 07) | 1 |
| R-NAV *(if UI)* | Every screen is in the screen map, and the reverse; one canonical page per entity; every role has a home screen | `nav-map` | Manifest tests on `nav.ts`; a dead-code check (knip) for duplicate screens | 6 |
| R-LINKS *(if UI)* | Links only through `links.ts` and typed routes; no raw paths | `banned-api` | TanStack Router's typed links (compile error); ESLint bans raw path strings and `href="/..."` | 4, 6 |
| R-ROLES *(if UI)* | Each role sees exactly its menus and tabs, and the server agrees | `nav-map` | A committed menu snapshot per role (Playwright aria snapshot); Playwright clicks every menu item as each role (no 404, no error screen); each API tested as each role | 6 |
| R-PURE (M, critical modules) | Critical rules live only in `logic.py`, which is pure | `banned-api` | Import bans in `logic.py` (ORM, network, clock, env); a test that every rule in `docs/rules.md` for the module has a table test | 4, 6 |
| R-NEVER-n | Each "never" from the interview | per rule | The strongest check that fits: hook, lint, test or trigger | per rule |

## Every check must prove itself

1. **A planted violation:** each rule has a test that writes a breaking example to a temporary file, runs the check, and expects it to fail with that rule's message. Hook rules get planted cases too (`git -C`, worktrees, piped commands).
2. **No empty rules:** a rule whose file pattern matches nothing fails, so a renamed folder can't silently switch it off.
3. **The error message says the fix:**
   ```
   R-CLOCK broken in backend/modules/visits/services.py:42: datetime.now() used.
   Fix: use core.api.now(). Why: docs/rules.md#r-clock
   ```

## Hooks are code too: keeping them safe

Hooks run "outside the sandbox, with the same access you have", and a malicious PR can change `.claude/settings.json` (Check Point, CVE-2025-59536). So:

- **Small hook scripts:** no network, no `eval` of tool input, input read as data only.
- **Guard logic lives in `tools/guard/`** (agent-neutral). `.claude/hooks/` holds thin shims that call it, so other agents' hook files can call the same code (section 06).
- **CODEOWNERS and the hash check** on every guard file (R-GUARDS).
- **Unattended agents only in a container or VM.** The Bash sandbox "isn't a security boundary" either (section 07).

## Hooks must not annoy

- **Every hook logs its duration and whether it blocked,** to a local log. `health` flags slow or frequently blocking hooks.
- **Overrides are done by a person, never an agent,** and recorded as a decision. There's no silent switch-off.

## The ratchet (deferred to `adopt`)

A new repo has nothing to pin. When `adopt` is built, it follows Notion's later design:

- **One line per file and rule** with a count, so parallel worktrees don't conflict.
- **Counts go down automatically** when violations are fixed; only increases are blocked.
- This replaces "fixing fails until you delete the line", which punishes the fix.

## What a check can't do, and who covers it

- **Is the behaviour right for the product?** The spec reviewer checks it against `docs/spec`, and the owner.
- **Does it actually work for a user?** The QA agent drives the app from the acceptance criteria alone. It's calibrated and cost-capped; see the open question on R012.
- **Is a test change honest?** The reviewer reads the PR's Tests section.
