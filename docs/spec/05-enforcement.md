# 05 · Enforcement

Prose advises; checks decide. Rekha keeps few hard stops and many tests: a capable agent works best when it is told what must hold, is free in how it gets there, and has to show that it holds (R101 to R106).

- **Checks and tests in `make verify`** keep almost every rule. They run on the finished change, wherever it came from.
- **The guard** stops only what can't be undone, before it happens.
- **The database** refuses some things itself: triggers, and a scoped query manager.
- **GitHub** is the wall: branch protection with the checks required. On a free private repo it can't be switched on; there `make merge` runs the same checks before it merges.

## When checks run

| Moment | Mechanism | What it's for |
|---|---|---|
| 1. Before a command or an edit | The guard, `.claude/guard/guard.py` | Things that can't be undone |
| 4. Commit | pre-commit hook, on the staged files | Format, lint, rule checks, secret scan, generated files |
| 5. Push | pre-push hook: an agent's push to `main` is refused, then `make verify-fast` | Where the guard doesn't run (below); the changed areas, under a minute |
| 6. Pull request | CI: `make verify`, `make e2e`, the audit; or `make merge` where GitHub's checks don't run | The whole change, as `main` would be with it |
| 7. Nightly | `make verify-full`, the audit; health on Mondays (section 10) | What changed around the code |
| 8. Always | Database triggers, the scoped query manager | Rules the database keeps |
| 9. Review | One fresh reviewer (section 09), the owner | Judgment |

The numbers are those `core/rules.toml` uses. Moments 2 and 3 (a formatter after each edit, a stop hook at the end of a turn) are gone: the stop hook cost more time than it saved, and one full check at the end does the same (R101).

## The guard

One Python file, standard library only, beside its settings (`guard.json`) and switched on in `.claude/settings.json`, and for Codex, Cursor, Gemini CLI and Antigravity in a file of their own (section 06). It is one of Rekha's owned files and holds no approval: what it refuses, the owner does in their own terminal.

