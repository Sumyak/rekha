# 04 · The repo it writes (Django + React pack; the Node pack at the end)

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
- their rules may live only in pure `logic` files, enforced by import bans (R-PURE);
- every rule there has a table test, and a test through each way in;
- `make verify` runs the browser tests too when one changes.

Full hexagonal (repositories, unit of work) is not offered in v0.

**Boundary rules stay few and coarse:** downward imports and `api.py`-only access. Shopify dropped its finer "privacy" checks because violations came faster than fixes.

**Wiring is explicit:** direct imports and registration, no dependency-injection container. Agents miss hidden wiring.

## Tool choices

| Need | Choice | Why |
|---|---|---|
| Python tooling | uv, ruff, pyright, pytest + pytest-django, time-machine | One fast tool per job; the clock can be moved in tests. The type checker is a pack slot (ty reached 1.0 with Django support; pyright stays for v0) |
| API | Django Ninja | Type hints become the OpenAPI schema |
| Database | PostgreSQL 17 in Docker, tests on the same | Triggers work in tests. **Each worktree gets its own database name and port:** the Makefile derives both from the worktree's folder name and passes them to Docker Compose and Django as plain variables, so nothing is read from `.env` files. Where another folder on this computer has the same name, or another program has the port, setup settles on others for this folder, keeps them (`.rekha/logs/worktree.json`, ignored by git) and says so. Compose runs it pinned by digest (R048), for local development and CI only |
| Background jobs *(if E4)* | Procrastinate (jobs in Postgres) | No Redis; proven in the first user's pilot. Jobs are declared through one `core` helper, so moving to Django 6's `django.tasks` later changes one file (R017) |
| Sign-in | django-allauth, headless browser mode (session cookie + CSRF); Google etc. per E2 | React only shows buttons; no tokens in the browser; one domain, no CORS (in development the Vite server proxies `/api` and `/_allauth` to Django). allauth's endpoints aren't in Ninja's schema, so the generated client doesn't cover sign-in: a small hand-written `shared/auth.ts` does, with tests |
| Frontend | React + TypeScript + Vite, TanStack Router and Query, Tailwind, shadcn/ui; pnpm | Typed links: a broken link is a compile error. pnpm for its release-age and install-script controls (section 05) |
| API client | `@hey-api/openapi-ts` with TanStack Query hooks, **exact version pinned** (still 0.x, frequent breaking changes) | A backend change breaks the frontend build, not production |
| Frontend lint | ESLint with typed rules and `eslint-plugin-boundaries`, Prettier. **Pin TypeScript 6 for typed lint** (TypeScript 7 ships no API for typescript-eslint) | Type-aware rules and boundary zones with fix messages. Biome also has custom rules (GritQL) but not the boundary and typed coverage |
| Fakes | A real and a fake adapter per outside service; MSW fakes the API on the frontend | Tests and local runs work offline |
| Frontend tests | Vitest + Testing Library; Playwright with aria snapshots and axe | The agent can run and see the app |
| Production | Django serves the built React app, from one image that runs on any host | One service, one domain, one deploy ("Going live, on any host") |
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

**The `make` targets** are the only command list:

| For | Targets |
|---|---|
| Running it | `setup`, `dev`, `worker` *(if E4)*, `db-reset`, `try-image` |
| Checking | `verify-fast`, `verify`, `e2e`, `verify-full`, and their parts `lint`, `typecheck`, `test` (`ONLY=` for the tests of what you touch, and `SCREENS=` with `e2e`); `fix`; `api`; `health` |
| Finding out | `context`, `screens`, `rules`, `cleanup` |
| Creating | `new-module`, `new-feature`, `new-screen` *(`UNDER=` for the page of one thing, `AT=` for an address of its own)*, `new-adapter`, `new-migration`, `new-workflow`, `new-job` *(if E4; `CRON=` for one at set times, in the product's time zone)*, `new-ai-job` *(if B4; `NEXT=1` for a job's next version)* |
| Recording | `decision`, `plan`, `plan-clarify`, `plan-resume`, `plan-done`, `rule-activate` |
| Owner's | `nightly-on`, `nightly-off`, `nightly-status`, `later` *(if E4)*; `merge` *(when the owner merges; `check-pr` is anyone's)* |

