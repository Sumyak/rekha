# 04 · The repo it writes (Django + React pack)

Everything `/rekha:init` renders, and why. Parts marked *(if …)* depend on interview answers.

## The architecture, and why this one

Research (`docs/research/architecture-for-agents.md`, `hexagonal-in-django.md`, `ui-navigation.md`) found:

- **No study shows hexagonal helping agents more than a modular monolith or feature folders.** In small tests it cost about 12–70% more tokens or time on everyday features, at the same pass rate.
- **Agents fail more as a change spreads across files**, so a feature's files should sit together.
- **In Django, full hexagonal means double models, hand mapping, a private ORM and losing the admin, forms and serializers.** Even its own book recommends just a `logic.py` per app unless you plan to leave Django.
- **What does help:** strict, enforced boundaries; the same shape everywhere; adapters with fakes at outside services; pure functions for important rules; fast checks.

So Rekha writes **a modular monolith of feature folders, with light hexagonal at the edges and pure rules inside**:

```
the app = modules (Django apps) with strict borders: own tables, one public api.py, imports only downward
  inside a module = one folder per feature (endpoint, logic, tests together)
    rules = pure logic.py (no ORM, clock, network, env), tested as tables
    outside services = adapters with a real and a fake
```

**Critical modules** (interview H1) get stricter checks, not more layers:
- their rules may live only in `logic.py`, enforced by import bans;
- table tests cover every rule;
- the safety reviewer looks at every change.

Full hexagonal (repositories, unit of work) is not offered in v0.

**Boundary rules stay few and coarse:** downward imports and `api.py`-only access. Shopify dropped its finer "privacy" checks because violations came faster than fixes.

**Wiring is explicit:** direct imports and registration, no dependency-injection container. Agents miss hidden wiring.

## Tool choices

| Need | Choice | Why |
|---|---|---|
| Python tooling | uv, ruff, pyright, pytest + pytest-django, time-machine | One fast tool per job; the clock can be moved in tests. The type checker is a pack slot (ty reached 1.0 with Django support; pyright stays for v0) |
| API | Django Ninja | Type hints become the OpenAPI schema |
| Database | PostgreSQL 17 in Docker, tests on the same | Triggers work in tests. **Each worktree gets its own database name and port:** the Makefile derives both from the worktree's folder name and passes them to Docker Compose and Django as plain variables, so nothing is read from `.env` files |
| Background jobs *(if E4)* | Procrastinate (jobs in Postgres) | No Redis; proven in the first user's pilot. Jobs are declared through one `core` helper, so moving to Django 6's `django.tasks` later changes one file (R017) |
| Sign-in | django-allauth, headless browser mode (session cookie + CSRF); Google etc. per E2 | React only shows buttons; no tokens in the browser; one domain, no CORS (in development the Vite server proxies `/api` and `/_allauth` to Django). allauth's endpoints aren't in Ninja's schema, so the generated client doesn't cover sign-in: a small hand-written `shared/auth.ts` does, with tests |
| Frontend | React + TypeScript + Vite, TanStack Router and Query, Tailwind, shadcn/ui; pnpm | Typed links: a broken link is a compile error. pnpm for its release-age and install-script controls (section 05) |
| API client | `@hey-api/openapi-ts` with TanStack Query hooks, **exact version pinned** (still 0.x, frequent breaking changes) | A backend change breaks the frontend build, not production |
| Frontend lint | ESLint with typed rules and `eslint-plugin-boundaries`, Prettier. **Pin TypeScript 6 for typed lint** (TypeScript 7 ships no API for typescript-eslint) | Type-aware rules and boundary zones with fix messages. Biome also has custom rules (GritQL) but not the boundary and typed coverage |
| Fakes | A real and a fake adapter per outside service; MSW fakes the API on the frontend | Tests and local runs work offline |
| Frontend tests | Vitest + Testing Library; Playwright with aria snapshots and axe | The agent can run and see the app |
| Production | Django serves the built React app | One service, one domain, one deploy |
| Commands | `make` | One list for people, agents and CI |

**Versions.** The render pins the latest stable release of each at that moment and records it in the profile. The majors it targets:

