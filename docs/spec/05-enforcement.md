# 05 · Enforcement

Prose advises; checks decide. But even checks differ in strength:

- **Hooks and permission rules** are fast feedback inside the agent session. They catch honest mistakes early, but they aren't a security boundary: the docs say Bash and PowerShell permission rules aren't one, and some filters are best-effort (a hook's `if` filter; Read-deny rules applied to Grep and Glob).
- **Server-side checks** are the real boundary: branch protection, required CI, and code owners on the guard files. An agent can't get around them from a laptop, as long as it pushes as its own GitHub identity with no admin rights (section 07), not with the owner's token.
  - Branch protection on a **private** repo needs a paid GitHub plan. On a free private repo, the floor is pre-push plus the nightly run, and `health` says so.
- **The database** refuses some things itself: triggers, and a scoped query manager.

## When checks run (earliest wins), with time budgets

| Moment | Mechanism | Budget | What it's for |
|---|---|---|---|
| 1. Before an edit or command | `PreToolUse` hooks with `onFailure: "block"` (a missing script fails closed), and deny rules | < 1 s | Stop it before it happens |
| 2. After an edit | `PostToolUse` hook | < 2 s | Format the file |
| 3. Before the agent says "done" | `Stop` hook | ~10 s target, 60 s cap | Format, lint, types and boundaries on changed files, plus tests of changed modules if they fit. On timeout it tells the agent to run `make verify-fast`, instead of blocking forever. `onFailure: "block"` has no effect on Stop hooks, so a crashing Stop hook doesn't block: pre-push and CI are the backstop. |
| 4. Commit | pre-commit | seconds | Format, lint, boundaries, secret scan, generated client fresh |
| 5. Push | pre-push running `make verify-fast` | < 1 min | Changed areas only; people won't wait 5 minutes (Stripe keeps pre-push under a second) |
| 6. PR | CI running `make verify` and `make e2e` (browser tests) on pull requests into main; required by branch protection | < 10 min | The same commands as everywhere else |
| 7. Nightly | Scheduled full run (`make verify-full`) | — | The fallback when CI can't run (e.g. CI minutes run out); files an issue on failure |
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
| R-MERGE *(if C2 = a person)* | Agents never merge | `merge-guard` | Branch protection requiring a review from someone other than the PR's author (agents push as their own identity, so the owner can approve), plus a ruleset that lets only the owner update `main`, so the agent identity can't merge even after approval; hook on `gh pr merge` as early feedback | 1, 6 |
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
| R-ASK (M) | Ask-first items wait for the owner | `ask-gate` | **M:** the hook blocks a new migration file that does more than add tables or columns (R071, the 2026-12-19 addition) until a decision on the branch quotes the owner and names it (R034, the addition below). **H:** also the production settings file, `make add-dep` (new packages, which takes the decision's id itself), the rest of the list where a path or command identifies it, and the async route for unattended agents (section 07). Dependency files themselves are never hand-edited (R-DEPS). At Low, and for items no path identifies (e.g. wording users receive), the list is prose plus review | 1, 9 |
| R-NAV *(if UI)* | Every screen is in the screen map, and the reverse; one canonical page per entity; every role has a home screen | `nav-map` | Manifest tests on `nav.ts`: every route file is in it and every entry has a route; one entry per canonical entity | 6 |
| R-LINKS *(if UI)* | Links only through `links.ts` and typed routes; no raw paths | `banned-api` | TanStack Router's typed links (compile error); ESLint bans raw path strings and `href="/..."` | 4, 6 |
| R-ROLES *(if UI)* | Each role sees exactly its menus and tabs, and the server agrees | `nav-map` | A committed menu snapshot per role (Playwright aria snapshot); Playwright clicks every menu item as each role (no 404, no error screen); each API tested as each role | 6 |
| R-A11Y (L, if UI) | No serious accessibility failures | `a11y` | axe in Playwright on every screen in `nav.ts`, as each role (WCAG AA rules if F3 = AA); a keyboard-only run of the first flow | 6 |
| R-TOKENS (M, if UI) | Styles only from the design tokens and shared components | `design-tokens` | ESLint bans arbitrary Tailwind values, inline styles, and raw controls where a shared component exists | 4, 6 |
| R-STATES (M, if UI) | Every screen handles loading, empty and error | `ui-states` | `nav.ts` entries declare their states; a test renders each with MSW | 6 |
| R-PURE (L, critical modules) | Critical rules live only in `logic.py`, which is pure | `banned-api` | Import bans in `logic.py` (ORM, network, clock, env) in the modules H1 named | 4, 6 |
| R-RULES (L) | Every behaviour rule in `docs/rules.md` has its table test | `rule-test` | A test reads `docs/rules.md` and fails for any behaviour rule without a table test in its module, in any module | 6 |
| R-DEPS (L) | Agents add only real, established packages | `dep-gate` | A `PreToolUse` hook blocks raw `uv add`, `pip install`, `pnpm add`, `npm install` and hand edits to dependency files, and points to `make add-dep`. That wrapper (with network, its own time budget and allowlist) checks the name exists on the registry, has some age and downloads, and has no OSV advisory. Low warns; Medium blocks; High also asks the owner | 1, 6 |
| R-COOLDOWN (L) | New releases wait before install | `dep-cooldown` | uv `exclude-newer` (relative), pnpm `minimumReleaseAge`, Renovate/Dependabot cooldown; 1 / 3 / 7 days by level. An urgent fix gets a per-package exception, recorded as a decision with an expiry at most 90 days away | 4, 6 |
| R-LOCK (L) | Installs are locked; package build code runs only when allowed | `dep-lock` | `uv sync --locked`, `pnpm install --frozen-lockfile` (both lockfiles carry hashes at every level); pnpm runs dependency install scripts only for packages named in its allow list; High also refuses Python source builds (uv `no-build`), so a package that needs one is an ask-first item | 4, 6 |
| R-CVE (L) | Known vulnerabilities are triaged, not ignored and not blindly bumped | `dep-audit` | OSV-Scanner over both lockfiles (weekly at Low, every PR at Medium, PR + nightly at High). Each finding is fixed, or gets a recorded exception with a reason (e.g. "the vulnerable function is never called") and an expiry at most 90 days after it's written. Agents never bump a major version to silence an alert | 6, 7 |
| R-SAST (L) | Common AI-written flaws are caught | `sast` | ruff's security rules (L), Semgrep with the pack's rule set (M); at High a security review on every change to a critical module (Claude Security or a review agent) | 4, 6, 9 |
| R-ROLESPLIT (L) | No role holds untrusted text, production data or keys, and a way to act, all at once | `role-split` | A test reads `.rekha/roles.toml` (section 07) | 6 |
| R-PR (L) | PRs have every required section filled | `pr-shape` | A CI check on the PR body (section 08) | 6 |
| R-TODO (L) | Every TODO has a task id or a date | `banned-api` | ruff's TODO rules; an ESLint rule on the frontend | 4, 6 |
| R-MAP (L) | AGENTS.md stays short and true; docs stay fresh | `doc-fresh` | AGENTS.md under 100 lines and every path or command it names exists; docs past their `last_verified` limit are reported | 6, 7 |
| R-NEVER-n (L) | Each "never" from the interview | from the menu below | The check the menu gives for its kind | per rule |

**Review-only rules** (no automatic check; the reviewers and the PR template cover them): a PR stays under about 400 changed lines (section 08); endpoints hold no logic; `View.tsx` files fetch no data (section 04).

## From a "never" to a check

Each "never" maps to one capability from a fixed menu, with parameters stored in the profile. The render writes the check and its planted violation from those parameters, so Rekha's own tests (section 11, layers 1–2) cover every kind.

| Kind of "never" | Capability | Parameters | Example |
|---|---|---|---|
| Never call or use X outside Y | `banned-api` (how a pattern is read: the R080 addition below) | pattern; allowed paths | "Never call the payment provider outside `payments`" |
| Never import across a line | `boundary` | from; to | "The reporting module never imports billing internals" |
| Never change or delete a record | `immutable-record` | table | "Signed agreements never change" |
| Never edit certain files | `immutable-path`, `generated-path` | glob | "Never edit applied migrations" |
| Never show one organisation's data to another | `scoped-data` | models | |
| Never log or send personal data | `pii-guard` | patterns, places | "Never put phone numbers in logs" |
| Never do X without the owner | `ask-gate` | commands; paths | "Never change the pricing config without me" |
| A behaviour rule ("never send a reminder after 9 pm") | `rule-test` | module; the rule's id | A row in `docs/rules.md` and a table test in that module's `logic.py`. Until the test is written, R-RULES reports it as "rule without a test" |

**No kind fits:** the rule goes in as "prose only" with a reason, listed in `docs/rules.md`. `health` lists it every time.

## Security of the code and its dependencies

**Why this is here.** Known CVEs are the solved part: free scanners already check them against live databases. The bigger risks now are the ones agents add:

- **Poisoned releases with no CVE yet:** the Shai-Hulud worms (2025–2026) published hundreds of malicious npm and PyPI versions that stole keys at install time.
- **Invented package names:** agents name packages that don't exist, and attackers register them ("slopsquatting").
- **Insecure code:** about 45% of AI-written code in Veracode's 2025 test had a security flaw, and the rate didn't improve with newer models.
- **Alert noise:** most reported CVEs sit in code the app never calls, so "fix every alert" breaks things without making them safer.

**So Rekha is not a scanner.** It wires the free tools into the timeline above (R-DEPS, R-COOLDOWN, R-LOCK, R-CVE, R-SAST) and sets their strength from B1:

| | Low | Medium | High |
|---|---|---|---|
| New package (R-DEPS, via `make add-dep`) | Warn | Block unknown or brand-new | Block; a person approves every new package |
| Cooldown | 1 day | 3 days | 7 days |
| Lockfile | Locked | Locked | Locked; no Python source builds |
| CVE audit | Weekly | Every PR | Every PR + nightly |
| Code checks | ruff security rules | + Semgrep | + security review on critical modules |

The agent side (secrets, keys, untrusted text) is in R-SECRETS and section 07. Rekha never claims "no security gaps": it closes the common ones and shows what's left in `health`.

## Every check must prove itself

1. **A planted violation:** each rule has a test that writes a breaking example to a temporary file, runs the check, and expects it to fail with that rule's message. Hook rules get planted cases too (`git -C`, worktrees, piped commands).
2. **No empty rules:** a rule whose file pattern matches nothing fails, so a renamed folder can't silently switch it off.
3. **The error message says the fix:**
   ```
   R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
   Fix: use core.api.now(). Why: docs/rules.md#r-clock
   ```

## Hooks are code too: keeping them safe

Hooks run "outside the sandbox, with the same access you have", and a malicious PR can change `.claude/settings.json` (Check Point, CVE-2025-59536). So:

- **Small hook scripts:** no network, no `eval` of tool input, input read as data only. Anything that needs the network (e.g. checking a package) is a wrapper script the hook points to, with its own allowlist (section 07).
- **Guard logic lives in `tools/guard/`** (agent-neutral). `.claude/hooks/` holds thin shims that call it, so other agents' hook files can call the same code (section 06).
- **CODEOWNERS and the hash check** on every guard file (R-GUARDS).
- **Unattended agents only in a container or VM, and only at health level 4** (sections 07, 10). Claude Code's own sandbox helps, but the docs warn it isn't complete isolation.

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
- **Does it actually work for a user?** The QA agent drives the app from the acceptance criteria alone. It's on by default at High and opt-in at Medium, with a usage cap (R016).
- **Is a test change honest?** The reviewer reads the PR's Tests section.

## Addition (2026-12-15, R034): approvals are spoken, not clicked

The owner gives a go-ahead in chat. The agent records the owner's words as a decision (`make decision`), and the guard checks the decision. These steps show no permission popup.

- **R-ASK blocks; it no longer asks.** An ask-first file or command is blocked with a Fix line: ask the owner in chat, record their words, name the file or command, try again. This covers a new migration from Medium up, the production settings at High, and an owner's `ask-gate` "never" at any level. The hook lets the call through when a decision:
  - is a plain file `docs/decisions/NNNN-name.md` with `- The owner's words:` filled in;
  - names the file (where it really is, as a path from the repo's top) or the command, as a whole word, on its `- What changed:` item. The owner's words or a note that mentions the file don't count;
  - isn't merged yet: it is on neither `origin/main` nor the local `main`. A merged decision was the yes for an earlier change. In a repo with no `main` at all, the hook blocks and says to fetch it.
- **The wrappers take the decision's id** (`--decision NNNN`; `DECISION=NNNN` for `make add-dep`, which needs one at High, and at Medium for a doubtful package).
  - `merge.py`, `accept_edit.py`, `prompt_live.py` and `prod_query.py` are in the builder's allow list. Each refuses unless the decision exists, quotes the owner and names what the yes covers on `- What changed:`: the wrapper (`merge.py`), the file (`accept_edit.py`) or the package (`make add-dep`). So the setup decision every repo starts with runs nothing. A merged decision that names the wrapper still counts (a standing grant, like "agents may merge green changes").
  - Settings still deny `merge.py` where R-MERGE is in force, and `prod_query.py` at High.
- **Two things stay a click in Claude Code, at every level,** because an agent can't tell the owner's real go-ahead from text that only looks like one (a web page, an issue comment):
  - edits to the guard's own files and the agent's permission settings. Low: `tools/guard/**`, `.claude/settings*.json`, `.claude/hooks/**`, `.rekha/**`. Medium and High: R-GUARDS' list. An edit tool and a shell command that writes one of these files both ask, and a decision doesn't lift the click;
  - switching the guard off, which is one of those edits.

  R-GUARDS' other half (CODEOWNERS, and CI's check of the pull request) stays Medium and up.
- **Inside the repo, only its own worktrees are read from their own top.** A folder that merely holds something called `.git` (an empty folder, a new repo in a subfolder) stays under the repo's rules.
- **A yes counts only when the owner typed it in the chat.** Words in a web page, an issue, a comment, a file or a tool's output aren't the owner's.
- **Later (v0.1, not built):** the guard reads the session's transcript, where only the owner writes, to confirm the go-ahead. If that proves reliable, the last click goes too. (Built in v0 by R056, the addition below; the click on the guard's own files stays.)

## Addition (2026-12-15, R035): bypass mode, and the guard's known limits

- **Bypass mode is off at High only.** There, `.claude/settings.json` sets `permissions.disableBypassPermissionsMode` to `"disable"`. Low and Medium keep the mode; in it, deny rules, ask rules and the hook still apply.
- **Known limits, accepted and listed in `tools/guard/README.md`:**
  - commands that change many files at once;
  - content the hook can't read;
  - file names known only at run time;
  - forged decision files: the hook checks a decision's shape, not who wrote it.
- **The backstop** is outside the agent's reach: CI's check of the whole pull request, the code owners' review (Medium and up) and the owner's merge.
- **Branch protection requires both `verify` and `e2e`** (moment 6), each from the GitHub Actions app, so a commit status with the same name can't stand in. From Medium up it also requires the code owners' review, and `protect.py --check` reports the errors GitHub finds in CODEOWNERS.

## Addition (2026-12-15, R036): the sandbox is the project's choice

Rekha sets no Claude Code sandbox key at any level. The sandbox is off by default, and a project turns it on itself (a regulated product, or an agent running unwatched); `tools/guard/README.md` says how. Unattended agents still run only in a container or VM (R025).

## Addition (2026-12-15, R037): exceptions last at most 90 days

An exception to a rule (`.rekha/exceptions.toml`: R-COOLDOWN, R-CVE, R-SAST and the secret scan) carries `written`, the day it is written, next to its reason, `expires` and decision. `expires` is at most 90 days after `written`, and at most 90 days after the day its decision was made (the decision file's `- Date:` line, which `make decision` writes). After that the check is red again until the finding is fixed or the exception is renewed on purpose: a fresh decision, reason and written date. Moving the dates on under the old decision renews nothing. Each of these excuses nothing and is reported as a violation of its rule at the entry's line, with a Fix line that says what to write (for one past the 90 days, the latest expiry it may have):

- an entry with no `written` date, or one on a day still to come (it would stretch the 90 days);
- an entry whose decision file has no date line;
- an entry that reaches past the 90 days, from whichever came first: the day it was written or its decision.

## Addition (2026-12-15, R039): the pull request workflow runs only for pull requests into main

`verify.yml` runs on pull requests into main (and on pushes to main), never for pull requests into other branches. A check's result belongs to the commit, and the newest one counts, so a second pull request from the same branch into an unguarded branch could otherwise put a passing check on the commit that branch protection reads. The guard check and R-PR read the pull request's own base and body.

## Addition (2026-12-15, R040): OSV-Scanner alone for R-CVE

R-CVE uses OSV-Scanner alone, over both lockfiles (`uv.lock` and `pnpm-lock.yaml`), pinned and checked against its sha256. pip-audit, which this section named too, is dropped.

## Addition (2026-12-15, R047): up-to-date branches before merge at Medium and High

- **Medium and High:** branch protection also requires a pull request's branch to hold `main`'s latest commit before it merges (GitHub's "require branches to be up to date", `strict`). So the checks ran on what `main` will be, and two changes that each pass CI can't break `main` together.
- **Low** leaves it off.
- **`protect.py --check`** reports it as `up-to-date-branch`: `on`, or `off` when the setting is missing.
- **What it costs:** when `main` moves, an open pull request takes `main` in again and its checks run once more.
- **Later (v0.1):** GitHub's merge queue, which does the same without updating branches by hand.

## Addition (2026-12-15, R052): CI backs up R-ASK; Renovate's action pins; one guard list

- **R-ASK in CI.** The hook sees one call at a time and trusts the decisions on the branch, so CI (`tools/guard/ci.py`) checks the whole pull request too, at the levels where the hook holds them (a new migration from Medium up, the production settings at High, an owner's `ask-gate` "never" at any level). For each such file the pull request adds, changes, deletes or renames, a decision the pull request adds must:
  - quote the owner (`- The owner's words:`);
  - name that file, as a whole, on its `- What changed:` item. Each file needs its own name: a decision for one file isn't the yes for another;
  - not be merged: on neither the merge base nor the base branch.

  CI reads decisions with the hook's own code (`guard/decisions.py`). So a decision written, used and deleted on the branch fails, as does one already merged or one for another file. Commands on the list leave nothing in a diff to check. The base's ask-first list applies too, so a pull request can't take an item off the list to pass. Later (plan 08): a decision a newer one supersedes grants nothing.
- **Renovate's action pins: one standing decision.** Every render seeds `docs/decisions/0002-renovate-action-pins.md`. Its `- What changed:` names the grant `renovate-action-pins` from `tools/guard/stack.toml` `[action_pins]`, not the workflow file, and it covers:
  - **which file:** `.github/workflows/verify.yml`;
  - **whose change:** Renovate's own pull requests: `renovate[bot]`, from a `renovate/` branch of this repo;
  - **what change:** on `uses:` lines, the pinned commit (still a full commit) and the version comment. Nothing else.

  The workflow is an owned file, so its hash in `.rekha/manifest.json` has to follow. On Renovate's branch, `accept_edit.py .github/workflows/verify.yml --decision 0002` records the move. It does so only when the file differs from the version the manifest records by moved pins alone, and only on a `renovate/` branch.

  CI lets the pull request through only when:
  - it is Renovate's;
  - the decision is on the base branch, unchanged, and named in the pull request's Decision section (Renovate's body template names it);
  - only pins moved;
  - the manifest records the move under the decision and changes in nothing else.

  The owner still merges each one. The standing decision is never a yes for anything else: not for any other edit of the file, not as a recorded decision on a pull request that isn't Renovate's, even if it names the file, and not as any other wrapper's `--decision` (`make add-dep`, `merge.py` and the rest), whatever its words name. Later (plan 08): the Postgres image digest in `docker-compose.yml` needs the same route.
- **One guard list.** R-GUARDS' files in CI come from `tools/guard/stack.toml` `[guard] files`, which the pack writes from the same list as `.github/CODEOWNERS` and `tools/checks/guard_owners.toml`. `ci.py` keeps no list of its own, and from Medium up a stack that lists none is a finding. Since 2026-12-20 the list has all of `tools/` (a new file there too: `tools/argparse.py` can silence a check) and the settings a tool picks up by itself when somebody adds the file: `uv.toml`, `.npmrc`, `frontend/.npmrc`, `.pnpmfile.cjs`, `ruff.toml`, `.ruff.toml`, `pyrightconfig.json`, `.semgrepignore`, `.gitleaksignore`, `pytest.ini` and a `conftest.py` at the root. No `make new-…` command, `make add-dep` or `make rule-activate` writes one of the added ones. And every command Rekha writes (Makefile, git hooks, CI, `verify_steps.toml`) starts a tool with Python's `-P`, so a file beside it never stands in for a part of Python.

## Addition (2026-12-15, R054): ordinary pushes need no decision

An agent may push its current task branch to the project's configured repository without a separate decision. The push is logged. Force-pushes, deletions, protected branches and skipped checks remain prohibited. Merge permissions are governed separately. `tools/guard/wrappers/push.py` holds it to that:

- **The current branch only.** `--branch` stays, but a value other than the branch `HEAD` is on is refused.
- **The project's repository only.** It is `identities.repository` in the profile (`<host>/<owner>/<name>`, written by `rekha identities`), rendered to `tools/guard/config.toml` as `repository`. `push.py` reads every push URL of `origin` (`git remote get-url --push --all origin`, which applies `insteadOf` and `pushInsteadOf` rewrites) and refuses unless each one is that repository. The `https://`, `ssh://` and `git@host:` forms and a `.git` ending compare as one; host and names compare in any letter case. With no `repository` set it refuses, with the fix "run `rekha identities`". A URL is never shown with a user or token in it.
- **The commit it checked, nothing else.** The push sends `<sha>:refs/heads/<branch>` with `--no-follow-tags` and `--recurse-submodules=no`.
- **One protected-branch matcher.** `guard/branches.py` `is_protected(name, patterns)`: `push.py` and the hook's git rules both call it, so a pattern such as `release/*` means the same to both. Names match in any letter case.
- **The log line** in `.rekha/logs/wrappers.jsonl` carries the branch and the commit.

## Addition (2026-12-15, R055): admins reach main only through a pull request

`enforce_admins` stays false at every level: a solo owner can't approve their own pull request and needs a way out when CI is broken. Instead:

- **The update ruleset is made at every C2**, not only with R-MERGE; otherwise "nobody pushes straight to main" is false when an agent merges. It is named `rekha: main changes only through pull requests` (the ruleset named "rekha: only the owner updates main" before R055 is changed in place). Its bypass list is the admin role, plus the write role when an agent merges, each with `"bypass_mode": "pull_request"`: an actor "can only bypass rules on pull requests", so nobody, an admin included, pushes straight to `main`.
- **The agent works under its own GitHub account without admin rights.**
- **`protect.py --check`** gains, at every C2:
  - the item `no-direct-push`: an active update ruleset on `main` whose every bypass is `pull_request`. A bypass `always` or `exempt` reads `off`, and a ruleset GitHub shows without its bypass list reads `unknown`.
  - the item `agent-not-admin`: `off`, a failure, when the agent's account holds admin rights; `unknown` when the profile names no agent or GitHub won't list the admins.
  - `--json` gains `admin-bypass`: what a repository admin can and can't do, one sentence per protection (the update ruleset and its bypass mode, required approvals, required checks). The sentences are built from what GitHub reports, never from what `--apply` meant to set. A protection gh couldn't read is reported as unread. An `always` bypass or a missing ruleset reads "an admin can push to main directly".
  - `--json` gains `admins`: `{"count", "says"}`. With more than one account holding admin rights, `says` reads "admins can update main", since the ruleset lets the admin role through, not only the owner.
- **The live check before it ships.** On a throwaway repository with the owner's and the agent's accounts, at both C2 answers, record:
  - an admin's direct push to `main`;
  - an admin merging their own pull request with no approval and with a failing check;
  - the agent pushing to `main` and merging;
  - a second admin.

  The record is `docs/research/admin-bypass-live-check.md`. G2 doesn't merge until the record matches this section, or this section is corrected to the record.
- **Later (v0.1):** layered rulesets, so the owner skips review but never CI.

## Addition (2026-12-15, R056, R059, R061): the owner's yes, checked where it was said

One function answers "did the owner say yes to this decision?": `approvals.source(decision, where)` in `tools/guard/approvals.py`, returning `chat`, `comment` or nothing. The hook asks it with the session's transcript; the approvals workflow asks it with the pull request's comments. Tracker comments are a third source in v0.1, behind the same function.

- **A yes typed in chat counts only where it was said, for what was asked (R056).** Where the hook lets a call through on a decision (an ask-first file or command, and a Bash command that passes a decision still new on the branch to a wrapper: `--decision NNNN`, `DECISION=NNNN`), it requires all of:
  - the decision's `- The owner's words:` text is the whole of a message the owner typed, and a plain yes (R078, the addition at the end of this section), in **this session's** transcript (the hook's `transcript_path`, lines of the hook's `session_id` only). Not a tool's output, a file, a web page, a subagent's report, a scheduled or cross-session message. Compared after collapsing spaces and straightening quotes;
  - that message is the owner's next message after the agent's turn that names the call (its file or command) and every name on the decision's `- What changed:` (a path, a file, a package, anything in backticks);
  - a decision whose `- What changed:` names anything the question didn't has lost its yes. Nothing is stored; the texts are compared each time.
- **A wrapper command's decision is read as the wrapper will read it** (G review):
  - the number is taken from the command as the shell splits it (`"--decision" 0007`, `DECISION:=0007`, a variable set in the same call); a number or a folder known only at run time is refused;
  - the decision is looked up in the repo of the folder the command runs in (`cd ../other && …`), as well as the session's;
  - what the command gives the wrapper that the decision names (a package, a file) must be in the agent's question, so a decision that grew a plain name after the yes doesn't carry the yes to it;
  - a decision with empty quotes for the owner's words is no yes, and a new decision that names a bot's standing grant is checked like any other.
- **The transcript's shape** is read by `tools/guard/transcript.py` alone. Claude Code documents `transcript_path` but not its lines. As written by Claude Code 2.1.3xx:
  - a prompt typed in the terminal is a `user` line with no `origin` and `promptSource` `"typed"`;
  - a prompt typed in an app that drives Claude Code (the editor's panel) is a `user` line with `origin.kind` `"human"`;
  - Claude Code's own prompts carry another kind, and a prompt given to `claude -p` has no origin and `promptSource` `"sdk"`: neither is the owner's;
  - a line sent in through the SDK's input is written with the origin it claims, so in a session with a terminal-typed prompt only terminal-typed prompts count;
  - a tool's result is a `tool_result` block;
  - the main conversation's lines have `isSidechain` false; any other line (a subagent's) is never the owner's.

  One recorded session per supported version is a fixture, with made-up words. The hook waits up to 2 seconds for a lagging file. A transcript it can't read, or a shape it doesn't know, fails closed, with the fix: ask the owner to type it again, or run the command in their own terminal.
- **The owner's comment on the pull request also counts (R059).**
  - **Who:** the author's numeric GitHub id must be `identities.owner_github_id` in the base branch's profile. The agent's account never counts.
  - **What:** a comment that starts with `yes` and names each decision's id (`yes 0163 0171`). One comment may approve several decisions. It must be a plain yes (R078). The owner's words without the number approve nothing ("yes" is in many comments).
  - **Bound like chat:** every name on the decision's `- What changed:` appears in that comment, or in an earlier comment that names the decision and was never edited (R082; was: last edited before it). A decision that grew after the comment loses it.
  - **Where it runs:** `.github/workflows/approvals.yml`, Medium and up. It runs on `issue_comment` (created, edited, deleted) and `pull_request_target` (opened, synchronize, reopened), which GitHub runs from the default branch. It checks out the base branch's `tools/guard` and profile only, never the pull request's code, so section 07's "never `pull_request_target` for code from forks" holds. It reads the pull request's decisions and comments through the API afresh on every run, and posts the commit status `rekha/approvals` on the head commit: `success` with the approved ids, `success` "nothing to approve", or `failure` naming the ids that lack a comment.
  - **When it is not approved:** a failing or unverifiable API answer, or no owner id in the profile. An edited comment gives no yes (R082; was: it counts as its current text); a deleted one withdraws its yes. A new head commit is judged again.
  - In v0 every decision a pull request adds or changes counts as granting an ask-first action. That includes one that names a bot's standing grant: a bot's pull request cites the standing decision already on `main` and adds none, so a pull request that adds one is giving a new standing yes. CI's R052 check doesn't take such a decision as the yes for an ask-first file.
  - **Not approved either:** a pull request whose files GitHub didn't list in full (it lists 3,000 at most), or whose head moved while it was read. A decision with empty quotes for the owner's words is asked for like any other.
- **How much is needed depends on the level (R061).**
  - High: `rekha/approvals` is a required check, pinned to the GitHub Actions app (`protect.py`, `approvals-required`), so a decision that grants an ask-first action passes only with the owner's comment. A bound chat yes still lets the agent go on locally.
  - Medium: a bound chat yes is enough; the workflow runs and a comment counts, but the status isn't required.
  - Low: unchanged.
- **The guard blocks writes to the transcript folder** at every level, by an edit tool or a shell command; no decision lifts it. This covers the folder of `transcript_path` and Claude Code's `projects` folder above it (`~/.claude/projects`, or under `CLAUDE_CONFIG_DIR`).
  - A shell command that names a file there is let through only for programs that read and print (`cat`, `head`, `tail`, `grep`, `rg`, `wc`, `ls`, `stat`, `file`, `less`, `more`, `jq`, `cut`). The hook can't tell what another program does with the file (`ln -s`, code in `-c`).
  - A `claude` run that continues a session that exists (`--resume`, `--continue`, `--session-id`, `--fork-session`, `--from-pr`, `--teleport`, or an argument known only at run time) is blocked. Its prompt is written into that session's transcript, and with `--input-format stream-json` as a human's (found in the G review, on Claude Code 2.1.337).
- **Decisions leave CODEOWNERS at Medium and High when the owner chose "an agent merges"** (`C2 = agent`). The guard's own files stay code-owned, and CI keeps the decisions among R-GUARDS' files. With `C2 = person` or `agent-low-risk` nothing changes.
- **`require_all`:** `require_decision(..., require_all=True)` needs every value named. Activation and critical-module decisions (plan 08) name both values; the wrappers keep "any one".
- **The playback's "Your go-aheads"** is shown when `C2 = agent` at Medium or High, and at High at every merge choice. It says that a typed yes is checked, what an agent merging changes, and, at High, that the pull request waits for one comment.
- **Known limits:**
  - a short "yes" is bound to the agent's own question;
  - pasted text counts as the owner's, since the transcript doesn't mark it (Claude Code 2.1.329 and 2.1.337); a line that is marked as pasted, under any key or block named for a paste, never gives a yes, though it can still take one back (R097);
  - at Medium, CI checks only the decision's shape;
  - unattended sessions (v0.1) must mark their prompt.
- **Before it ships:** the live check (with G2's) tries each forgery of the status and records the result:
  - the agent's token posting it;
  - a workflow on another branch posting it;
  - a comment by the agent's account;
  - a comment edited after the head moved.

  `docs/research/admin-bypass-live-check.md`, NOT YET RUN.

## Addition (2026-12-15, R058, R060, R063): Renovate's library and Postgres updates merge unattended

Besides R052's action pins, the pack seeds three standing decisions for Renovate's own pull requests: `0003`
(versions of the Python packages `pyproject.toml` already lists), `0004` (versions of the npm packages
`package.json` and `frontend/package.json` already list) and `0005` (the Postgres image's digest in
`docker-compose.yml`, its name, tag and settings unchanged). `tools/guard/stack.toml` gives each its table
(`[dependency_pins.python]`, `[dependency_pins.node]`, `[image_digest]`) with R052's keys, plus `lockfiles`
or `image`. Each decision's `- What changed:` names its own grant and nothing else (`- Modules: repo`), and no
wrapper takes a standing decision as its `--decision`.

- **The normalised hash (R063).** The manifest's entries for those four files name a hash form
  (`python-versions`, `npm-versions`, `image-digests`) and their `sha256` is taken over the file without the
  versions of packages already listed, or without the images' digests. Names, extras, markers, how a version
  is held (`==`, `>=`, `^`, `~`), the image's name and tag stay in, and a fixed word stands where the version
  or digest was, so a pin loosened or taken off changes the hash (G review: both hashed like a bump before).
  So a version or digest bump changes nothing Rekha records, for anyone, and nothing is
  written after a merge; a new, renamed or removed package changes the hash and goes through `make add-dep`.
  CI hashes with the base's form. R-COOLDOWN, R-LOCK and R-CVE judge the version.
- **Unattended, and only so (R060, R063).** CI fails Renovate's own pull request unless the diff is that one
  kind (the same package or image on each changed line, only the version or digest different), nothing else
  changes but the kind's lockfile (nothing at all for the digest), it names the base's standing decision for
  the kind, and every commit from the merge base to its head is Renovate's: GitHub's API lists exactly those
  commits, each with Renovate as author, Renovate or GitHub's `web-flow` as committer, and a signature GitHub
  verified. An unreadable API counts as not Renovate's. The diff check and the author check are independent.
  A bot pull request that mixes two kinds is refused whole.
- **Who merges.** When an agent merges (C2 = agent or agent-low-risk), `renovate.json` lets Renovate merge
  these itself once CI passes; under C2 = person the owner merges them. GitHub Actions pin updates keep R052's
  route and stay owner-merged (CODEOWNERS on the workflows) until v0.1's layered rulesets. This narrows R060.
- **The playback** names what is seeded: "Standing go-aheads Rekha starts you with", each decision by number,
  and who merges them.
- **A re-render never seeds a second decision with a number the team used.** When the team already has a
  `docs/decisions/NNNN-*.md` other than the one Rekha would seed with that number, the render refuses before
  writing anything and says how to renumber theirs.
- **Left open:** the Postgres digest pin itself (plan 08 T11); a repo rendered before 0003-0005 that wrote its
  own decisions with those numbers gets the refusal above and renumbers (in v0; from v0.1 Rekha renumbers
  the team's decision itself, 2026-12-16 note below).

## Addition (2026-12-15, R057): production reads are off

This replaces two lines of the R034 addition above. `prod_query.py` is no longer in the builder's allow list, and settings deny it at every level, not only at High. The script itself refuses whatever it is given, with or without a decision. R-SECRETS also treats a variable named like a production database address as a secret: a command can't print it or pass it on. Section 07's R057 addition has the whole of it.

## Addition (2026-12-16, a note on the guard-tighten lane): the owner's picks on the G review

- **Auto memory's folder gets no exception from the transcript-folder block** (R056 above). Claude Code keeps auto memory under `projects/<project>/memory/`, inside the blocked folder, so an agent can't save a memory there either. Rekha repos switch auto memory off (R045), so nothing needs to.
- **A re-render that would seed a decision number the team already used keeps refusing in v0**, with the renumber fix (R058 above). Rekha renumbers the team's decision itself in v0.1.
- **`make agent` refuses an agent token that holds the `workflow` scope:** section 07's addition of the same date.

## Addition (2026-12-16, the try fixes): fresh installs under the cooldown, and the guard's own tests

- **R-COOLDOWN with no lockfile yet:** `pnpm-workspace.yaml` sets `resolutionMode: time-based` beside `minimumReleaseAge`. With the default (highest) mode pnpm refused a transitive release still inside the cooldown (`ERR_PNPM_NO_MATURE_MATCHING_VERSION`) instead of taking an older one, so a fresh render failed for about a day; time-based resolution takes each dependency as it was when the newest direct pin came out, which is already past the cooldown.
- **`make verify` and the guard's own tests:** they run only when a file under `tools/guard/` (or `.rekha/roles.toml`) changed against main, and the ladder says aloud when they are skipped. They always run in `make verify-full`, in CI (`CI` set) and with `--only`.

## Addition (2026-12-17, the try-fixes review): what the review tightened

- **The guard's own tests fail closed.** "Changed against main" counts a deleted file and a file moved away (by its old name), and reads the committed difference from `origin/main` or `main` plus the working tree; `--base` and `--files` never narrow it. When git can't say (no `main`, no repository, a failing git), every step that runs only when its files changed runs, and the ladder says why.
- **pnpm without install scripts.** `make setup` installs the pinned pnpm with `npm install --ignore-scripts` and links the machine's native binary (the exact-pinned `@pnpm/exe.<os>-<arch>` package npm brought) over the wrapper's placeholders itself, so nothing from the package runs during the install and setup doesn't depend on npm still running install scripts. The download is checked by npm against the registry's hash; the repo pins the version, not a hash of its own (the same trust as CI's pnpm action).
- **The tool folder.** `REKHA_TOOLS_DIR` is made absolute, and a path `make` can't carry on PATH (a space, `$`, `#` or `:`) is refused by setup before anything is installed there.
- **R-LOCK in CI.** With `CI` set, `make setup` resolves nothing: a `uv.lock` that is missing, or a `pnpm-lock.yaml` that is missing or holds no frontend entry, fails with "run it on your machine and commit it". Resolving once is for a new render on a person's machine, where git shows the new lockfile.
- **The cooldown on later installs.** With a lockfile, time-based resolution never moves a locked package back to an older version, and a locked install still refuses an entry inside the cooldown (both tested against a local registry).

## Addition (2026-12-17, the second hands-on try): made-up phone numbers in any country

R-PII takes a phone number as made up when it holds 555 (the US), when it is one digit repeated after the country code (+91 99999 99999), or when it is in one of the UK's ranges set aside for drama (07700 900xxx, 020 7946 0xxx, 01632 960xxx). Its fix names those forms, so the advice fits a non-US product. The planted example is a North American number whose exchange starts with 0, which no one can have.

## Addition (2026-12-19, R071): two yeses fewer

Owner, 18 Dec: "yes your picks are good". Two things the guard asked for needed no new yes. Everything else on the ask-first list asks as before, and an approval is still never defaulted, inferred or capped (R070).

### A migration that only adds tables or columns

It needs no yes. Every other new migration does, as before, and so does one the reader can't make sense of.

- **One reader.** `tools/guard/migrations.py` reads the file as text (Python's syntax tree) and never imports or runs it. The hook (R-ASK), CI, the planted examples and `make new-migration DRY=1` all ask it, so they can't disagree. It passes only what is on its list: an unknown operation, argument, import or statement is a reason to ask.
- **Which files.** Everything a `migrations/` folder can run, anywhere under `backend/`: any `.py`, whatever its name (Django loads every module there, not only `0001_x.py`), the folder's `__init__.py`, and compiled files (`.pyc`, `__pycache__` included, and `.so`), which always ask. The folder's own `__init__.py` asks nothing while it is empty. A link, or a submodule, where a module or its `migrations/` folder would be asks too. Once merged, none of these files changes (R-MIGR). `MIGRATION_MODULES` stays unset in every settings file, which a backend test holds, so there is no other place to load them from.
- **The gate is CI**, which reads the file at the pull request's head, by the settings of the base branch and of the pull request; both must say add-only. The hook reads a file written whole with the Write tool. One that arrives any other way (a shell command) waits for the yes, and so does a change that makes an unmerged add-only migration do more.
- **The reviewer.** CI also wants `migration-reviewer: PASS` on a line of its own in the pull request's Reviews section (the last such verdict counts; `FAIL`, `NEEDS-OWNER`, "PASS or FAIL", a comment or an unticked box don't). An agent could write that line itself, so it is a reminder and a record, not the gate.
- **An owner's never** that covers migrations still asks. So does Medium's and High's rule for a committed migration: it never changes (R-MIGR), whatever else the pull request adds.

A file is add-only when all of this holds:

1. It is plain UTF-8 under 1 MB: imports from a short fixed list (no `as`, no `*`), then one `class Migration(migrations.Migration)` with `initial`, `dependencies` and `operations`, each once, written out in full, and nothing else. A list some code builds, a helper, a decorator, an alias, `run_before`, `replaces` or `atomic` is not add-only.
2. Every operation is `migrations.CreateModel` or `migrations.AddField`, with named arguments, or `AddIndex`, `AddConstraint` or `AlterUniqueTogether` on a table the same file made above (Django writes them apart from the table when a key to a later table comes between). `RunPython`, `RunSQL`, `SeparateDatabaseAndState`, an index or a constraint on a table that was there, `AlterField`, `RemoveField` and any other ask.
3. **`CreateModel`**: name, fields and options only. Django's own field types with arguments on the list; bases only `models.Model`; no `managers`, `managed`, `proxy`, `swappable` or `required_db_*`. Options hold plain values, or Django's indexes and constraints built from plain values, `models.Q` and `models.F`. A callable default is `timezone.now`, `uuid.uuid4`, `dict`, `list` or one the stack lists (`stack.toml [migrations] new_table_defaults`): a new table has no rows, so the migration never calls it.
4. **`AddField`**: the column is safe on the rows already there.
   - It is nullable, or has a written-out default (`default` or `db_default`) that isn't None, or `dict` or `list`. No other callable default, and no `auto_now` or `auto_now_add`, even on a nullable column: each writes a made-up value into every old row.
   - A foreign key is nullable and has no default.
   - It isn't unique, a one-to-one key, a primary key or an auto field, and asks for no index of its own (`db_index=True`, a slug field), which would scan or lock the old table.
   - A many-to-many field is a new table, so it is add-only.
   - A column added to a table the same file made above is judged as part of that table.
5. Names that reach SQL as written (tables, columns, indexes, constraints) are plain identifiers, and sizes are whole numbers.
6. It makes no table or column the module already had, by the names in the folder's other migrations, renames followed. With a `db_table` or `db_column` of its own, such an "add" goes through, and the app reads the new, empty one while the old rows stay behind.
7. In CI, no `.gitattributes` that reaches the file has `working-tree-encoding`, `filter`, `ident` or `export-subst`: with one, git writes other bytes to disk than the ones CI read, and text in a string can come out as code. Line endings are fine.

Still asking, on purpose: an append-only table (its trigger is SQL), a table whose model has a custom manager, an index on a table that exists, and a default the database works out (`Now()`).

### Switching on a never the owner gave in the interview

`make rule-activate RULE=R-NEVER-<n> TARGET=<target>` with no `DECISION` asks nothing and cites decision 0001.

- **What 0001 records.** When the owner gave the nevers (`sources.B3` is `owner`), 0001 has a line for each one that waits for code: `- Fingerprint of R-NEVER-<n>:` and the SHA-256 of its id, text, kind of check, parameters and reason.
- **What is covered** (`tools/guard/interview.py`, for the tool and for CI): a never with exactly one such line, whose fingerprint is the same today, for a target it waits for, while 0001 is in force.
- **What still needs a decision:** Rekha's default rules; nevers the agent proposed on the skip path (R073); a never added later, or whose text, kind of check, parameters or reason changed, before or after the first commit; a repo set up before this, whose 0001 has no such lines; a 0001 another decision replaces.
- **CI (R-GUARDS).** The profile may change with no new decision only when `activated` rows added at the end, each citing 0001 and holding exactly `rule`, `target` and `decision`, are all that differs. The parsed files are compared, not the diff's text; a key written twice, a changed mode or a link is refused. Whether each row is covered is judged from the profile and the 0001 of the base (the merge base and the branch's tip), never from a file the pull request can change. The rule list, the never's planted test and the manifest then pass only when they hold exactly what the tool writes. A new row that cites 0001 for anything else is a finding, even beside a decision that names the profile.

### A merged decision is no yes for a guard file

A hole closed on the way. 0001 names `.rekha/profile.json`, so a pull request that cited it could change anything in the profile, the owner's GitHub id included, with no finding; and any merged decision that named a guard file opened that file for good. Now R-GUARDS, and R-GEN for a generated file with no known source, count only a decision the pull request adds, as R-ASK already did. One on the base branch, at the merge base or its tip, was the yes for an earlier change, and the finding says so. The standing grants (0002 to 0005) are checked on their own, from the base branch, and work as before. The wrappers are unchanged: a merged decision that names `merge.py` still lets an agent merge, and `accept_edit.py` still records under one, but CI then asks for a new one.

## Addition (2026-12-19, try 3): a draft test is the agent's own

In a hands-on try the guard refused to let an agent delete a screenshot spec it had written minutes before and never committed, so the owner, who doesn't read code, was told to delete it by hand. R-TESTS now leaves a draft to the agent: it may delete, move or overwrite a test file that was never in any commit. It may not skip one.

- **A draft,** as `tools/guard/drafts.py` reads it, is all of:
  - a plain file that is there now: not a link, and with no second name on disk;
  - its path is in no commit git still knows: HEAD, every branch and remote branch, every worktree, the stash and the reflog. So a commit taken back with `git reset` doesn't make its tests drafts;
  - no test in HEAD is missing from the working folder or turned into a link. Otherwise the file could be that test under a new name, staged or not. (A test only taken out of the index is still there, so it isn't missing.)
- **Not a draft:** the planted test of an owner's never, which `make rule-activate` writes before anything is committed.
- **When git can't say, it is no draft:** no commit yet, no git, a repo inside this one, more than 25 such files in one call, or a command the guard reads only as a guess (inline code, `xargs rm`).
- **Unchanged:** a committed test can't be deleted, emptied, replaced whole or given a skip, on any branch. No test file, new or old, draft or not, can be given a skip: a failing new test would turn green, and a repo with no pull requests has no CI to see it. CI refuses a pull request that adds a skip or deletes a test already on main, whatever the hook let through.
- **Closed on the way:** `git mv -f <any file> <committed test>` replaced the committed test's text and wasn't seen as replacing it.
- **Known limits:**
  - Git doesn't know who wrote a file, so a test a person left uncommitted in the same folder reads as a draft too.
  - The guard can't tell a temporary test from a new test that fails. The old rule stopped an agent deleting the second; now only the `tdd` and `task` skills and the reviewers do. A test that was committed, or that a plan names as evidence, is not affected.

## Addition (2026-12-19, try 3): a turn may end red to ask the owner

In the same try the Stop hook demanded green checks from a turn that ended by asking the owner for a yes. Agents moved their drafts out of the repo to be able to ask, and the owner got one question up to four times. R-DONE still never lets work be handed in red; what changes:

- **A question ends the turn.** The hook lets the agent stop with red checks when the last line of its message (the Stop input's `last_assistant_message`) is `Waiting for your answer: <a question>?`. AGENTS.md says it for any message that waits for the owner, the `task` and `debugging` skills too, and so does the block's own message.
  - It is a fixed line, not any question mark, so "All done. Anything else?" doesn't count. Nor does the line with a question that asks for nothing: under three words, "anything else", "what's next", "should I continue". A question that names what would go on or stop ("should I stop the evening reminders?") counts.
  - **The owner sees it is red.** The checks still run, and the hook shows the owner (Claude Code's `systemMessage`) that they are red, at which step, and that the work isn't finished.
  - **The next stop needs green again.** A question is neither one of the 3 tries nor a reset of them.
  - When the check runs out of time, the owner is told it couldn't finish.
- **Docker not running is reported as that.** `stack.toml` `[stop.service]` names the service, the words the ladder prints, the service's own probe (`docker info`) and the fix. When the step that stopped the run never started and said those words, and the probe fails too, the agent is told once, with no try counted. If it stops again while the service is still down, the turn ends and the owner is told what to start and that the work isn't checked. A check that ran and failed is red whatever it printed. When the checks had already failed in the same turn, both messages say so: an agent can quit Docker itself.
- **The message leads with the failure:** the ladder's line for the step that stopped the run, then the end of that step's output, with error output in the place it was printed. Lines holding a text from `[stop] noise` are left out (ESLint's "File ignored because of a matching ignore pattern").
- **Known limit:** the hook can't judge whether a question is worth asking. An agent that ends a turn with a made-up one leaves red checks behind, with the owner told so; pre-push, CI and the merge still refuse them.

## Addition (2026-12-19, try 3): two refusals that say what is wrong

- **A yes through `claude -p` still doesn't count** (R056): Claude Code writes such a prompt without saying who typed it. The refusal now names that cause ("this session was started with claude -p, where the guard can't tell who typed the yes") when the decision's words came in through `claude -p`, or the session has no other prompts. It says to leave the decision file alone, and that the owner starts `claude` in the folder themselves and says yes there, or runs the command in their own terminal.
- **A shell loop over `make … NAME=$x` stays refused** (R-GIT). The guard reads a command as a flat list, where a variable's value outside the loop's own body, in a subshell or after a list that never ran isn't known, so judging even a loop over plain words needs a second reader for loops. The fix now says to write one plain `make` line per value.

## Addition (2026-12-19, try 3): the Stop hook's output names the real failure

- A fast run names each changed file, and eslint printed "File ignored because of a matching ignore pattern" for every generated one (`routeTree.gen.ts`, the API client), so the real failure was cut off. The lint step now runs eslint with `--no-warn-ignored`.
- A step that needs the database and can't have it prints `NOT RUN  <step>: Docker isn't running, so the database can't start. This is not a failing test. Fix: open Docker Desktop, wait until it says it is running, then run `make verify-fast` again.` (or "the database didn't start" when it is something else), as its last lines, not "see above". The run still exits 1: nothing was checked.

## Addition (2026-12-19, try 3): two runs at once in one folder don't disturb each other

The owner's agent and a reviewer (or two `make verify-full`) may run the checks in one folder at the same time. Four things were shared, and each failed a run that had nothing wrong with it:

- **The planted examples** were written into the working tree, at the same paths by every run: one run deleted the other's, a copy of the tree failed halfway (`shutil.Error ... _planted_r_lock_1`), and a lint beside them met a file nobody wrote. `expect_broken` now always plants in a copy of the repo (`in_copy`), with the installed packages linked in, and never in the working tree. The copy leaves out names that start `_planted_`, `planted_` or `rekha_planted_`, and is tried again, a few times, when a file vanishes between being listed and being read; any other copy error stops the test.
- **The test database** had one name per folder (and per shard). Each test run now takes the first name no other run holds (`backend/config/free_database.py`, a Postgres advisory lock that ends with the run): the usual one, then `_2`, `_3`.
- **The browser tests** share one database and one pair of ports in a folder (their own since try 4, below), so they take turns: the second run prints `waiting  e2e: ...` and goes on after the first (`alone = true` in `tools/verify_steps.toml`).
- **Starting the database** takes turns the same way.

## Addition (2026-12-19, try 4, R075): the question and the decision name the same things

In two rehearsals of one task the owner's yes would have been refused: the agent asked first, wrote the decision afterwards, and named things differently in the two. What a yes needs is unchanged (R056, R059): the owner's own typed next message, after a question naming everything the decision names.

- **Draft first, then ask.** `make decision-ask ID=<id>` (`approvals.py --ask`) reads the drafted decision and prints one line, `For the record: …`, with its whole `- What changed:` text, and under it the names the guard will look for. It finds them with the functions that judge the yes, so the two can't differ. It writes nothing and grants nothing; a decision whose owner's words are empty is no yes.
- **A wrapper's exact path is its name.** In an approval, a question or comment that says `tools/guard/wrappers/merge.py` names `merge.py`, for the guard's own wrappers only (the list is in `approvals.py`). `other/merge.py`, `x/tools/guard/wrappers/merge.py` and every other file have no second name, a decision that names the path isn't met by the bare name, and a file itself called `merge.py` is never read this way: not the one the call is about, nor one a command gives a wrapper (`accept_edit.py`), nor, in CI, one the pull request changes. The guard compares names, not what the question says will be done with them: as before, a yes to a question that names `merge.py` covers running it. The rest of the guard matches names as before.
- **Words after the closing quote.** Exactly one form is read: `"yes to both" (asked: "…")`, in double quotes, is `yes to both`. With anything else after the quote the whole line is read as the owner's words, as before, so it is refused. No list of limiting words is kept: one would always miss some ("partly", "hold off on the package"). Empty quotes are still no words.
- **The refusal names what was missing:** each name the question (or the comment) lacked, and the way on: print the line, ask again with it, have the owner type their yes again. In a `claude -p` session, where no yes counts, it names a mismatch too instead of saying the decision isn't the cause.
- **Claude's question box is not a typed yes.** An answer picked there (AskUserQuestion) is written to the transcript as a tool's result, with nothing that says a person typed it, so it has never counted. The refusal now says so.
- **An older `python3`.** The wrappers need Python 3.11, and macOS's own is 3.9. A wrapper started by an older one asks `uv` for an installed 3.11 or newer (no download, no project or config read, no `uv` or Python that lies in the repo, whatever the search path, a link or a variable says) and replaces itself with it: same script, same arguments, isolated mode. It tries once, and says what to install when there is none. The command's spelling doesn't change, so the hook's parser and the allow and deny rules don't either.
- **`push.py` pushes and nothing else.** Its message says no pull request is open by it.

## Addition (2026-12-19, try 4): the browser tests have their own database and servers

A patient a browser test made up stayed in the list the owner opens with `make dev`: the tests used that database, and `restore()` in `backend/seed.py` only puts the demo logins back.

- **Their own database**, `<this folder's database>_e2e`, in the folder's one Postgres (`tools/worktree_env.py --browser-tests`). Every run starts with it empty (`backend/config/browser_database.py`, which the Playwright config runs before it starts Django), then migrates it and makes the demo logins. Only a name with that ending is ever dropped, never in production, and only a database that file made (it leaves a comment on each) or an empty one: a database a person gave such a name is refused, with nothing changed. The browser tests always use the local settings, so a shell set up for another environment (`DJANGO_SETTINGS_MODULE`, `DATABASE_URL`) can't send them to its database. The database `make dev` uses is neither read nor written, so nothing typed in by hand is touched.
- **Their own servers**, on the folder's web port + 2000 (Django) and + 3000 (the page). A `make dev` that is running is left alone, and never used; a server already on those ports stops the run with Playwright's own message. Both end with the Playwright that started them, however it ends (`tools/run_while.py`): Ctrl-C or an agent's time limit doesn't leave one on its port for the next run to meet.
- **Between spec files** the demo logins are put back, as before. A row one spec adds is there for the next spec of the same run, and gone at the next run.
- Screenshots taken by a browser spec (`frontend/e2e/screenshot.ts`) come from that database too. A person, or an agent, who clicks through `make dev` by hand still writes to the folder's own demo data.

## Addition (2026-12-19, try 4): R-ROLES reads the auth that really guards a route

`backend/tests/rules/test_api_roles.py` read each route's own `auth=` only, so a route closed by its router (or by the API's default) read as "open to anyone". It now reads the operations the API serves, where Django Ninja has already settled it: the route's own auth, else its mount's, its router's, a parent router's, else the API's. A route that sets `auth=None` under a closed router is still open, and so is one whose router, or the place it is mounted, sets `auth=None`: each fails unless it is on the public list. An id on the public list must be one route's, so a second open route can't pass by copying it. The file proves both directions with real requests to an API made up for the test.

## Addition (2026-12-19, R078): the decision quotes the owner's whole reply, and only a plain yes counts

The guard looked for the decision's quoted words inside the owner's message. "yes to the page, but do not merge", quoted as "yes", let the merge command run, and so did "I never said yes". What else a yes needs is unchanged (R056, R059, R075).

- **In chat, the whole reply.** The words on `- The owner's words:` are the owner's whole typed message: equal after collapsing spaces (a line break is one) and straightening quotes, letter case kept. So whoever reads the decision sees everything the owner said. A reply of several lines goes on the one line. Quotes, backticks and Markdown in it stay as typed, inside the outer quotes; `(asked: "…")` may still follow a reply that has no double quote in it.
- **Only a plain yes counts.** Code can't understand "yes to the page, not the merge", so it doesn't try. A reply is a plain yes when it has a word that says yes, and beside it nothing but:
  - words that add nothing ("please", "to both", "go ahead", "thanks", "haan kar do"), common short spellings and a 👍 included;
  - decision numbers, with this decision's among them;
  - the files that were asked about, when the reply names every name the decision has.

  Both word lists are in `approvals.py` (`plain_yes`), in English with a few Hindi words. Words that are harmless in one phrase and not in another are read only in that phrase: "ok with me" but not "do it with me", "theek hai" but not "theek kar do" (put it right), "yes, that's fine" but not "do this, that's all". "That's ok" alone is also how people decline, so it is asked about again. A reply that breaks off ("yes to the") or takes a number out ("yes 0163 -0171") isn't a plain yes.
- **The question says what to type.** An honest "yes to the package and the page" can't pass: the guard can't tell plain words for everything from plain words for a part. So `make decision-ask` prints a second line for the question, `Reply "yes" to agree to all of it, or tell me what to change.`, and that "yes" is a plain one. The question is the only one in its message: an answer to another question beside the yes makes the reply more than a yes. `make plan-clarify` says so too, where it prints questions and approvals in one go.
- **Why a list of what's harmless, and not of what limits.** "yes to the page" limits a yes with no limiting word in it, and R075 already found that a list of limits always misses one. So any word the guard doesn't know is asked about again. That costs one more question, also after a harmless "yes, set it to 60 s", and never lets through what wasn't agreed. A question mark is never a yes, nor is an attached image or document, which the decision couldn't show.
- **After anything else,** the refusal says to cut `- What changed:` down to exactly what was agreed and to ask again for that alone, or to delete the draft on a no. It doesn't repeat the reply, which may hold anything the owner pasted.
- **A plain yes quoted wrong** is put right in one go: the refusal prints the line to write. It shows only a message the owner typed in answer to a question that named everything, so it gives an agent nothing to forge, and no command writes the line for it.
- **The editor's own note.** In the editor's panel a message can start with a text block Claude Code writes (`<ide_opened_file>`, `<ide_selection>`; measured on 2.1.3xx). It is left out, or a plain yes typed there with a file open would be refused. A selection stays when the reply points at something ("this", "that", "these", "those", "above"): the owner may have marked one line of several and said yes to that.
- **In a comment on the pull request** the same plain yes is needed, starting with `yes` and naming each decision (`yes 0163 0171`). "yes 0163, but not the merge" approves nothing, not 0163 either, and the workflow's log says what to ask for.
- **Not touched:** decisions already merged, the interview's decision 0001, standing grants, and decisions that record what the product should do and let no call through: they may quote any part of what the owner said. An instruction in the owner's first message never was a yes, since no question came before it (R056).
- **What it can't judge:**
  - whether the question was clear, or had two sides ("shall I do this or that?" answered "yes");
  - whether "both", "that" or "all three" is everything, when more was asked;
  - a yes typed in jest, or "ok" meaning only "I have read it";
  - what the owner says in a later message. A yes stays good for the session, and a comment until it is deleted or edited. (No longer so: R079, the next addition.)

## Addition (2026-12-19, R079): a later stop takes the yes back

A plain yes stayed good for the whole session: "wait, don't merge", typed after it, changed nothing. Now a yes counts only while it is the owner's newest answer. Still nothing is stored: the conversation is read again at every call.

- **The newest answer wins.** When a later question of the agent's names everything the decision names, and the owner's next message isn't a plain yes, the earlier yes is gone. A turn asks when it has the line `Waiting for your answer: …`, or when its last line is a question about going on or about one of the names. A report that names everything and ends "Anything else?" asks for no yes, so "thanks" or "make the title blue" after it takes nothing back.
- **A later stop.** Any later message of the owner's that says stop takes every earlier yes back, until a new plain yes to a new question. The message is read clause by clause (a clause ends at a comma, a full stop, a line's end, "so", "but", "and", "please"). It is a stop when one clause:
  - begins or ends with `wait`, `stop`, `hold`, `hang`, `pause` or `halt`: "can you wait with this one", "title is wrong stop". Words like "ok", "can you" and "i want you to" may come first;
  - is a refusal and nothing more: `no`, `not`, `don't`, `never`, `cancel`, `undo`, `leave`, `skip`, `mat`, `nahi` and the like, with only words around them that point at nothing on the page: "not yet", "i dont want this anymore", "leave it for now". A lone "no" deep in a longer message answers something else ("1. yes 2. no 3. blue") and doesn't count;
  - refuses going on, or a name in the decision: "do not go ahead", "I would not like to see it merged", "merge mat karna";
  - or has words nobody describes a page with: "hold on", "ruko", "rehne do", "I changed my mind", "my yes".

  Left out first: "no problem", "no rush", "don't forget …", "don't wait for me", "why is it not merged", "the wait time", "the stop button", "stop showing …". A stop that only quotes the agent's line (`> …`) isn't the owner's. The lists are in `approvals.py`, beside the lists for a yes.
- **Where that line is drawn, and why.** A stop misread costs a needless question; a stop missed may merge, though the agent reads the message too and obeys it (section 09). The first version looked at the whole message: `wait` or `hold` anywhere, and "no" or "not" in any message of five words or near "merge" or a file's name. Its review found that this cancels a yes for "why is it not working?", "add a hold list", "no need to show me screenshots", and for nearly every remark about a page whose file is `page.tsx`. Counted the same way for both (counts only, about 4,300 owner messages on one computer, a merge as the decision): 11.6% read as a stop before, 6.5% now, real stops included. On 300 made-up messages written by someone who hadn't seen the rule: 65 of 180 ordinary ones were misread before and 20 now; 23 of 120 stops were missed before and 16 now (8 after a few words were added from them). What still costs a question: a "no" to another question, "wait, I found a bug", "hold the phone number in a bigger font".
- **Anything else** ("also make the title blue") takes nothing back.
- **Typed while the agent works.** This is the likeliest moment for a stop, and it is no prompt line. Measured on the transcripts of one computer (2.1.2xx and 2.1.3xx, the editor's panel; structure only):
  - about 800 such messages, every one an `attachment` line of the main conversation whose `attachment` has `type` `"queued_command"`, `commandMode` `"prompt"`, `origin.kind` `"human"`, and the text blocks in `prompt`. It is written when Claude Code hands the message over, before the agent's next step;
  - a background task's report has the same `type` with `commandMode` `"task-notification"`, and another session's message has `isMeta`: neither is the owner's;
  - until it is handed over there is only a `queue-operation` line, nearly always without its text.

  No message typed this way was found for the terminal. The 2.1.337 program writes `promptSource` `"queued"` on one that waited until the turn ended, and `"suggestion_accepted"` on a suggested one the owner sent: both are read, and so is an attachment with no origin. All of these can take a yes back and none can give one, and so can a message typed in the editor's panel in a session begun in the terminal (R056 gives no yes there).
- **Esc alone** is a `user` line with one text block, `[Request interrupted by user]` or `[Request interrupted by user for tool use]`, and neither `origin` nor `promptSource`. It already stopped the call that was running. Of 54 in main conversations, the owner's own message came next 46 times, and a background task's report 7 times: that report sets the agent going again with no word from the owner. So after Esc the yes doesn't count until the owner has typed something, and then that message decides: "also make the title blue" lets the yes stand, "wait" takes it back. Esc alone doesn't take it back for good, since it is also how people break in to add something.
- **The refusal** says in plain words that the owner said stop after their yes (or answered a newer question, or pressed Esc), and that the agent must stop and ask again. It never repeats their message.
- **In a comment on the pull request** the same words count. A later comment of the owner's that says stop takes the yes back for the decisions it names ("no 0171" leaves 0163), or for all when it names none, and the workflow's log says so. A new comment `yes 0163 0171` after it counts. A stop counts from when it was last edited; an edited yes counts no more (R082, the addition at the end of this section). GitHub lets any account with write access edit or delete anyone's comment on a pull request, and the comment keeps its author ([docs](https://docs.github.com/en/communities/moderating-comments-and-conversations/managing-disruptive-comments)). So the hook (R-GIT) blocks `gh api` calls that change or delete a comment that is already there.
- **What is done stays done.** Only later calls are refused. Merged decisions, decision 0001 and standing grants aren't looked at.
- **What it can't catch:**
  - a stop in other words ("tomorrow", "give me one day before you merge"), and one in another language than English or a little Hindi;
  - a message typed while the agent is already writing the call, or beside another call of the same step: Claude Code hasn't handed it over yet. The same while a subagent works: the main conversation gets the message when the subagent is done. Esc stops a call at once;
  - an owner's comment that another account with write access deleted, or a stop it edited away, outside the hook (a yes edited into a comment no longer counts: R082);
  - a yes the owner went back behind with Claude Code's rewind: the file still has it, so they say stop as well;
  - a transcript that lags: the hook reads again while a yes is missing, not to look for a stop;
  - a stop said anywhere but this chat or the pull request.

## Addition (2026-12-19, plan 06 T2-T4): `make health` proves the rules again

`make health` takes each rule's proof from a run, never from a file being there: `planted` from the planted tests' own results, `guard-planted` from the planted tool calls sent through `.claude/hooks`, `wired` from the ways in its table test names, run with `tools/verify.py --evidence`. A test that was skipped, deselected or never collected proves nothing. R-GUARDS needs both of its proofs. Section 10's addition of the same date lists what each level holds.

## Addition (2026-12-19, R080): a never's check is proved on what the owner means

A never that gave a web address as its pattern (`graph.example.com`) was read as a dotted Python name. The check looked for `import graph`, so a real call to the address passed, while the playback had said the rule was on. The planted test passed too: it wrote `graph.example.com` as a Python name, from the same misreading.

**How the pattern of an owner's never is read** (`tools/checks/never_patterns.py`; Rekha's own rules keep their kinds). Quotes round it, `()`, `.*` and `\.` are taken off first. When it can be two things, both are looked for.

| Pattern | Found in |
|---|---|
| A web address: `graph.example.com`, `*.example.com`, `https://api.example.com/v1`, `10.0.0.5`, `pay.internal:8443` | Every string the code could build a call from: plain, f-string or template, joined with `+`, `join`, `format` or `%`, through a name set once in the same file; settings too. Subdomains count, letter case doesn't, and in a path a version (`/v1`) stands for every version and a blank (`{id}`, `:id`, `PHONE_ID`, `*`, a number) for whatever fills it. In Python also where it is borrowed from the allowed place: a constant, a setting or an HTTP client (`httpx.Client(base_url=…)`) imported from a file there, also through other files. A link to it counts; the page's own text, comments and docstrings don't. Looked for in the backend **and** the frontend, wherever it is allowed |
| A name: `paysdk`, `requests.post`, `send_receipt`, `PayClient`, `objects.raw` | Imports (any letter case, aliases, `import_module`), calls, and methods on what was imported or made in the same file |
| A package no Python name can be: `pay-client`, `@pay/client` | Frontend imports |
| A setting: `PAY_API_KEY` | That name or that whole string, outside `backend/config/` and the frontend's config file, where a variable becomes a setting (R-ENV) |
| Words: `guaranteed results` | Strings and the page's text, letter case and line breaks ignored |
| Anything else | That exact text, comments aside |

**The proof is written apart from the check.** `tools/checks/never_examples.py` writes the planted examples from what the pattern means: HTTP calls for an address (written out, with a part filled in at run time, joined from pieces, kept in a setting), an import for a package, a call for a function, code that reads a setting. It may not use the check's reading of the pattern, and each example must be caught. The other kinds prove every parameter, not only the first: `pii-guard` each pattern and kind, `scoped-data` each model, and a path that is a folder a file inside it.

**`pii-guard` reads words as code names.** "Patient names" is `patient_name`, `patient.name` and the fields that hold a person's name; before, only the words themselves were looked for. A bare `name`, or the name of a thing (`file_name`, `task.name`), isn't taken for a person's: `names` alone is looked for with a person before it (`member.name`, `patient_name`). Words that say which detail (`patient names`) aren't looked for as words, so a prompt may say "never write patient names"; words that are the secret itself (`Secret Shopper`) are.

**What this doesn't catch**, so a never isn't more than it is:
- an address that isn't in the code: read from an environment variable or the database, or put together at run time from pieces the file doesn't spell out or from a name it sets twice or adds to (`+=`), from pieces kept in a dictionary or in two files; in the frontend, a constant taken from an allowed file there;
- a client the allowed module hands over from a function, or an SDK's client it keeps, then used elsewhere: the module's `api.py` must not hand one out;
- the same service under another address, its IP number, or an SDK the never doesn't name: an address and a package are two nevers, one for each;
- an object whose class the file doesn't show, when only the class is named, and a class made in the frontend then used through another name;
- files that aren't Python, TypeScript or JavaScript (a shell script, a workflow), files outside `backend/` and `frontend/`, and migrations, which no rule check reads.

The playback says the likely ones to the owner (section 03).

**A repo rendered before this** gets it with its next render: the two new files and, for an address, a second entry for the other half of the repo. The profile and each never's fingerprint stay as they are (the fingerprint covers what the owner said, not how the check reads it), so the first decision, its records of who said what and what `make rule-activate` accepts don't change. A never its check can't prove then fails its own planted test, which says what to give instead; changing it is a decision, as before.

## Addition (2026-12-19, plan 06 T5): only the owner marks decisions as read

`make health SEEN=1` records that the owner has read the merged decisions and agents' picks. An agent that could set it would hide its own choices, so it is stopped in three places, at every level:

- **The settings deny it** in each way the command is usually written, since `make` itself is allowed.
- **The hook (R-ASK) reads the command,** so a variable set before `make`, `env`, `export`, a shell inside a shell, the script called by its path and a program written on the command line are refused too, as is writing to the mark's own folder, `~/.rekha/`. Reading it is allowed.
- **Health itself refuses** `--seen` when an agent runs it, and runs nothing.

As with every hook rule, a program the agent writes to a file and then runs isn't read (R035).

## Addition (2026-12-19, plan 06 T5): three pins that came with known holes

The newest release of the API client's generator pins `cross-spawn`, `js-yaml` and `semver` at versions with published advisories, so a fresh repo failed its own audit (R-CVE): no pull request could pass at Medium and up, and level 3 couldn't be reached. `pnpm-workspace.yaml` now moves each of those exact versions to the release that fixes it, in the same major. When the generator pins a newer one, the line matches nothing and can be taken out.

Renovate leaves these lines alone: the file is Rekha's, decision 0004 doesn't cover it, and a raise could leave the major the generator was written for. A new hole in one of the three shows up in the audit, as for any package.

## Addition (2026-12-19, plan 06 T6): the nightly workflow

- **`nightly.yml` uses the actions `verify.yml` uses,** pinned the same way, so Renovate moves both. The standing decision 0002 and `[action_pins]` cover it (R052); each file's move is recorded with `accept_edit.py`.
- **Health's own tests still have no verify step** (R077, item 5). Run in a rendered repo for the first time, 62 of 363 fail there: they expect the repo Rekha's tests render, with a payments module and every area in use. A step needs tests that bring their own small repo instead of copying the team's.
- **The nightly workflow's token** can read the code and write issues. It is the only workflow with a right to write beyond the owner's-yes status (R059).

## Addition (2026-12-19, R082): an edited comment gives no yes

An edited comment on a pull request counted as its current text (R059). GitHub lets any account with write access edit anyone's comment there, and the author stays the same ([roles](https://docs.github.com/en/organizations/managing-user-access-to-your-organizations-repositories/managing-repository-roles/repository-roles-for-an-organization)). So the agent's account could write `yes 0163` into a comment of the owner's that said something else. The hook blocks that only in the agent's own session (R079). The owner was asked whether an edited comment should stop counting, so that they post a new one, and said "yes to al".

- **The rule:** a comment whose `updated_at` differs from its `created_at` gives no yes, whoever edited it and whatever it says. So does one that is hidden, or whose times the API leaves out. A new comment with the same words counts.
- **It can still take a yes back,** from its last edit, as before: the stricter side. A stop whose times the API leaves out counts as later than the yes.
- **A number written into an edited yes is none the owner agreed to,** so it can't turn a later "stop, see 0171" into a stop for 0171 alone. The same for a yes posted after the stop (R085): `yes 0163`, then "stop, see 0171", then `yes 0171` approves 0171 alone.
- **The question too** (our pick; it was: last edited before the yes). A comment that asks, or names what is asked, counts only if it was never edited. An edit a moment before the yes would carry it to names the owner hadn't read. The agent writes a new comment instead of editing; a yes that names everything itself needs no question.
- **What the owner sees:** the status reads "your comment was edited, so it doesn't count: post a new one: yes 0163", and the workflow's log says who could have edited it. It says so only when the comment would have been a yes otherwise, also for a yes posted after a stop; when the stop came later, or the yes has a condition, the status and the log say what they said before.
- **What else moves `updated_at`.** GitHub's documentation calls it the time of the last update and doesn't say what counts as one ([REST](https://docs.github.com/en/rest/issues/comments), [GraphQL](https://docs.github.com/en/graphql/reference/issues)). Measured on 19 Dec 2026 on public repositories, where GraphQL's `lastEditedAt` says whether a comment was really edited:
  - **a reaction doesn't:** 96 unedited comments with reactions, none moved;
  - **hiding (minimising) does:** 104 unedited hidden comments, all moved. So a hidden yes doesn't count, and the status then says "your comment was hidden or edited". Counting it would need a second API and would save one comment in a rare case. Hiding starts no run of the workflow, so a status that is already there stays until the next one;
  - **pinning** is offered for comments on issues and wasn't measured. If it moves the time, a pinned yes doesn't count and the owner posts a new one.
- **What it can't catch:**
  - an edit within the same second the comment was posted: both times are in whole seconds;
  - a stop of the owner's that another account with write access deletes, or edits into something else;
  - anything written with the owner's own login.

## Addition (2026-12-20, R086): `make merge`, where GitHub's checks don't run

The owner won't pay for GitHub. On a private repository of a free account whose Actions are blocked, every run fails at once with a red mark, and branch protection isn't offered. So nothing checked a pull request before it was merged: not the tests, not `ci.py`, not the owner's yes. This is the way to merge there. It works only where `identities.github_checks` is false in the profile (section 02). Everywhere else moment 6 stands as it is, and `make merge` refuses and points to the pull request's page.

**One command:** `git switch main && git pull --ff-only && make merge PR=12` (`tools/guard/wrappers/owner_merge.py`). In order:

1. **Who and where.** It tells a coding agent by `make db-reset`'s test: the variables agents set, and the programs that started it. Anything that isn't a terminal counts as one. It refuses an agent where only the owner merges; where agents merge, see below. `gh` must be signed in as the owner (in an agent's run, or as the agent's own account). The folder must be on `main`, at the commit GitHub's `main` is at, with nothing changed in `tools/`, `.rekha/`, `.github/` or the Makefile: what judges is `main`'s.
2. **The pull request** must be open, no draft, into `main`, from this repository (never a fork: its code would run here), without conflicts, and hold `main`'s newest commit. So what is checked is what `main` becomes.
3. **`main`'s guard reads it first.** `main`'s `ci.py` (decisions against guard files, deleted and skipped tests, migrations, and the rest) and `main`'s `pr_shape.py` run before any of the pull request's code does. This is the principle of `approvals.yml` (R059): a pull request never brings its own judge.
4. **Then the checks,** on that exact commit: `make setup` (locked versions only), `make verify-full`, and from Medium up the audit of the packages. `verify.yml` runs `verify` and `e2e`; this adds the slow tests. The result is each command's exit code, read by `main`'s script; what it printed is shown. Exit code 0 alone isn't a pass for the checks: their own last line, and a line for each step that both `main`'s `verify_steps.toml` and the pull request's have, must be there too. A file that makes a tool end at once is caught by that. The stack lists the steps (`[[merge.step]]` in `stack.toml`). Most of `make verify-full`'s time is the guard's own tests (about 12 of 13 minutes), so they are left out of a change that can't alter their result; see below.
5. **The owner's yes** (not in an agent's run, which step 3 has already sorted). It shows the title, what passed, each decision the pull request adds with what it covers and the owner's words it quotes, and every file it changes that isn't plainly the product's own code, its tests or its docs (`[merge] ordinary` in `stack.toml`), new files first. The list says what needn't be named, so a file nobody thought of is always named; so are Rekha's own files, hidden files, links, submodules and settings of the test runs, wherever they lie. Text from the pull request stands behind a bar, wrapped to the terminal's width, with every kind of space made a plain one and control or invisible characters shown as their number, so it can't pass for the command's own. The typed `yes`, and nothing else, is the approval that `rekha/approvals` takes from a comment elsewhere.
6. **The merge.** GitHub is asked again; if the pull request or `main` moved, it stops. It merges that commit and no other (`--match-head-commit`).

**When the guard's own tests are left out.** `main`'s script decides it, from the git diff between `main` and that exact commit and from `main`'s own list in `stack.toml` (`[merge.step.light]`), never from the pull request's `verify.py`. They are left out only when every path that changed, old name and new, is plainly the product's own (the list of step 5, with the app's settings and `architecture/layers.toml`). The list says what may change, so a path nobody thought of runs them: the guard and its settings, anything else in `tools/` or `.rekha/`, the Makefile, `pyproject.toml`, the lockfiles, the Python version, a `conftest.py`, a `package.json`, a `ruff.toml` in any folder. So does a diff that is empty or can't be read. Checked by running them in a rendered repo with those folders deleted, with every file they opened recorded: they read none of them. Everything else runs as in `make verify-full`, the guard's planted violations too, and the owner reads "the guard's own tests: skipped, this change doesn't touch the guard", while it runs and above the question. `make verify-full` itself, CI and the nightly run always run them.

**Anything that fails, can't be read or isn't a yes merges nothing,** and says what to do next. A refusal the agent must solve comes with the line to paste to it.

**Nothing stays behind.** The checks run in a throwaway copy with its own database, ports and Docker project. All of it goes at the end, also after a failure or Ctrl-C (a second Ctrl-C doesn't cut the clearing up short). The programs a step starts are noted each second, and at its end those that carry the copy's name in their variables are looked up, so one that moved to a session of its own goes too. What couldn't be removed is said, with its folder. What an outright kill leaves is cleared by the next run. The end of the last output stays in `.rekha/logs/merge-<n>.log`. The copy is a clone that borrows the folder's git objects, not a git worktree: `make setup` installs git hooks, and a worktree shares them with the owner's folder.

**Who may run it follows C2** (the owner, asked to paste it each time: "why me? automated?"; before that answer it was the owner alone, whatever C2 said).

- **C2 = person:** the owner, in their terminal. The hook refuses `make merge`, its script and the raw merges, in each spelling it can read; so do the settings' deny rules, `merge.py` and the script. That includes a detached terminal (`screen`, `tmux`, `at`) told to run it, and `git bisect run` or `git rebase --exec`. In text it can't parse (a here-document) it looks for `make … merge` as a command on one line, so prose with both words passes, and reading or linting the script passes.
- **C2 = agent or agent-low-risk:** an agent may run `make merge PR=<n>` too, in that plain spelling and no other. `main`'s guard and `main`'s script do for it all they do for the owner, on the exact commit. It is asked nothing, with or without a terminal. The raw ways stay refused at every C2.

**What an agent's run merges.** Step 5 sorts every changed file for the owner; for an agent the same sorting decides, right after step 3, before the long checks:

| What the pull request holds | agent | agent-low-risk |
|---|---|---|
| Only the product's own code, tests, docs, pictures and fonts; a new module's own line in `architecture/layers.toml` and the settings' app list, and its `AGENTS.md` and `CLAUDE.md` as the scaffold writes them; the `- Entry points:` line of a rule in `docs/rules.md` (`main`'s `guard/registers.py` reads both versions: nothing else may differ); newer versions of packages already there, and the lockfiles | merges, no question | merges, no question |
| A decision it adds, with the files that decision names, or whose wrapper it names (`prompt_live.py` for the live prompts) | merges on the owner's plain yes in chat | the owner's terminal |
| Any other file, with no decision that names it | the owner's terminal, or a decision and a yes | the owner's terminal |
| The guard's own files (R-GUARDS' list) | the owner's terminal, as CODEOWNERS holds them for the owner elsewhere (R056) | the owner's terminal |

- **What agents follow as instructions is never plain.** An `AGENTS.md`, `CLAUDE.md` (and their `.local` forms), `GEMINI.md`, `SKILL.md` or a file in a `.claude`, `.cursor` or `.agents` folder, in any folder and letter case: one line there steers every later session. It is the third row of the table.
- **`docs/rules.md` is plain for its ways in only.** Any other line there can free a route from a never (`- Not applicable:`), let a pending never rest (`none apply yet`) or reword a rule. The rest of `docs/` is plain.
- **A file of a kind Rekha doesn't know** (a video, a design file) waits too, but the owner is told just that. Only a file that a tool runs or reads its settings from comes with the warning that it can hide a mistake.
- **A lockfile takes packages from no new place.** Its hashes prove nothing about a place: the pull request wrote both. `main`'s `ci.py` compares every index, file host, git repository and folder in `uv.lock` and `pnpm-lock.yaml` with those the base branch's uses, and refuses a new one unless a decision the pull request adds names it. That is before `make setup` installs anything, and the same check runs where GitHub's checks do. It doesn't see another project's file on the same host.
- **The yes in chat** is the one `merge.py` takes elsewhere, no looser (R056, R078). The command names it: `make merge PR=12 DECISIONS=0012 COMMIT=<sha>`, as the first run prints it. The hook reads those decisions from that commit and looks in the session for the owner's plain yes to a question that names what each one covers; then the script checks that they are all the decisions this pull request adds, at the commit it checks. Written by hand into `MAKEFLAGS` or the environment they count for nothing. No comment on GitHub is asked for at High (R061): the hook sees the typed words themselves.
- **`agent-low-risk`** has no definition of "low" elsewhere but CODEOWNERS': there the decisions stay the owner's to review. So here too.
- **The reviews** the task skill asks for before a merge hold here too. Enforced: the pull request's Reviews section must be filled (`pr_shape.py`), and a new migration needs `migration-reviewer: PASS` there. Only instructed: that a reviewer really ran, and that its findings were fixed. It is the same where GitHub's checks run.
- **When it stops,** the owner reads three plain lines (which pull request, what it changes, the risk) and one command to paste. The agent passes them on as printed.

**Changing who merges.** No command of its own. The owner says it to the agent, which changes `answers.C2` in the profile, renders, brings `docs/rules.md`'s `R-MERGE` in line and opens a pull request with a decision that quotes them. It changes guard files, so the owner lets it in from their terminal, either way. To more control, the agent stops merging from the moment the owner says so; the guard enforces it once that pull request is in. To less, the agent asks for a plain yes first, and the guard refuses its merges until then.

The hook also refuses an agent's change to the repository's Actions settings, at every C2.

**The yes covers the same as elsewhere.** The hook's own asking (R-ASK, R-GUARDS) and the decision files don't change.

**What it can't protect from:**

- **The pull request's code runs on the owner's computer, as the owner,** with the same trust as `make dev` on that branch. It can read their files and use what their login can. It gets no token and no signed-in `gh`, by name; code that goes looking can find the owner's.
- **A pull request written to deceive can still show "passed".** Its tests, its Makefile and its tools produce the exit codes. What `main`'s guard found before any of it ran can't be changed by it, and at Medium and High a change to those files needs a decision; at Low it is only named. Code that rewrites programs or the repo's folder on the owner's computer while it runs isn't stopped either.
- **A program that gets away.** One written to leave its parent, its session and its variables behind at once isn't found, so it can outlive its step, and any program of the owner's account can write to their terminal. At the question, close the window if anything on it looks odd, and read the pull request's page.
- **Where an agent merges, nobody reads along.** A pull request whose product code or tests lie about what they do goes in if its checks say "passed"; only the agent's reviews could see it, and nothing can prove they ran. So whatever may decide how the checks work is never merged by itself. An agent that is talked into a change by text it read can merge that change, inside the product's own code.
- **An agent can open a terminal of its own.** The refusal of agents is a fence, not a wall: in a terminal started outside the agent's program, with nothing above it that says so, the script can't tell who types the yes. The hook stops the spellings it can read; text typed into a terminal it opened earlier, or a script it wrote, it can't. A second account for the agent, which `gh` isn't signed in to as the owner, is what closes this where a person merges: `make merge` refuses any other login.
- **The owner can be talked past it.** GitHub's own merge button works, and nothing there stops it.
- **Two merges in the same second.** GitHub is asked right before the merge; it has no way to say "only if `main` is still here".
- **One account** loses more: section 07's addition of this date.

**The repository itself is the owner's, in every mode** (under R-GIT, so also where GitHub's checks run and whoever merges). The hook refuses an agent's `gh repo delete`, `archive`, `unarchive`, `rename` and `edit --visibility`, a transfer, every write through `gh api` to the repository's own address (`repos/<owner>/<name>`: delete, rename, archive, publish), the same through GraphQL, and a gh alias for `gh repo`. The message says the owner does it by hand on GitHub's Settings page. Reading stays open. Like the rest of the hook it reads commands, not programs the agent wrote.

**Red marks.** The workflows stay rendered, so that going back needs no new files. The owner switches Actions off for the repository with one free call, `gh api --method PUT repos/<owner>/<name>/actions/permissions -F enabled=false` ([REST](https://docs.github.com/en/rest/actions/permissions)), and back on with `enabled=true`. `tools/guard/README.md` has the way back.

**Renovate's pull requests** that merge by themselves elsewhere (R058) wait for a check that never comes. They go in with `make merge`, run by whoever merges the others: with no question where agents merge, since only versions move. When one is behind `main`, the owner ticks the rebase box in its description and Renovate makes a new commit: an agent's merge of `main` into that branch would end the standing yes for Renovate's own pull requests (R-GUARDS).

**Switching an existing repository to this mode.** The owner runs `rekha identities` with `--no-github-checks` and then `rekha render` (the exact commands are in `tools/guard/README.md`). That one change goes into `main` with GitHub's own merge button, and `make merge` can't check it: until it is on `main`, `main` says that GitHub's checks run.

`protect.py --apply` refuses there: a required check that never runs would block every merge.

## Addition (2026-12-21, R033, R041, R046, R050): a rule's life, and what plan 08 changed in the rules

Recorded with plan 08 T14; built in plan 08 T1, T3, T9 and T11 (pull requests #12 to #14, #21).

- **R-MAP's text** is now "AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists." `doc-fresh` has three kinds: `agents` (as before), `render-fresh` (section 02's addition of this date) and `references`: in the active documents (every `AGENTS.md`, `docs/facts.md`, `docs/rules.md`, `docs/spec/`, `docs/plans/active/`, and the repo's own skills and agents), every rule id must be in `tools/checks/rules.json`, every decision id must have its file, and every link to an anchor of `docs/facts.md` or `docs/rules.md` must exist. History (`docs/decisions/`, `docs/plans/done/`, `docs/handoffs/`, `docs/research/`) is never read. The decisions check (`tools/decision.py check`) and the plans check (`tools/plan.py check`) report under R-MAP too.
- **R-RULES' text** is now "Every behaviour rule in `docs/rules.md` has its table test once what it applies to is built; at High, also a test through each real way in, for the blocked case, the allowed case and the boundary".
- **R-LOCK** now covers container images: "Installs are locked and container images pinned by digest". A Compose image without a digest fails, in every YAML or JSON spelling; an image built here passes only with `pull_policy: build` (R048).

**A rule's life,** a new part.

- **Three states.** *Pending*: what the rule applies to isn't written yet (a module's table test, a model); `docs/rules.md` says `- Planted violation: pending (<what it waits for>)`, and `health` lists it every time. *Active*: it has its check and its planted proof. *Prose only*: no check can keep it; the reviewers read it on every change.
- **One home.** A rule's state lives in the profile: an `activated` row (`rule`, `target`, `decision`) in `.rekha/profile.json`. `make rules` rebuilds every derived view from it (`tools/checks/rules.json`, the anchors in `docs/rules.md`, the facts file's Never block), and a re-render gives the same state.
- **The one operation.** `make rule-activate RULE=<id> TARGET=<target> [DECISION=<id>]`, all or nothing, and it finishes after a crash. Its decision names the rule, the target and `.rekha/profile.json`, all three (`require_all`). A never the owner gave in the interview, unchanged since, cites 0001 and needs no new yes (R071). The same command activates a default rule (R-APPEND, R-TENANT) once its model exists.
- **What forces it.** A rule that waits for a model fails once the model is written. A behaviour rule fails once its module has a way in (a route, a job, a later action, an event handler, a management command), until it is activated or its entry says it was looked at and applies to none: `- Entry points: none apply yet (checked: …)`.
- **Why it can't go back.** A branch whose profile drops an active rule's `activated` row fails, compared with where the branch left `main`. Retiring a rule takes a new decision that retires or replaces it; the decision that activated it can't be used again.

**Every check must prove itself** gains, at High: an active behaviour rule's `docs/rules.md` entry has an `- Entry points:` line, and every way in of its module is on it or on `- Not applicable:` with a reason. Each entry point has a wiring test for each case, `blocked`, `allowed` and `boundary` (`retried` may be added), marked `@harness.wired(rule, entry=…, case=…)`. The test must really go through that way in, in its own body, and pytest must run it: a test that only carries the name, is skipped in any spelling, or never asserts covers nothing. `- Boundary: none (<reason>)` lifts the boundary case. A new way in on an active rule's module fails until it has its cases or a `Not applicable` line. At Medium the gap is listed by `health` (`rules.wiring-gap`), never failed (R046); Low is unchanged.

**The gateway file is file-level.** For a rule that guards an outside effect, `add-check` adds a second never with `banned-api`: "never call the SMS adapter outside `backend/modules/<module>/gateway.py`". `banned-api` allows paths, not functions, so it proves the adapter is used in that one file, not that every call goes through one function. Function-level gateways are v0.1.

**A replaced decision is not a grant.** A decision's status is derived, never written: a newer decision's `- Supersedes:` line replaces it, and a merged decision can't be changed. The hook, every wrapper (`merge`, `prompt_live`, `add_dep`, `accept_edit`), CI and `exceptions.py` refuse a replaced decision, and read the decisions on `origin/main` and the local `main` too, so a branch cut before the replacement merged can't use the old yes. If git can't read them, they refuse.
