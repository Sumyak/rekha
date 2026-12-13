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
| Database | PostgreSQL 17 in Docker, tests on the same | Triggers work in tests; **each worktree gets its own database name and port** |
| Background jobs *(if E4)* | Procrastinate (jobs in Postgres) | No Redis; proven in the first user's pilot. Jobs are declared through one `core` helper, so moving to Django 6's `django.tasks` later changes one file (R017) |
| Sign-in | django-allauth, headless browser mode (session cookie + CSRF); Google etc. per E2 | React only shows buttons; no tokens in the browser; one domain, no CORS |
| Frontend | React + TypeScript + Vite, TanStack Router and Query, Tailwind, shadcn/ui | Typed links: a broken link is a compile error |
| API client | `@hey-api/openapi-ts` with TanStack Query hooks, **exact version pinned** (still 0.x, frequent breaking changes) | A backend change breaks the frontend build, not production |
| Frontend lint | ESLint with typed rules and `eslint-plugin-boundaries`, Prettier. **Pin TypeScript 6 for typed lint** (TypeScript 7 ships no API for typescript-eslint) | Type-aware rules and boundary zones with fix messages. Biome also has custom rules (GritQL) but not the boundary and typed coverage |
| Fakes | A real and a fake adapter per outside service; MSW fakes the API on the frontend | Tests and local runs work offline |
| Frontend tests | Vitest + Testing Library; Playwright with aria snapshots and axe | The agent can run and see the app |
| Production | Django serves the built React app | One service, one domain, one deploy |
| Commands | `make` | One list for people, agents and CI |

## The tree

```
AGENTS.md                  short map (below); CLAUDE.md = @AGENTS.md
Makefile                   setup · dev · verify-fast · verify · verify-full · api · new-module · new-feature · screens · decision · fix
docker-compose.yml         Postgres only; database name and port derived per worktree
.rekha/                    profile.json · manifest.json (owned vs seeded files)
architecture/layers.toml   the layer map as data; drives both backend and frontend boundary checks; marks critical modules
tools/guard/               hook logic, agent-neutral (section 05)
docs/
  product.md · glossary.md · rules.md · design.md · deploy.md
  decisions/               one file per decision, id from `make decision`
  spec/<module>.md         behaviour, the source of truth
  plans/active/, plans/done/
  research/                *(if B4)* one evidence folder per AI prompt change: README, script, results
  handoffs/                notes passed between sessions; parked.md: questions parked (remind, never block)
backend/
  config/settings/{base,local,test,production}.py · config/env.py (only file that reads env)
  modules/
    core/                  clock, adapter base, jobs, events
    accounts/              users, roles (A2), sign-in, demo logins per role for seed data
    ai/                    *(if B4)* the only caller of AI providers; prompts/<job>/v<N>.md; eval cases
    <module>/              shape below
  tests/rules/ · tests/architecture/
  seed.py                  made-up demo data; a fixture restores it after browser tests
frontend/
  src/
    app/routes/            TanStack Router file routes; routeTree.gen.ts committed and checked
    app/nav.ts             THE screen map: every screen's id, label, link, roles, tabs, canonical entity
    shared/links.ts        one link helper per entity (patientLink(id)); raw paths banned elsewhere
    shared/api/            the generated client (never edited)
    shared/ui/             shared components
    features/<feature>/    shape below
    lib/config.ts          only file that reads env
  e2e/                     Playwright: one flow per role, the per-role menu snapshots, screenshot helper
.claude/  settings.json · hooks/ (thin shims calling tools/guard) · agents/ · skills/ (task, report, design)
.github/  workflows/verify.yml · workflows/nightly.yml · pull_request_template.md · CODEOWNERS
.pre-commit-config.yaml · .pre-push hook
```

## The same shape everywhere

`make new-module` and `make new-feature` create these. They are scripts, not skills, because skills are often never opened.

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