| Tool | Version | Note |
|---|---|---|
| Python | 3.13 | |
| Django | 5.2 LTS | Supported to April 2028; move to the next LTS when it ships |
| PostgreSQL | 17 | |
| Node | 24 LTS | |
| React | 19 | |
| TypeScript | 6 | Pinned for typed lint (above) |
| Tailwind | 4 | Design tokens live in CSS (`@theme`), which R-TOKENS reads |

**The `make` targets** (the only command list; packs map them to their own tools): `setup`, `dev`, `worker` *(if E4)*, `agent` (starts a session with the agent identity, section 07), `fix`, `lint`, `typecheck`, `test`, `verify-fast`, `verify`, `e2e`, `verify-full`, `api`, `health`, `screens`, `decision`, `add-dep`, `new-module`, `new-feature`, `new-screen`, `new-adapter`, `new-migration`, `new-job` *(if E4)*, `new-ai-job` *(if B4)*.

## The tree

```
AGENTS.md                  short map (below); CLAUDE.md = @AGENTS.md
LICENSE · NOTICE.md        NOTICE credits adapted and vendored outside skills; a team's own go in THIRD_PARTY_NOTICES.md
Makefile                   the targets above
docker-compose.yml         Postgres only; database name and port derived per worktree
pyproject.toml · uv.lock   backend dependencies; ruff, pyright, import-linter config
package.json · pnpm-lock.yaml · pnpm-workspace.yaml   frontend dependencies; release age and allowed build scripts
renovate.json              dependency updates with the cooldown (section 05)
.rekha/                    profile.json · manifest.json · roles.toml (section 07)
architecture/layers.toml   the layer map as data; drives both backend and frontend boundary checks; marks critical modules
tools/
  guard/                   hook and wrapper-script logic, agent-neutral (sections 05, 07)
  health/                  `make health` (section 10)
  watchdog/                the no-AI watchdog (section 10)
docs/
  product.md · glossary.md · rules.md · design.md · deploy.md · cleanup.md · parked.md
  decisions/               one file per decision, id from `make decision`
  spec/<module>.md         behaviour, the source of truth
  plans/active/, plans/done/
  research/                *(if B4)* one evidence folder per AI prompt change: README, script, results
  handoffs/                notes passed between sessions; learned.md: lessons waiting to become checks
backend/
  manage.py
  config/settings/{base,local,test,production}.py · config/env.py (only file that reads env)
  modules/
    core/                  clock, adapter base, jobs, events
    accounts/              users, roles (A2), sign-in, demo logins per role for seed data
    ai/                    *(if B4)* the only caller of AI providers; prompts/<job>/v<N>.md; eval cases
    <module>/              shape below
  tests/rules/ · tests/architecture/
  seed.py                  made-up demo data; the browser tests make their own copy in their own database (section 05)
frontend/
  src/
    app/routes/            TanStack Router file routes; routeTree.gen.ts committed and checked
    app/nav.ts             THE screen map: every screen's id, label, link, roles, tabs, canonical entity, states
    shared/links.ts        one link helper per entity (orderLink(id)); raw paths banned elsewhere
    shared/api/            the generated client (never edited)
    shared/auth.ts         sign-in calls to allauth (not in the generated client)
    shared/ui/             shared components
    features/<feature>/    shape below
    lib/config.ts          only file that reads env
  e2e/                     Playwright: one flow per role, the per-role menu snapshots, screenshot helper
.devcontainer/             the box for unattended agents (section 07)
.claude/  settings.json · hooks/ (thin shims calling tools/guard) · agents/ (review agents, section 09) · skills/ (section 09)
.github/  workflows/verify.yml · workflows/nightly.yml · ISSUE_TEMPLATE/task.yml · pull_request_template.md · CODEOWNERS
.pre-commit-config.yaml · .pre-push hook
```

## The same shape everywhere

`make new-module` and `make new-feature` create these. The scaffolds are scripts, so the shape is always the same; the pack's skills (`add-module`, `add-screen` and the rest, section 09) wrap them and add the judgment parts, such as the spec page and the tests.

**Backend module** `backend/modules/<name>/`

