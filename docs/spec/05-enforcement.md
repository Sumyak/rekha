# 05 · Enforcement

Prose advises; checks decide. Hooks, deny rules and CI are enforced. AGENTS.md and skills are only read, and sometimes not even that. So every rule ships with a check.

## When checks run (earliest wins)

| Moment | Mechanism | What it's for |
|---|---|---|
| 1. Before an edit or command | `PreToolUse` hooks and deny rules | Stop it before it happens |
| 2. After an edit | `PostToolUse` hook | Format the file |
| 3. Before the agent says "done" | `Stop` hook | Fast checks on what changed; 3 tries, then it must report the failure |
| 4. Commit | pre-commit | Format, lint, boundaries, secret scan, generated client fresh |
| 5. Push | pre-push hook running `make verify` | The fallback when CI doesn't run |
| 6. PR | CI running `make verify` + browser tests | The same command as everywhere else |
| 7. Always | Database triggers, a scoped query manager | Rules the database itself refuses to break |
| 8. Review | Review agents, the QA agent, a person | Judgment: what checks can't see |

## The one verify command

`make verify`, the same for people, agents, the pre-push hook and CI. Target: under 5 minutes.

1. Format check: ruff, Prettier.
2. Lint: ruff; ESLint with typed rules.
3. Types: pyright; `tsc --noEmit`.
4. Boundaries: import-linter; eslint-plugin-boundaries. Both are built from `architecture/layers.toml`.
5. `makemigrations --check`.
6. API client drift: regenerate it, then `git diff --exit-code frontend/src/api/gen`.
7. Unit tests, backend and frontend; rule tests; architecture tests.

`make verify-full` adds the browser tests and the slow tests, for before merging.

## The default rules and their checks

**Strictness:** L = every level · M = medium and up · H = high only. *(If …)* = only with that interview answer.

| Id | Rule | Check | Moment |
|---|---|---|---|
| R-SECRETS | Never read `.env` files or print secrets | Deny rules on `.env*`; gitleaks | 1, 4 |
| R-GIT | No force-push, no `--no-verify`, no commits to main | Hook on git commands | 1 |
| R-MERGE | *(if C2 = a person)* Agents never merge | Hook blocks `gh pr merge` | 1 |
| R-TESTS | Never skip or delete a test to get green | Hook flags new `skip` / `xfail` / `.only` and deleted test files. An edited existing test is allowed, but the PR's Tests section must say why, and the reviewer checks it | 1, 3, 8 |
| R-GEN | Never edit generated files | Hook blocks edits to `api/gen/`; drift check | 1, 6 |
| R-MIGR | Never edit a committed migration | Hook compares against `origin/main` | 1 |
| R-DONE | Never finish with failing checks | Stop hook | 3 |
| R-LAYERS (M) | Modules import only lower modules' `api.py`; features only their allowed layers | import-linter + eslint-plugin-boundaries from `layers.toml`; a test that both configs match it | 4, 6 |
| R-CLOCK (M) | Read time only through `core` (backend) or a passed-in argument (`logic.ts`) | ruff banned-api on `datetime.now`, `date.today`, `timezone.now` outside `core`; ESLint ban on `Date.now` / `new Date()` in `logic.ts` | 4, 6 |
| R-ENV (M) | Read environment variables only in `config/env.py` and `lib/config.ts` | ruff banned-api on `os.environ`; ESLint ban on `import.meta.env` elsewhere | 4, 6 |
| R-LOGS (M) | Logged errors carry the traceback | A test scans every logger call inside `except` | 6 |
| R-PII *(if B2 ≠ none)* | No personal data in logs, fixtures or prompts | A redacting log filter, with a test; a fixture scan for phone, email and ID patterns | 6 |
| R-AI *(if B4)* | Only `modules/ai` calls AI providers; a prompt goes live only with a recorded passing eval | import-linter forbids provider packages elsewhere; the go-live command refuses without an eval | 4, 6 |
| R-TENANT *(if E3)* | Every query is scoped to one organisation | The default model manager raises on unscoped queries; a cross-organisation leak test | 6, 7 |
| R-APPEND *(if B5)* | Named records are never changed or deleted | Postgres triggers, with tests that try to break them | 7 |
| R-ASK (H) | Ask-first items (C3) wait for the owner | Hooks set to "ask" where mechanical (a new migration file, dependency files, production settings) | 1 |
| R-NEVER-n | Each "never" from the interview (B3) | The strongest check that fits: hook, lint, test or trigger | per rule |

## Every check must prove itself

1. **A planted violation:** each rule has a test in `tests/rules/` that writes a breaking example to a temporary file, runs the check, and expects it to fail with that rule's message.
2. **No empty rules:** a rule whose file pattern matches nothing fails. Otherwise a renamed folder would switch the rule off without anyone noticing.
3. **The error message says the fix:**
   ```
   R-CLOCK broken in backend/modules/visits/services.py:42: datetime.now() used.
   Fix: use core.api.now(). Why: docs/rules.md#r-clock
   ```

## The ratchet: old violations only shrink

- **Where:** `architecture/debt.toml` holds a rule id, a file and a count. It's empty in a new repo; it matters for `adopt` later.
- **New code** can't add a violation.
- **Fixing one** fails the check until its line is deleted, and the error prints the exact line to delete.
- **No regenerate tool, on purpose:** silencing a rule always costs a visible line in the diff.

## Retries and hand-off

- **The Stop hook:** 3 tries. Then the agent must say exactly what's failing and must not claim it's done.
- **CI fix rounds:** at most 2. Then a person takes over.

## What a check can't do, and who covers it

- **Is the behaviour right for the product?** The spec reviewer checks it against `docs/spec`, and the owner.
- **Does it actually work for a user?** The QA agent drives the app from the acceptance criteria alone (medium and up).
- **Is a test change honest?** The reviewer reads the PR's Tests section.