## The tree

```
AGENTS.md                  the one page (below); CLAUDE.md = @AGENTS.md and @docs/facts.md
NOTICE.md                  credits adapted and vendored outside skills
Makefile                   the targets above
docker-compose.yml         Postgres only; database name and port derived per worktree
pyproject.toml             backend dependencies; ruff, pyright, import-linter config (with uv.lock after setup)
package.json · pnpm-workspace.yaml   frontend dependencies; release age and allowed build scripts
renovate.json              dependency updates with the cooldown (section 05)
.rekha/                    profile.json · manifest.json · tools.pyz (Rekha's tools, section 02) · as-written.zip · exceptions.toml
architecture/layers.toml   the layer map as data; drives both backend and frontend boundary checks; marks critical modules
tools/                     what the team's work changes: checks/*.toml, checks/rules.json, verify_steps.toml,
                           context_kinds.toml. The scripts beside them are unpacked by make and not in git
docs/
  facts.md                 the answers that change what an agent does (below)
  product.md · glossary.md · rules.md · design.md · deploy.md · cleanup.md · parked.md
  data-safety.md           *(if B2)* what is held, what protects it, what doesn't (below)
  decisions/               one file per decision, id from `make decision`
  spec/<module>.md         behaviour, the source of truth
  plans/active/, plans/done/
  research/                *(if B4)* one evidence folder per AI prompt change
  handoffs/                notes passed between sessions
backend/
  config/settings/{base,local,test,production}.py · config/env.py (only file that reads env)
  modules/
    core/                  clock, adapter base, events, jobs and later actions, uploaded files
    accounts/              users, roles (A2), sign-in, a demo login per role
    ai/                    *(if B4)* the only caller of AI providers; prompts, answer shapes, eval cases and records (below)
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
.claude/                   settings.json · guard/ (guard.py, guard.json) · skills/ (section 09)
.agents/  .codex/  .cursor/  .gemini/    the same guard and skills for other agent programs (section 06)
.github/                   workflows/verify.yml · workflows/nightly.yml · ISSUE_TEMPLATE/task.yml · pull_request_template.md
.pre-commit-config.yaml    the commit and push hooks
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

`<feature>/workflow.py` exists only when a feature coordinates several modules or records later actions; `handlers.py` holds a module's subscribers to other modules' events. `make new-feature … ENDPOINT=no` writes a feature with no route, for rules other code calls. `make new-module … CRITICAL=1` marks a module critical in one step, everywhere that needs to know.

**Everything the render and the scaffolds write passes the repo's own format and lint checks,** at every name length the interview accepts, and nothing is formatted after the write. So the bytes are the same whether or not the formatters are installed.

**`make new-migration … DRY=1`** prints the file it would write, and whether it only adds or needs a yes, with the reason. It asks what the real run asks (R131): Django's own dry run leaves its questions out, and then shows a file without the answer.

## Flows across modules

Three kinds, each written by `make new-workflow MODULE=<m> NAME=<f> KIND=<kind> STEPS=<module.function,…>` with tests that start red:
  - `transaction`: every step a local write in a lower module, in one `transaction.atomic()`;
  - `later`: something local must happen after the change commits; one later action per step, recorded in the change's own transaction;
  - `external`: a step calls an outside service; the same, and the action's key goes to the provider as its idempotency key. A provider with no key and an unclear result waits for a person (`needs_person`, `outcome_unknown`), never a second call.
  A flow is owned by a module above every module it calls (R043); a step in a peer, a higher module or the flow's own module is refused. With background jobs off only `transaction` exists (R044). Events stay synchronous, for what happens now: anything that must happen reliably after the change commits is a later action. `make later` lists the actions that wait, retries one (`CHECKED=1` for an unknown outcome) and marks one done. An action can name a function of its feature, `gave_up`, which core calls when no more tries come by themselves (the last one failed, a permanent error, an unclear outcome, a dead worker), so what staff and customers see doesn't say "waiting" for ever.

## AI features *(if B4)*

A feature asks through one function, `modules.ai.api.run(job, text, …)`, and what it gets back is a `Proposal` or a `Fallback`, never an error and never an unchecked answer.

- **A job is files, reviewed like code:** a prompt for each version, the shape of its answer with the tools it may use, its eval cases, and its lines in `live.toml` (version, settings, prices, and the owner's daily limit). A version that was evaluated is never edited.
- **The answer is held to its shape:** every field there and of its own type, none added. Text around the JSON, a cut-off answer or a refusal count as no answer.
- **Trouble at the provider** is handled in one place: a busy model leads to the backup model at once, a failure or an unusable answer to one more try and then the backup. The backup has evals of its own.
- **`Fallback` says why** (not live yet, no key, over the day's limit, unavailable, unusable and so on). It has no answer to read, so the type check stops a caller that forgets it, and the app works before any provider is connected. In a test, inside `ai.scripted(...)`, a job that isn't live yet answers too, at its newest version, so what its callers do with an answer is tested before it goes live.
- **Money:** the same question isn't paid for twice, one worker at a time asks it, and about the most a request can cost is set aside before it is made (a file by its size), so workers that ask at once can't pass the day's limit together (5 USD until the owner changes it).
- **Tools only look:** the model's calls are checked against their shape, have a limit, and run where the database refuses a change and a job can't be queued. This stops mistakes, not code written to get round it.
- **One row a run** holds the job, version, model, tokens, cost and the answer, which is emptied after 30 days. What was sent is neither stored nor logged; email addresses and phone numbers are masked before it goes, unless a job's settings say it needs them.
- **Never inside a transaction:** asking there raises, so a slow provider can't hold the product's locks.
- **`make ai-eval NAME=<job>`** asks every case at the live settings, three times each, with the real provider and through the same code, and writes the record R-AI's check wants. Answers from a trial server on this computer are a rehearsal and write none. Cases are checked before the first paid question.

No provider is chosen for the owner: `adapters.py` says what to connect. Answers that stream into a chat, and search by meaning, aren't part of it.

## What keeps running after a release

A new release wipes a server's own disk, and an app looks fine while its worker is dead. So a new repo comes with (R115):

- **Uploaded files in the database.** A feature writes a plain `FileField`. A release doesn't lose the file, the worker can read it, and it is in the backups. A file that no record holds any more (deleted, replaced, never saved) is deleted within two days. Its kept name is random. It has no address: an endpoint finds the record as this user may and returns `send_file`, which lets the browser show pictures and PDFs and makes it download anything else. 20 MB is the most, until `FILE_MAX_BYTES` changes. For many or large files the owner chooses a file service: one setting, and no feature changes.
- **Two addresses for an uptime checker.** `/api/health` fails when the app can't reach its database. `/api/health/jobs` *(if E4)* fails when no worker has been seen for 2 minutes, or a job waits more than 15 minutes past its time. Anyone may ask, so they answer with a word. Which checker, and whom it writes to, is the owner's (`docs/deploy.md`).
- **A queue that stays small** *(if E4)*. Each night the worker deletes finished jobs older than 10 days and failed ones older than 90. A later action's own row stays. Unused files, expired sessions and old AI answers go the same night; without background jobs, unused files go with the day's first upload.

## Going live, on any host

Opus 5.6 knows the hosts, and reads their documentation when it is told to. What it kept losing time on, and once got wrong, was the app: no image, no first login, sign-in limits that one visitor could use up for everybody (`docs/research/deploying.md`). So every repo comes ready for a host that runs containers, and names none (R141):

- **One image,** the `Dockerfile`, with its base images pinned by digest (R-LOCK reads them). It is started as the app and, *(if E4)* with another command, as the worker. The worker ends with an error when the database goes away, so a host starts it again.
- **A release step** that the host runs before a new version starts. Two at once wait in line, it gives up rather than hold up the live site behind a busy table, and when it fails the old version stays. A server of a version whose release step hasn't run says that it isn't healthy, so a host sends nobody there. On a version older than the database it changes nothing, which is what going back is.
- **A first login** on the live site, and a new password for who forgot theirs: `add_person`. It makes the password up and prints it once.
- **Several servers** from the first day: sessions, files, jobs and the count of wrong passwords are in the database. The count is by the visitor's own address, as the host's proxy gives it (`CLIENT_IP_HEADER`, `PROXY_COUNT`).
- **Two versions at once.** During a release a page may ask the other version for its script: that is a 404 and not a page, and `frontend/public/reload.js` loads the page again.
- **`make try-image`** builds the image and does here what a host does: a release twice at once, two servers and the worker, a first login, wrong passwords, a stop. It isn't part of `make verify-full`, since it needs minutes and the network.
- **`docs/deploy.md`** says what the host must do, how to choose one from its documentation as it is that day, which steps are the owner's, what a change must leave for the version before it, and when one server isn't enough. An agent writes that host's files once the owner chose.

**Not written:** files for Railway, AWS, Google Cloud, Vercel or any other host, since they change within months (Railway's own settings file stopped working for new services on 1 January 2027), and hosts bring their own agent plugins. Nor separate services: one app with separate modules runs on as many servers as it needs, and a module can be split out later.

## Who looked at a sensitive record

*(if B2 has health or children's data; R116.)* A table about a person is a `SensitiveModel`, and the app writes down by itself who was shown which of its rows, when and through which route, before the answer leaves. If it can't be written, nothing is shown. The lines hold ids only, and the database refuses to change or delete one. `make seen` reads them.

- **No feature has to remember it.** It is written where Django makes a row, so a row reached through another table, a prefetch or a streamed answer is noted too. A query that gives back loose columns, which can't be tied to a record, is refused; so are the least and the greatest of a column, which are somebody's own. Counts, sums and ids pass. For numbers about a group there is `unnamed("why")`, which leaves one line with the reason.
- **A forgotten table is found.** Django's own checks and `make verify` stop a table that links to a sensitive one, is one user's own, or has a column such as a date of birth, and isn't marked. It may say `not_sensitive = "why"`.
- **Not seen:** jobs, commands and the database's own console; a thread a request starts; rows cached for the next request; database views, a `RawSQL()` part and raw SQL with the table's name in quotes; a streamed answer from an `async` generator. A line says what the app read for somebody, not what they looked at on the screen.

## The screen map (fixes the pilot's UI breakage)

The pilot's 60 link, tab and stale-label fixes came from having no single source of truth.

- **`nav.ts` lists every screen once:** its label, link, the roles that see it, its tabs, and the entity it's the canonical page for.
- **The page of one thing, such as one order, is a screen like any other** (R113). Its address holds a `$` (`/orders/$orderId`), it names the screen it is reached from (`under`), and no menu shows it. It has its own roles, states and guard, the server knows it by its id, its breadcrumb leads back, and the menu keeps the screen it came from lit. An address that is written out in the map comes first: `/orders/new` is never the order called "new". Another order is another page: nothing typed on the first one stays on the second.
- **Any page can belong to a screen in the same way** (R113). `/orders/new` with `under: "orders"` is in no menu, so the menu holds the places people start from and not every form. A page and the screen it is under share at least one role.
- **Menus, tabs, breadcrumbs and route guards are all built from it.** No label or path is written anywhere else.
- **One canonical page per entity,** reached only through `links.ts`.
- **Every page can be reached** (R113). The check walks the app as a person would: from the shell, the public pages and the screens in a menu, through the links that the files of each page really use, to the next. A page it never gets to fails, and the message says where its only link sits: in a component no page shows, on the page itself, or on a page nobody reaches either. A page that opens from outside, such as from an email, says so: `openedFrom: "the order email"`.
- **Nothing is left over** (R113). A file of `src/features` or `src/shared` that no page uses, a link helper that goes to no page or that nothing uses, and a route file that isn't in the map each fail. So does a list whose route file hides the pages under it, `orders.tsx` beside `orders.$orderId.tsx`: the scaffold writes `orders.index.tsx`.
- **An old address still opens** (R118). A screen that moved, or that took another's place, names the addresses people may have saved: `movedFrom: ["/stock/$productId"]`. They lead on with their numbers, search and hash as they were, also for somebody who signs in first. The check fails when an old address is a page now, is named twice, or hasn't the same `$` parts as the new one.
- **`make screens <name>`** lists every screen and link that points to a screen, and the pages under it, for the impact list in the task flow.
- **The server enforces the same role map.** Hiding a menu item isn't protection.
- **A saved address opens its own screen.** Somebody who is signed out signs in first and then lands there, or on their own home if the screen isn't one of theirs.
- **Back returns to the place in a list,** not to its top, up to a day later (R113). After the browser loads the app anew it starts at the top.
- **An open screen keeps itself up to date:** it asks the server again every 30 seconds while somebody looks at it, and at once when they come back to it, since other people change the same data meanwhile (R111). A hidden tab doesn't ask. When that fails, what was shown stays, with a line that it may be out of date. One place sets it, `app/queryClient.ts`; a query too heavy for it opts out.

## The two pages every session reads

**`AGENTS.md`** is the one page: what this is, where things are, the few commands, how to work (section 08). Seeded, and then the team's. A line earns its place only when a capable newcomer would get it wrong without it. Research found generated repository overviews don't help and add over 20% cost, and in our own test the one page did as well as the long version at under a third of the price (`docs/research/opus-5-6.md`).

**`docs/facts.md`** holds the answers that change what an agent does: who decides and who merges, the ask-first list, what only the owner does, what is at stake and what that adds, and the nevers. Owned: it is written from the profile, stays within 40 lines and 4,000 characters, and the checks fail on a hand edit. No other page repeats a fact it holds.

Each module's `AGENTS.md` holds only traps the code can't tell, and names `make context MODULE=<m>`.

## Spec pages

Each module's `docs/spec/<module>.md` is written filled from the interview, not blank, so an agent finds the answer before it asks: its purpose (`Purpose: unknown` until someone says), who uses it and where that came from, its part in the first flow (kept apart: starts it, takes part, or "possibly involved (unconfirmed)"), who named it critical, the nevers that touch it, and "Current behaviour set by agents" for picks (section 08). An owner's answer is never shown as more than they said.

## `docs/data-safety.md` *(if B2)*

Written once from the answer to B6 (section 03), then the team's. It holds the owner's answer word for word, then: what we hold and where, what is encrypted and how, who holds the keys, who can see what, how long it is kept, how it is deleted, which outside services receive it, and what is not decided yet.

It says only what is true of a new repo. HTTPS is set in the production settings. What the host does (disk and backup encryption, the link to the database) reads "not checked yet" until somebody looked, and a point nobody decided reads "Not decided yet". A default is never shown as the owner's own choice.

- **What this protects, and what it doesn't,** in plain words. At the basics, a copy of the database that gets out can be read. With the extra locks it shows scrambled text in the locked fields, and someone who takes over the running app, or staff with access to the keys, can still read everything. At neither level may anyone tell a customer that the team can't read their data. Where only the customer holds the key, the page says what stops working, and that a break-in which changes the site itself can still take the key.
- **Using the data to improve the product:** not decided by default, and until the owner decides, the data isn't used that way. If yes: from a separate copy without names, contact details and ID numbers; free text is checked too; rare combinations can still point to a person; the customer's contract and the consent text say so first. Building doesn't wait for it.

What the two higher levels add reads "to build with the first such field", with short notes for the agent that builds it: one module locks and unlocks, a well-known library, a data key per organisation locked by a master key, the key's version stored with the value, a made-up key in development, and the keys backed up before the first real data.

## `make dev` and `make db-reset`

- `make dev` ends with the app's address and a demo login per role.
- `make db-reset` throws away this folder's own local database, after the person types its name in a terminal. It refuses an agent, another project's or folder's container, a remote Docker and production settings, and says why.

## The Node + React pack (R134)

The same repo with its back end in Node and TypeScript (`packs/node-react/`), for an owner whose team knows that better. Nobody is asked: the interview starts with Django, and takes this pack when the owner's own words call for Node or TypeScript. The front end, the pages, the commands, the rules and the borders are the same, and so is the shape of a feature: `endpoint.ts`, `schemas.ts`, `service.ts`, `logic.ts`, `tests/`. What stands in for what:

| Need | Django pack | Node pack |
|---|---|---|
| Language | Python 3.13, pyright | TypeScript on Node 24, which runs it as it is: no build step; `tsc`, typed ESLint |
| API and its contract | Django Ninja | Fastify, with Zod for what goes in and out; the OpenAPI schema is made from it |
| Database | Django's ORM | Drizzle, whose queries read as SQL |
| Migrations | Django's | Numbered SQL files, written from the change in `tables.ts` and run by a small runner; `ANSWER=orders.note=remark` says that something was renamed, and `ANSWER=merged`, after a merge, that the SQL files have it all already |
| One organisation's rows | A manager that refuses an unscoped query | Postgres row level security: inside `scoped(...)` the app is a role that sees only that organisation, raw SQL included |
| Transactions | `transaction.atomic()` | `scoped` and `unscoped` open one, and every function that reads or writes is given its `db` |
| Background jobs *(if E4)* | Procrastinate | pg-boss, also in Postgres, also queued in the change's own transaction |
| Sign-in | django-allauth | A small module of its own: a session cookie, scrypt, a limit on tries; the same addresses for the front end |
| Tests | pytest | Vitest, each test in a transaction that is rolled back |
| Borders | import-linter | The repo's own TypeScript reads each import, held against the same `architecture/layers.toml` |
| Commands and checks | Python, run by uv | The same: Rekha's tools are Python in a repo of any stack |

Django's admin has no stand-in. No rule is dropped: each has a check here too, proved by its planted violation (section 05's table names Django's tools).

## An app that exists (R128)

`/rekha:adopt` (section 02) gives an app that is already there what an agent can't read from its code, and a check of what each change adds. It doesn't turn the app into a Rekha repo: layout, commands, tests, CI and language stay as they are, and no pack is needed.

| Rekha's own files | What they are |
|---|---|
| `.rekha/setup.json` | The facts and the owner's answers; everything below follows from it (section 13) |
| `docs/facts.md` | Who decides, ask first, what is at stake, the nevers and how each is kept |
| `docs/decisions/` | Its rules, and the first decision with the owner's words; then the team's. Numbers go on from the app's own. Not written where the app has a page or folder of its own for decisions: a yes counts there: one new row, bullet, paragraph or section that names who decides, quotes them and gives the file's path. What stood there before is no new yes, also when it was edited, laid out again or moved |
| `.claude/guard/` | The guard of section 05. It has no `.py` in its name, since an app's linters read every `*.py` |
| `.rekha/check`, `checks.pyz`, `checks.json` | The checks, as one file that Python 3.10 or `uv` runs; none of it shows up in the app's searches, linters or tests |
| `.github/workflows/rekha.yml` | The same check on each pull request. Not written where the app's checks run on another host |

**A few lines in the app's own files,** marked where the format allows it, and added once: `AGENTS.md` (or the one page the app has), `CLAUDE.md`, `.claude/settings.json`, and the settings of Codex, Cursor or Gemini where the team uses them. Everything else in those files stays as it was. An entry the app has keeps its value.

**No Makefile, git hooks or planning tools,** and no list of old violations to look after. Each was left out because nothing in the trial needed it (R106). What was tried: `docs/research/existing-apps.md`.

## What `init` does not write

- Secrets or `.env` values. `deploy.md` lists the variable names; the owner sets the values in the host.
- Product features beyond the first module and feature shells.
- A deploy pipeline, or any file of a host's own. The `Dockerfile` and `docs/deploy.md` are for all of them.