| Path | Holds | Rule |
|---|---|---|
| `api.py` | The module's public functions | The only thing other modules may import |
| `models.py` | Its tables | Only this module touches them |
| `adapters.py` | Outside services: a real and a fake each | The only place for network calls |
| `<feature>/endpoint.py` | Ninja routes for the feature: parse, call, return | No logic |
| `<feature>/service.py` | The use case: loads data, calls logic, saves, calls adapters | ORM allowed |
| `<feature>/logic.py` | The rules, as pure functions | No ORM, clock, network or env (enforced) |
| `<feature>/schemas.py` | Request and response shapes | Become the generated client |
| `<feature>/tests/` | Its tests; `logic` tests are input → output tables | — |
| `tasks.py` | Background jobs *(if E4)* | — |
| `AGENTS.md` (+ `CLAUDE.md` = `@AGENTS.md`) | Only what the code can't tell: traps, odd rules | Short, hand-written, checked for staleness |

A typical change touches one feature folder: endpoint, logic and tests together.

**Frontend feature** `frontend/src/features/<name>/`

| File | Holds | Rule |
|---|---|---|
| `View.tsx` | UI only: props in, events out | No data fetching |
| `use<Name>.ts` | State and API calls through the generated client | — |
| `logic.ts` | Pure functions; time passed in | No clock, fetch or env |
| `*.test.ts(x)` | Tests | — |

**Frontend import rules:** shared → features → app. No feature imports another feature, and there are no barrel files.

## The screen map (fixes the pilot's UI breakage)

The pilot's 60 link, tab and stale-label fixes came from having no single source of truth.

- **`nav.ts` lists every screen once:** its label, link, the roles that see it, its tabs, and the entity it's the canonical page for.
- **Menus, tabs, breadcrumbs and route guards are all built from it.** No label or path is written anywhere else.
- **One canonical page per entity,** reached only through `links.ts`.
- **`make screens <name>`** lists every screen and link that points to a screen, for the impact list in the task flow.
- **The server enforces the same role map.** Hiding a menu item isn't protection.

## AGENTS.md: what goes in

Short and hand-written. Research found generated context files and repository overviews don't help, add over 20% cost, and a stale file is worse than none.

1. **What this is:** 2 lines.
2. **Commands:** exact `make` targets only; "run these, never the bare tools".
3. **Who decides, and the ask-first list.**
4. **"When you do X, read Y":** the index of docs. Always loaded, because skills are often never opened.
5. **Traps:** empty at first. Anything corrected twice goes here or, better, becomes a check.
6. **Never:** the top 5 rules, one line each, plus a pointer to `docs/rules.md`.

No architecture overview or version list: agents read those from `layers.toml` and the lock files. Rekha's evals measure the with/without difference (section 11).

## What `init` does not write

- Secrets or `.env` values. `deploy.md` lists the variable names; the owner sets the values in the host.
- Product features beyond the first module and feature shells.
- A deploy pipeline for a host not chosen yet.

## Addition (2026-12-16, R067; corrected by R070, 2026-12-17): spec pages filled from the interview