**It refuses:**
- reading, printing or copying a secrets file (`.env`, private keys, a CLI's stored login), but not naming one, or an example file;
- pushing to `main`, force-pushing over it, and pushing every branch at once;
- merging a pull request, by `gh` or `make merge`, when the owner merges (C2), here or on `main`: a branch can't give agents that right;
- deleting a GitHub repository or what protects it;
- deleting a database that isn't a test database, a Docker volume, the project, its history, or files outside this work;
- a command that acts on the live system (in an app that existed, its owner may let agents look something up in a Postgres database on Railway: then `railway run psql -c` with a query that can be read there goes through, when `PGOPTIONS` in front of it makes the session read-only; a script, a file or another connection never does), and a command the owner named in a "never without me" (`owner_commands`);
- changing the guard or its settings.

**Everything else runs.** A command it can't read runs too, unless its text plainly asks for one of the things above. In the large-app test the older guard refused about 1 command in 20, and every one of them was harmless (`docs/research/large-app.md`).

**It is not a wall** against someone who wants past it: a script an agent writes and then runs isn't read. The wall is branch protection, and keeping production keys off the computer agents work on (section 07).

**It fails open for its own faults and says so:** a crash lets the call through with a note. Settings it can't read (`guard.json` with the marks of a half-finished merge in it) are no crash: what it stops in every project still holds, no agent merges, and the note says that the project's own stops are unknown. `make health` sends it planted calls with the same `python3` Claude Code uses, so a guard that is silently off is found.

**Other programs need trust first.** Codex, Cursor, Gemini CLI and Antigravity ignore a repo's hooks until the person trusts the folder, and Codex the guard too. `make setup` says so, and `make health` what the guard can't do in the ones it finds on this computer.

**It doesn't run everywhere (R108).** Claude Code runs a repo's hooks, and its `deny` rules, on a computer and in a cloud session of one repository. A cloud thread of a project, and a cloud session with several repositories, run neither, by design. So:

- the two steps that change `main` ask the guard again themselves, whatever started them: a push, and `make merge` (`tools/ask_guard.py`). For a push it is a hook of its own, `.git/hooks/pre-push.legacy`, which gets every branch, forced pushes and deletions too: pre-commit runs none of its hooks for some of those. A person in their own terminal is never stopped, and neither is the first push of a new branch;
- `python3 .claude/guard/guard.py --here` says whether it runs in this session: the guard refuses that very call, so an answer from the file means it is off. `make setup` and `make health` say so in a cloud session;
- the page says that what the facts keep for the owner is the owner's with or without a guard;
- the rest has nothing to protect there: `.env` isn't in the clone, the database is the session's own, and real keys don't belong in a cloud environment (section 07).

What is left open: a merge through GitHub's own commands isn't asked about, and an owner's "never run this without me" is only words there. Branch protection is what holds.

## The verify ladder

| Command | Runs | Used by |
|---|---|---|
| `make verify-fast` | Changed files: format, lint, types, rule checks; tests of changed modules | Pre-push; the quick look while building |
| `make verify` | Everything but the browser tests and the slow tests: format, lint, types, `makemigrations --check`, generated files fresh, rule checks, all unit, rule and architecture tests | Once, at the end of a change; CI |
| `make verify-full` | `verify`, the browser tests and the slow tests, the tests split over parallel databases | Nightly |

`make e2e` runs the browser tests alone, and `make e2e ONLY=<file>` only the ones named. `make e2e SCREENS=orders,order` runs the rule specs of those screens only: a screen's links, its accessibility and who may open it (R130; in an app of 331 screens that is a minute, not 21). Both can be given at once. `AGENTS.md` says when, since `make verify` opens no browser. **They keep up with a large app** (R118): the specs of a flow run one at a time, since they share the demo logins; then the rule specs, which only open pages, run several at once, with a test for each screen and role, on the built frontend. A role signs in once for all of them. When a flow fails, the rule specs wait for it, and the run says how to run them alone. The steps are data (`tools/verify_steps.toml`). **One run names everything the quick steps find** (R121): a step that fails stops only the tests after it. **The quick steps run side by side** (R130), as many at once as the machine's cores and memory carry, and each one's output is printed whole, in the same order every time; then the tests, the back end's split over parallel databases. So `make verify` takes 199 seconds in an app of 100 features, where it took 616 (`docs/research/growth.md`). While building, an agent runs only the tests of what it touches. `make health` tracks each level's time. With both, the flows run first, and the screenshots and traces of both runs are kept.

**Two runs at once in one folder don't disturb each other.** Planted examples are written into a copy, never the working tree. Each test run takes the first database name no other run holds. The browser tests have a database and servers of their own, so nothing they make up shows in `make dev`, and a second run waits for the first.

## What is at stake

Nobody picks a level. `core/stakes.toml` works out from the answers what a mistake could hurt:

| At stake | When |
|---|---|
| Real people's data | B2 names any sensitive data |
| Money | B2 names payments |
| Health or children's data | B2 names it |
| Modules where a mistake is costly | H1 names them |

Every repo has every rule below. When anything is at stake, four things get stricter:

| | Every repo | When something is at stake |
|---|---|---|
| A behaviour rule's tests | Its table test | Also a test through each way in: blocked, allowed, boundary |
| New package releases wait | 3 days | 7 days |
| Building packages from source | Allowed | Refused |
| Code scan and audit | ruff's security rules; an audit on each change | Also Semgrep, and the audit each night |

`docs/facts.md` says what is at stake and what that adds. When the code starts to hold something the answers don't mention, `make health` proposes it (`rules.stakes`); the owner decides. `make new-module CRITICAL=1` puts a module on the list.

## The default rules and their checks

*Warns* means it is printed and never fails: house style, not safety. The Node pack keeps the same rules with tools of its own (section 04). **Capability** is the stack-neutral id each pack implements (section 06).

| Id | Rule | Capability | Check (Django + React pack) |
|---|---|---|---|
| R-SECRETS | Never read `.env` files or print secrets | `deny-read`, `secret-scan` | The guard; gitleaks over what git would commit |
| R-GIT | No force-push, no `--no-verify`, no commits to main | `git-guard` | The guard; the pre-push hook, for any push to `main`; branch protection |
| R-TESTS | Never skip or delete a test to get green | `test-integrity` | Compared with `main`: a new skip, xfail, only or todo fails; a deleted test file is named for the owner |
| R-GEN | Never edit generated files | `generated-path` | A generated file changes only together with what it is made from; the drift steps rebuild it. `make api` writes the client, the menus and the route tree, whatever a merge left in them |
| R-MIGR *(if DB)* | Never edit a committed migration | `immutable-path` | A migration that is on `main` never changes; a merged decision doesn't either |
| R-LAYERS | Modules import only lower modules' public API | `boundary` | import-linter and eslint-plugin-boundaries, both built from `architecture/layers.toml`, and a test that both match it |
| R-CLOCK *(warns)* | Read time only through `core`, or as an argument in pure logic | `banned-api` | |
| R-ENV *(warns)* | Read environment variables only in the config file | `banned-api` | |
| R-LOGS *(warns)* | Logged errors carry the stack trace | `log-shape` | |
| R-PII *(if B2)* | No personal data in logs, fixtures or prompts | `pii-guard` | A redacting log filter; a scan of logs, fixtures and prompts |
| R-AI *(if B4)* | Only the AI module calls providers; a prompt goes live only after a passing eval run at live settings | `boundary`, `ai-gate` | `live.toml` names each live prompt, its settings, the models' prices and the day's limit; the check wants a passing eval record for exactly those and for the prompt, answer shape and cases as they are, and one more for a backup model |
| R-TENANT *(if E3)* | Every query is scoped to one organisation | `scoped-data` | The default manager raises on unscoped queries; a table may not change what `objects` gives, since Django saves and follows links through it (R121); a cross-organisation leak test. While the app answers somebody who is signed in, no other organisation opens, whichever helper the code goes through (what a cache keeps isn't held: its key needs the organisation); a route that is meant to read across says `across`, and its decision names it (`reads across organisations: `<operation id>``), which a test of the running app checks too (R137) |
| R-APPEND *(if B5)* | Named records are never changed or deleted | `immutable-record` | Postgres triggers, with tests that try to break them |
| R-STAGE *(if pilot)* | No new feature switches or "off by default" without the owner | `banned-api` | |
| R-ASK | Ask-first items wait for the owner | `ask-gate` | Below |
| R-NAV *(if UI)* | Every screen is in the screen map, and the reverse, and people can reach it; an old address leads to one screen that can open it; a link in a row leads to a page that shows what the row names; one canonical page per entity; every role has a home screen | `nav-map` | |
| R-LINKS *(if UI, warns)* | Links only through `links.ts` and typed routes | `banned-api` | |
| R-ROLES *(if UI)* | Each role sees exactly its menus and tabs, and the server agrees | `nav-map` | A menu snapshot per role; every API operation tested as each role, by the auth that really guards it. An API address opens to people who aren't signed in only by a decision of the owner's that names it (`open to anyone: `) |
| R-A11Y *(if UI)* | No serious accessibility failures | `a11y` | axe on every screen as each role; a keyboard-only run of the first flow |
| R-TOKENS *(if UI, warns)* | Styles only from the design tokens and shared components | `design-tokens` | |
| R-STATES *(if UI, warns)* | Every screen handles loading, empty and error | `ui-states` | |
| R-PURE *(if H1)* | Critical rules live only in pure `logic` files | `banned-api` | Import bans in the modules H1 named |
| R-RULES | Every behaviour rule has its tests | `rule-test` | "A rule's life", below |
| R-COOLDOWN | New releases wait before install | `dep-cooldown` | uv `exclude-newer`, pnpm `minimumReleaseAge`, Renovate; a package that `main` doesn't have and that is younger than 90 days fails the audit, since invented names are how bad packages get in |
| R-LOCK | Installs are locked; images pinned by digest, in Compose files and Dockerfiles; build code runs only when allowed | `dep-lock` | |
| R-CVE | Known vulnerabilities are triaged | `dep-audit` | OSV-Scanner over both lockfiles |
| R-SAST | Common AI-written flaws are caught | `sast` | ruff's security rules; Semgrep |
| R-PR | Pull requests have every section filled | `pr-shape` | Section 08's four |
| R-TODO *(warns)* | Every TODO has a task id or a date | `banned-api` | |
| R-MAP | AGENTS.md stays short and true; docs, decisions and plans keep their shape, and every id they cite exists | `doc-fresh` | |
| R-NEVER-n | Each "never" from the interview | From the menu below | |

## Ask first

`docs/facts.md` lists what waits for the owner, the same in every repo:

- a change that alters or deletes data already stored (adding a table, a column, an index or a protection needs no question);
- new spending, or a new outside service that gets people's data;
- messages to real people, and their wording;
- a change to a setup answer (`rekha change`, section 02).

An owner's "never do X without me" joins the list. Merging (when the owner merges), the live system and deleting a database are the owner's own.

**What a file can show, the check keeps.** A new migration that can change or delete stored data, or a change to a path the owner named, fails `make verify` until a decision in the same change quotes the owner and names the file. `make new-migration DRY=1` says beforehand which it is. `tools/checks/stored_data.py` decides, reading the file and never running it. New tables, columns, indexes, protections and names ask nothing, and neither does a changed column whose values stay as they are (new choices, a longer text, a unique rule). Removing a column, a table or a protection, turning a column into another kind, shortening one, and any code ask; so does a file it can't read. SQL that stands in the file is read statement by statement, as in a `.sql` migration: a trigger, a lock timeout or an index asks nothing, an `UPDATE` does, and so does SQL that the file takes from elsewhere (R139). A trigger, or a function that a trigger uses, asks when it is made to do something else than in the migrations on `main`: what it refuses may be less (R140). In an app that already existed, a migration step that the owner named as harmless is held to what it did on `main`: a change to it, a migration that makes its function do something else or makes its trigger again, and another step under its name wait too, and so does a step that the same change names as harmless (R142). Four losses it can't see: what such a step takes from another file, a helper that such a function calls may hold less than before, a migration file that the tool runs again after each edit isn't a new one, and a unique index goes unseen when its name doesn't say that it is one. Those are for the review.

**What no file shows, the page keeps:** the agent asks in the session and waits. There are no approval commands, no grants and no wrappers. A decision that a newer one replaced is no yes.

## From a "never" to a check

Each "never" maps to one capability from a fixed menu, with parameters stored in the profile. The render writes the check and its planted violation from those parameters, so Rekha's own tests (section 11, layers 1–2) cover every kind.

| Kind of "never" | Capability | Parameters | Example |
|---|---|---|---|
| Never call or use X outside Y | `banned-api` (how a pattern is read: below) | pattern; allowed paths | "Never call the payment provider outside `payments`" |
| Never import across a line | `boundary` | from; to | "The reporting module never imports billing internals" |
| Never change or delete a record | `immutable-record` | table | "Signed agreements never change" |
| Never edit certain files | `immutable-path`, `generated-path` | glob | "Never edit the signed templates" |
| Never show one organisation's data to another | `scoped-data` | models | |
| Never log or send personal data | `pii-guard` | patterns, places | "Never put phone numbers in logs" |
| Never do X without the owner | `ask-gate` (paths); the guard (commands) | commands; paths | "Never change the pricing config without me" |
| A behaviour rule ("never send a reminder after 9 pm") | `rule-test` | module; the rule's id | A row in `docs/rules.md` and a table test in that module's `logic.py`. Until the test is written, R-RULES reports it as "rule without a test" |

**No kind fits:** the rule goes in as "prose only" with a reason, listed in `docs/rules.md`. `health` lists it every time.

## How a never's pattern is read (R080)

How the pattern of an owner's never is read (`tools/checks/never_patterns.py`; Rekha's own rules keep their kinds). Quotes round it, `()`, `.*` and `\.` are taken off first. When it can be two things, both are looked for.

| Pattern | Found in |
|---|---|
| A web address: `graph.example.com`, `*.example.com`, `https://api.example.com/v1`, `10.0.0.5`, `pay.internal:8443` | Every string the code could build a call from: plain, f-string or template, joined with `+`, `join`, `format` or `%`, through a name set once in the same file; settings too. Subdomains count, letter case doesn't, and in a path a version (`/v1`) stands for every version and a blank (`{id}`, `:id`, `PHONE_ID`, `*`, a number) for whatever fills it. In Python also where it is borrowed from the allowed place: a constant, a setting or an HTTP client (`httpx.Client(base_url=…)`) imported from a file there, also through other files. A link to it counts; the page's own text, comments and docstrings don't. Looked for in the backend **and** the frontend, wherever it is allowed |
| A name: `paysdk`, `requests.post`, `send_receipt`, `PayClient`, `objects.raw` | Imports (any letter case, aliases, `import_module`), calls, and methods on what was imported or made in the same file |
| A package no Python name can be: `pay-client`, `@pay/client` | Frontend imports |
| A setting: `PAY_API_KEY` | That name or that whole string, outside `backend/config/` and the frontend's config file, where a variable becomes a setting (R-ENV) |
| Words: `guaranteed results` | Strings and the page's text, letter case and line breaks ignored |
| Anything else | That exact text, comments aside |

**The proof is written apart from the check.** `tools/checks/never_examples.py` writes the planted examples from what the pattern means: HTTP calls for an address (written out, with a part filled in at run time, joined from pieces, kept in a setting), an import for a package, a call for a function, code that reads a setting. It may not use the check's reading of the pattern, and each example must be caught. The other kinds prove every parameter, not only the first: `pii-guard` each pattern and kind, `scoped-data` each model, and a path that is a folder a file inside it.

**`pii-guard` reads words as code names.** "Patient names" is `patient_name`, `patient.name` and the fields that hold a person's name. A bare `name`, or the name of a thing (`file_name`, `task.name`), isn't taken for a person's: `names` alone is looked for with a person before it (`member.name`, `patient_name`). Words that say which detail (`patient names`) aren't looked for as words, so a prompt may say "never write patient names"; words that are the secret itself (`Secret Shopper`) are.

**What this doesn't catch**, so a never isn't more than it is:
- an address that isn't in the code: read from an environment variable or the database, or put together at run time from pieces the file doesn't spell out or from a name it sets twice or adds to (`+=`), from pieces kept in a dictionary or in two files; in the frontend, a constant taken from an allowed file there;
- a client the allowed module hands over from a function, or an SDK's client it keeps, then used elsewhere: the module's `api.py` must not hand one out;
- the same service under another address, its IP number, or an SDK the never doesn't name: an address and a package are two nevers, one for each;
- an object whose class the file doesn't show, when only the class is named, and a class made in the frontend then used through another name;
- files that aren't Python, TypeScript or JavaScript (a shell script, a workflow), files outside `backend/` and `frontend/`, and migrations, which no rule check reads.

The playback says the likely ones to the owner (section 03).

## In an app that exists (R128)

`sh .rekha/check` looks at what the branch changes, compared with where it left the main branch. So a violation that was there before is never reported, in a file that moved either, and there is no list of old ones to keep up to date. `rekha health` names old secrets, and the setup's pull request lists what is wrong today.

| Rule | It refuses |
|---|---|
| R-SECRETS | a key whose shape is known, a password inside an address, a filled-in `.env`. A plain password it can't tell, and the facts page says so |
| R-TESTS | a test switched off, in the way of its language (Python, JavaScript and TypeScript, Go, Ruby, Java and Kotlin, C#, PHP, Rust, Swift, Elixir, Dart). One that depends on where it runs (`skipif`, `if testing.Short()`) is fine; a deleted test file is named and fails nothing |
| R-MIGR | a change to a migration that is on the main branch |
| R-ASK | a migration that may change or delete stored data, without a decision that quotes the owner and names the file. Read: Django, Alembic, SQL, and JavaScript or TypeScript (Knex, Sequelize, TypeORM). One in another language always asks; a way back (`.down.sql`, `-- +goose Down`) never does |
| R-NEVER-n | what its check says: a name used outside its places (any language, settings files too, an import under another name too; tests may name it), a file that never changes, a file that needs a yes, a command the guard refuses, or a test that carries the rule's id |

**The owner's yes** opens a key, a skip, a migration, a name outside its places and a file that waits for it, and never a file that is frozen: a decision in the same change that quotes them and names the file. A never keeps its number for good, so a test that names it never vouches for another one.

`sh .rekha/check prove` plants one violation of each and must catch it, so a rule that can't fire shows at setup and not later. A never that no check fits says so on the facts page and to the owner.

## A rule's life

- **Pending:** what the rule applies to isn't written yet. `docs/rules.md` says what it waits for, and `make health` lists it.
- **Active:** it has its check and its planted proof.
- **Prose only:** no check can keep it; `make health` lists it every time.

**One home.** The state lives in the profile (`activated`). `make rules` rebuilds every view of it: `tools/checks/rules.json`, the anchors in `docs/rules.md`, the Never block of `docs/facts.md`.

**One operation.** `make rule-activate RULE=<id> TARGET=<target>`, all or nothing. Switching a rule on needs no yes; it only makes the repo stricter. A rule that waits for a model fails once the model is written, and a behaviour rule fails once its module has a way in, until it is switched on or its entry says why it applies to none.

**It can't go back quietly.** A branch whose profile drops an active rule fails, compared with where the branch left `main`, unless a decision in the change retires it.

**Each way in,** where something is at stake. A way in is a route, a job, a later action, an event handler or a management command. Each one of the rule's module is on its entry's `- Entry points:` line, or on `- Not applicable:` with a reason, and has a test for each case, `blocked`, `allowed` and `boundary`, marked `@harness.wired(rule, entry=…, case=…)`. The test must go through that way in, in its own body, and pytest must run it.

**A gateway.** For a rule that guards an outside effect, a second never with `banned-api` keeps the adapter to one file. It proves the file, not that every call goes through one function.

## Every check must prove itself

1. **A planted violation:** each rule has a test that writes a breaking example into a copy of the repo, runs the check, and expects it to fail with that rule's message.
2. **No empty rules:** a rule whose paths match nothing fails, so a renamed folder can't switch it off.
3. **The message says the fix:**
   ```
   R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
   Fix: use core.api.now(). Why: docs/rules.md#r-clock
   ```

`make health` takes each proof from a run, never from a file being there.

## Security of the code and its dependencies

Known CVEs are the solved part: free scanners check them against live databases. The bigger risks are the ones agents add:

- **Poisoned releases with no CVE yet:** the Shai-Hulud worms (2025 to 2026) published hundreds of malicious npm and PyPI versions that stole keys at install time. So new releases wait, and install scripts run only for named packages.
- **Invented package names,** which attackers register. So a new package that hardly anybody has had time to use fails the audit.
- **Insecure code:** about 45% of AI-written code in Veracode's 2025 test had a security flaw.
- **Alert noise:** most reported CVEs sit in code the app never calls. So each finding is fixed or excused with a reason, never silenced by a blind major bump.

Rekha is not a scanner. It wires the free tools into the moments above, and never claims "no security gaps".

**Exceptions** (`.rekha/exceptions.toml`, for R-COOLDOWN, R-CVE, R-SAST and the secret scan) carry a reason, the day they were written, an expiry and a decision. They last at most 90 days from the day written and from the decision's date; then the check is red again until the finding is fixed or the exception is renewed with a fresh decision (R037).

**Renovate** opens the updates, waiting out the same cooldown. Where an agent merges (C2), it merges library, action and Postgres digest updates itself once the checks pass; otherwise the owner does.

**Fresh installs.** `resolutionMode: time-based` lets a first install succeed inside the cooldown. `make setup` installs the pinned pnpm itself without running install scripts. With `CI` set it resolves nothing: a missing lockfile fails.

## Where GitHub's checks don't run

A private repository on a free account can be left without Actions and without branch protection (R086). The profile says so (`identities.github_checks: false`), and `docs/facts.md` tells the agents.

- **`make merge PR=12`** (`tools/merge.py`) makes a copy of `main` with the pull request merged into it, runs `make setup`, `make verify-full` and the audit there, and merges only if all pass and neither `main` nor the branch has moved since. The copy is a clone with a database, ports and git hooks of its own, and goes away at the end. `main` is never checked with the owner's own folder in the way.
- **`make check-pr PR=12`** runs the same and merges nothing. An agent may, also where the owner merges: an owner who works only in the cloud has no terminal for `make merge`, so the agent checks the pull request and the owner merges it on GitHub.
- **Who runs it:** the agent where C2 lets agents merge, else the owner. The guard refuses it to an agent when the owner merges.
- **The nightly run** can be put on the owner's computer (`make nightly-on`, section 10).

Where GitHub's checks do run, `python3 tools/merge.py --protect` prints the protection `main` needs and `--protect --apply` switches it on: only pull requests, `verify` and `e2e` required on the newest `main`, no force-push, no deletion. An admin can still merge when the checks themselves are broken. The owner runs it.

`verify.yml` runs only for pull requests into `main`, so a check's result on a commit always means that (R039).

## What a check can't do, and who covers it

- **Is the behaviour right, and could it hurt a person?** The one reviewer (section 09), and the owner.
- **Is a test change honest?** The reviewer reads the diff; the pull request names deleted tests.
- **Does it feel right to a user?** The owner, in `make dev`.