Each module's `docs/spec/<module>.md` is written filled, not blank, so an agent finds the answer before it asks:
- **Purpose:** one labelled line, two lines under the title: `Purpose: unknown` until someone writes the sentence. It is the only place a module's purpose is written; the module's `AGENTS.md` points to it, and `make context` reads the label (plan 08 T4).
- **What it does:** the product line (A0 and the first line of A1); who uses it (for the first module, the roles the first flow names; for the others "not said yet" and the product's users); its part in the first flow, kept apart from participation: "Starts the first flow" for the module it starts in; "Takes part in the first flow (confirmed in the interview)" only for a module listed in `modules.first_flow`; "Possibly involved (unconfirmed)" for a module the flow's words mention (singular or plural: a hint, which neither confirms nor excludes); otherwise "its part in it is unknown". No page says a module is outside the flow, and being critical isn't taking part. Then whether it is critical (H1).
- **Rules:** the owner's nevers that name the module, by their parameters or as a word in their text, each with its rule id.
- **Current behaviour set by agents:** where the page didn't say and an agent chose (R068), one line each, "Current behaviour (agent default, YYYY-MM-DD, PR #n): what it does, and why". A line grants nothing and gives way to any owner decision on the same point. Starts "None yet."
- **Additions.**

`make new-module` writes the same sections blank, with the `Purpose:` line in the same place. The page is seeded: the team's from the first render on.

## Addition (2026-12-17, the try-fixes review): where "who uses it" came from

The first module's "Who uses it" line says its origin: named in the interview, the users the first flow's words name, or "every user: the first flow names none". The same roles get the first screen on their menus, so the owner can see a word match for what it is and correct it.

## Addition (2026-12-17, the second hands-on try): scaffolds and pointers

- **`make new-feature MODULE=<m> NAME=<f> ENDPOINT=no`** writes a feature with no HTTP route: `logic.py`, `service.py` and the table test, with no `endpoint.py`, no `schemas.py` and no router in `backend/config/api.py`. It is for rules other code calls through the module's `api.py`; a route is a new way in, added only when a task needs it.
- **`make new-migration MODULE=<m> DRY=1`** writes nothing and prints the exact file the scaffold would write, so the owner's yes for a new migration names the real path (R056) before anything is written.
- **`make context MODULE=<m>`** is named where an agent reads it before its first edit: AGENTS.md's command list, every product module's `AGENTS.md` ("Before changing `<m>`: `make context MODULE=<m>`", plan 08 T6), and the task skill's step 2.
- **An unbuilt target** (`make plan`, `make plan-done`, `make new-workflow`) says it isn't available before it asks for any argument.

## Addition (2026-12-19, R071): what the two commands say

- **`make new-migration MODULE=<m> DRY=1`** prints `add-only` or `needs a yes` and the reason after each file (section 05 has the conditions), from the text Django would write. The scaffold prints the same after it writes. At Low a new migration isn't on the ask-first list, so it says `more than add-only` instead.
- **`make rule-activate RULE=<id> TARGET=<target>`** takes `DECISION=<id>` only where a new yes is needed. Without it, it cites 0001 for a never the owner gave in the interview, unchanged since, and refuses anything else with the reason.

## Addition (2026-12-19, try 3): every file the render and the scaffolds write passes the repo's own format and lint checks

A fresh render, and `make new-module`, `new-feature`, `new-screen`, `new-adapter`, `new-job`, `new-ai-job` and `new-workflow`, write files that `ruff format`, `ruff check` and `prettier --check` accept, at every name length the interview accepts. A role, module or feature name is at most 40 characters, with one `_` between words (the same limits for a scaffold's names). Nothing is formatted after the write: the templates are laid out so that no line depends on how long a name is.

- A long sentence in a docstring is split so the name sits on a short line of its own; a call or an import whose one-line form could pass the width is written one argument a line with a trailing comma (which ruff keeps), or on one line when it fits (the router line in `config/api.py`, and the one `make new-feature` adds).
- A frontend line that holds a name is short at any length: the screen's view is imported as `View` in its own test, takes `props` and unpacks them inside, and the route builds its pieces on separate lines; the role's first-flow test names the role once, in a constant.
- The committed route tree (`routeTree.gen.ts`) is the router plugin's own format, which prettier here ignores and `make verify`'s `routes-drift` step compares with a real build. It breaks a line over 80 columns, so the template does the same: before this, a role of 20 characters stopped the first `make verify`. `route`, `lazy`, `loader` and `component` are file names the router reads its own way, so no feature or screen may take them.
- The development server passes `/api/` and `/_allauth/` on to Django, with the last slash: `/api` alone also took a screen named `api_keys`.
- Because nothing is rewritten after the write, the manifest hashes are those of the bytes written, and a render is the same bytes whether or not the formatters are installed.
- `tests/pack/test_long_names.py` renders short, sample, long and maximum-length names, and runs every scaffold with them, then runs ruff (format and check) and prettier over the result.

## Addition (2026-12-19, try 3): a module's spec page says who named it critical

A critical module's page said "The owner named it a critical module" even when the module came from the default proposal (R073). It now says who: the owner's own answer keeps that line; a module proposed from the nevers the agent proposed says "The agent proposed it from the nevers it proposed (the owner did not name it)"; one proposed from the owner's nevers says "Proposed from the owner's nevers (the owner did not name it)". `make new-module CRITICAL=1` still says the owner named it: it takes the owner's recorded decision.

## Addition (2026-12-19, try 3): `make dev` says where the app is

After the demo logins, `make dev` prints "Open the app: http://127.0.0.1:<port>" (the frontend's address, where the app is; Django's when a product has no frontend), then Django's own address as a detail ("serves the API and the admin, not the app"). Django's start page is an error page, and it used to be the first address printed. The job library's "Registering task ..." lines (printed twice, each time any command starts) are set to WARNING in the rendered logging settings, so they no longer bury the logins; the worker's own lines stay at INFO.

## Addition (2026-12-19, try 3): `make db-reset`

`make db-reset` (`tools/db_reset.py`) throws away this folder's own local database and starts an empty one; `make dev` then migrates and makes the demo logins. It touches only this folder's own Docker Compose project (its Postgres container and volume), never a host's database. It says what it will delete, then asks the person to type the database's name, in a terminal, so an agent that tells the owner "reset your local database" now has a real command to name. It deletes nothing, and says why and what to do, when:

- an agent runs it: a coding agent's variables are in the shell, or one is among the programs that started it. A terminal alone proves nothing, since an agent can make one. `.claude/settings.json` also denies agents `make db-reset`, `tools/db_reset.py` and the raw ways to lose the same data (`docker compose down -v`, `docker volume rm` and `prune`, `docker system prune`). As with every deny rule, a script written to get round it can: the container an agent runs in is the boundary (section 07);
- the shell names another Compose project or database (`COMPOSE_PROJECT_NAME`, `APP_DB_NAME`); a `COMPOSE_FILE` is left out;
- Docker means another machine (`DOCKER_HOST`, a Docker context), or isn't running;
- the container was made from another folder with the same name, which shares its name and so its data;
- the shell is set for production.

 The `long-names` sample profile (a role, module and first feature of 20, 13 and 25 characters) is rendered and format-checked by `tests/pack/test_long_names.py`.

## Addition (2026-12-19, try 4): a role is shown in words, and a sentence ends once

- **The app header** says "Signed in as Clinic administrator", not `clinic_administrator`. `roleName` in `frontend/src/shared/roles.ts` is the one place a role becomes words, and no page writes a role's code name as text (`tests/pack/test_product_name.py`).
- **An owner's answer inside a sentence** gets a full stop only when it doesn't end in one, or in `?`, `!` or an ellipsis (the render's `sentence` filter): the first flow on each module's spec page, the product's name in AGENTS.md, a never in a check's fix. A never that a colon follows in a check's message drops its own full stop there (`clause`). `docs/rules.md` keeps each never word for word.

## Addition (2026-12-19, R083): `docs/data-safety.md`

*(Widened by R084, below.)*

Written only when the product holds sensitive data (B2), once, from the answer to B6 (section 03); then it is the team's. It holds the owner's answer word for word, then: what we hold and where, what is encrypted and how, who holds the keys and how they are changed, who can see what, how long it is kept, how it is deleted, which outside services receive it, what is not decided yet, and one line on legal texts (agents can draft them; the owner and a lawyer approve them).

It says only what is true of a new repo. HTTPS is set in the production settings. What the host does (disk and backup encryption, the link to the database) reads "not checked yet" until somebody looked, and a point nobody decided reads "Not decided yet". A default is never shown as the owner's own choice.

## Addition (2026-12-19, R084): the data safety page, per level

`docs/data-safety.md` follows the level picked in B6 (section 03). Two headings are new at every level:

- **What this protects, and what it doesn't,** in plain words. At the basics, a copy of the database that gets out can be read. With the extra locks it shows scrambled text in the locked fields, and someone who takes over the running app, or staff with access to the keys, can still read everything. At neither level may anyone tell a customer that the team can't read their data. Where only the customer holds the key, the page says what stops working, and that a break-in which changes the site itself can still take the key.
- **Using the data to improve the product:** not decided by default, and until the owner decides, the data isn't used that way. If yes: from a separate copy without names, contact details and ID numbers; free text is checked too; rare combinations can still point to a person; the customer's contract and the consent text say so first. Building doesn't wait for it.

Nothing is claimed as done: what the two higher levels add reads "to build with the first such field". Each of them gets short notes for the agent that builds it:

- **Extra locks:** one module locks and unlocks, and nothing else touches a key; a well-known library, never encryption of one's own; a data key per organisation (one, in a product for a single organisation), locked by a master key in the key service; the key's version stored with the value; opening many people's details at once is logged; development and tests use a made-up local key; the keys are backed up before the first real data. Our addition: even a locked data key stays out of the database, since an old backup would otherwise bring a deleted key back, and deleting an organisation's keys is meant to make its locked fields unreadable in the backups too.
- **Only the customer:** ask which data before building, and say what stops working on it. Our addition: a key the customer only lends to the running app isn't this level, as the app can then read the data.

With the owner's own words, the page suggests the basics for what they leave open, and carries the notes on extra locks for when those words ask the app to encrypt single fields (the words win where they differ). Where the product holds payment details, the page says that the payment provider keeps the cards and a full card number is never stored here.

## Addition (2026-12-21, R033, R043, R044, R048, R049): what plan 08 added to the repo

Recorded with plan 08 T14; built in plan 08 T2 to T11 and T16 (pull requests #12 to #16, #18, #21 to #23, #25).

- **The tree** gains `docs/facts.md` (owned; section 13's addition of this date has its headings) and `docs/plans/` (`README.md`, `active/`, `done/`). The root `CLAUDE.md` is owned and holds two lines, `@AGENTS.md` and `@docs/facts.md`; a module's `CLAUDE.md` stays `@AGENTS.md`. `tools/` gains `context.py`, `change.py`, `plan.py` and `rules.py`, all Rekha's, standard library only. `backend/modules/core/` gains `apps.py` (it loads each module's subscribers) and, with background jobs on, the later-action record: `later.py`, `models.py` (`core_later_action`) and `tasks.py`. All four are owned.
- **Targets:** `make context` (`MODULE=`, `FEATURE=`, `CHANGED=1`, `CHECK=1`), `make plan`, `plan-clarify`, `plan-resume`, `plan-done`, `make new-workflow`, `make rules`, `make rule-activate` and `make later`. `make decision` takes `MODULES=` (and `FEATURE=`, `RULES=`, `SUPERSEDES=`). `make new-module` takes `CRITICAL=1 DECISION=<id>`: making a module critical is one operation that checks first, then changes the module's files, `architecture/layers.toml`, the profile, the render and the rules together, or nothing.
- **Where each thing lives** in a module: `<feature>/endpoint.py`, `service.py` and `logic.py` as before; `<feature>/workflow.py` only when a feature coordinates several modules or records later actions, and `service.py` calls it; `handlers.py` per module for subscribers to other modules' events; `adapters.py` and `tasks.py` as before.
- **Flows across modules,** a new part. Three kinds, each written by `make new-workflow MODULE=<m> NAME=<f> KIND=<kind> STEPS=<module.function,…>` with tests that start red:
  - `transaction`: every step a local write in a lower module, in one `transaction.atomic()`;
  - `later`: something local must happen after the change commits; one later action per step, recorded in the change's own transaction;
  - `external`: a step calls an outside service; the same, and the action's key goes to the provider as its idempotency key. A provider with no key and an unclear result waits for a person (`needs_person`, `outcome_unknown`), never a second call.
  A flow is owned by a module above every module it calls (R043); a step in a peer, a higher module or the flow's own module is refused. With background jobs off only `transaction` exists (R044). Events stay synchronous, for what happens now: anything that must happen reliably after the change commits is a later action. `make later` lists the actions that wait, retries one (`CHECKED=1` for an unknown outcome) and marks one done.
- **AGENTS.md: what goes in.** Parts 3 and 6 (who decides and the ask-first list; the top five nevers) are now one pointer: "`docs/facts.md`. Read it first." Each module's `AGENTS.md` starts with "Before changing `<m>`: `make context MODULE=<m>`" (R046's reminder, a line, not a hook).
- **Docker Compose** runs Postgres pinned by digest, from `pack.toml` `[images]` (R048). R-LOCK fails any Compose image without a digest; the file says it is for local development and CI only.
