# Django + React pack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `rekha render` with the `django-react` pack writes a repo that installs from scratch and passes `make verify` first time: the Makefile and verify ladder, a Django backend, a React frontend, the screen map, seed data, docs and AGENTS.md.

**Architecture:** `packs/django-react/` holds `pack.toml`, `files.toml` and Jinja templates. The rendered app is a modular monolith of feature folders (section 04). Rule checks (plan 03), guards and `.claude/` (plan 04), skills (plan 05) and health (plan 06) plug into the tree this plan writes; this plan leaves their hooks open as data files (`tools/verify_steps.toml`).

**Tech Stack:** Rendered repo: Python 3.13, Django 5.2 LTS, Django Ninja, django-allauth (headless), PostgreSQL 17 in Docker, Procrastinate *(if E4)*, uv, ruff, pyright, pytest + pytest-django, time-machine; Node 24 LTS, pnpm, React 19, TypeScript 6, Vite, TanStack Router and Query, Tailwind 4, shadcn/ui, `@hey-api/openapi-ts` (exact pin), ESLint (typed) + Prettier, MSW, Vitest + Testing Library, Playwright + axe.

**Spec:** `docs/spec/04-repo-it-writes.md` (all), `05-enforcement.md` (verify ladder, time budgets, dependency settings), `06-extension.md` (pack contract), `13-file-formats.md` (`pack.toml`, `layers.toml`); overview SQ1–SQ3, SQ7, SQ9, SQ15, SQ20.

## Global Constraints

- The `make` targets are exactly: `setup`, `dev`, `worker` *(if E4)*, `agent`, `fix`, `lint`, `typecheck`, `test`, `verify-fast`, `verify`, `e2e`, `verify-full`, `api`, `health`, `screens`, `decision`, `add-dep`, `new-module`, `new-feature`, `new-screen`, `new-adapter`, `new-migration`, `new-job` *(if E4)*, `new-ai-job` *(if B4)*. No others.
- "Nothing is read from `.env` files": the Makefile derives the database name and port from the worktree's folder name and passes them as plain variables.
- Only `backend/config/env.py` and `frontend/src/lib/config.ts` read the environment.
- Versions: Python 3.13, Django 5.2, PostgreSQL 17, Node 24, React 19, TypeScript 6, Tailwind 4; `@hey-api/openapi-ts` pinned to an exact version.
- Module shape and frontend feature shape exactly as section 04's two tables. Frontend imports go shared → features → app; no feature imports another; no barrel files.
- Wiring is explicit: direct imports and registration, no dependency-injection container.
- AGENTS.md has section 04's six parts and stays under 100 lines; no architecture overview, no version list.
- `init` writes no secrets or `.env` values, no features beyond the first module and feature shells, no deploy pipeline.
- Time budgets: `verify-fast` under 1 minute, `verify` under 10 minutes.
- Seed data is made up; demo emails use the reserved domain `example.test`.
- R010, R006, no cost figures. Branch `v0-02-pack`.

## Review Focus

1. **Odd worktree folder names.** A folder called `my app (2)`, a 90-character name, or two names that hash to the same port still give a valid database name and a clear message on a port clash. → T1 `test_worktree_env_*`.
2. **Docker isn't running, or the port is taken.** `make setup` and `make dev` say "start Docker" or name the variable to change, not a traceback. → T1 `test_setup_explains_docker_down`.
3. **`make api` on a broken backend.** If the schema export fails, the old client stays and the command fails; an empty client is never written. → T5 `test_api_failure_keeps_old_client`.
4. **One role, or many.** A product with a single role, or six, still gets a home screen per role, a demo login per role and a valid `nav.ts`. → T6 `test_nav_for_one_and_six_roles`, T7 `test_seed_one_login_per_role`.
5. **Seed against the wrong database.** `seed.py` refuses when the environment is `production`. → T7 `test_seed_refuses_production`.

## The loop for a template task

Product code lives in templates, so "test first" has two layers:

1. **A static test in Rekha's repo** (`tests/pack/`): render `tests/fixtures/profiles/min-low.json` and `full-high.json` to a temp folder and assert on the files. Fast, no install.
2. **The rendered repo's own tests** (`backend/**/tests/`, `*.test.ts`): written as templates before the code they test. `tests/pack/conftest.py` gives a session fixture `rendered(profile_name) -> Path` and a marker `@pytest.mark.sample` for tests that install and run inside the rendered tree (Docker needed; run with `uv run pytest -m sample`).

A task is green when both layers pass for both fixture profiles.

---

## File structure

```
packs/django-react/pack.toml · files.toml
packs/django-react/templates/
  Makefile.j2 · docker-compose.yml.j2 · pyproject.toml.j2 · package.json.j2 · pnpm-workspace.yaml.j2 · renovate.json.j2 · .gitignore
  tools/{verify.py,verify_steps.toml.j2,setup.py,worktree_env.py,screens.py,api.py,scaffold/*.py}
  architecture/layers.toml.j2
  backend/…  frontend/…  docs/…  AGENTS.md.j2 · CLAUDE.md · NOTICE.md.j2
tests/pack/{conftest.py,test_*.py}
```

---

### Task 1: Pack manifest, Makefile, verify ladder, setup, worktree variables

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `packs/django-react/pack.toml`, `files.toml`, `templates/Makefile.j2`, `templates/tools/{verify.py,verify_steps.toml.j2,setup.py,worktree_env.py}`, `templates/docker-compose.yml.j2`, `templates/.gitignore`
- Test: `tests/pack/conftest.py`, `tests/pack/test_makefile.py`, `tests/pack/test_verify_ladder.py`, `tests/pack/test_worktree_env.py`

**Interfaces:**
- Consumes: `render`, context keys (overview).
- Produces:
  - `pack.toml`: `detect`, `requires = ["uv","node","pnpm","docker","gh"]`, `flags`, `[commands]` (one line per target), `[versions]` (exact pins for every direct dependency and tool), `[capabilities.*]` tables (filled by plan 03).
  - `tools/worktree_env.py`: `derive(folder_name: str, taken_ports: set[int] = frozenset()) -> Env(db_name: str, db_port: int, web_port: int, compose_project: str)`; prints `KEY=value` lines for the Makefile. `db_name` = `app_` + slug cut to 40 characters + 6 hex of a hash; ports = 5500 and 8100 + `hash % 400`.
  - `tools/verify_steps.toml`: `[[step]] id, run (argv list), levels (subset of fast|verify|full), paths (globs that make the step relevant in fast mode), cwd`. Plans 03 and 04 add steps here through their own `when`-gated template blocks.
  - `tools/verify.py [--fast|--full] [--base REF]`: runs the steps for the level, in order, stops at the first failure, prints each step's time, appends one line to `.rekha/logs/verify.jsonl`. `--fast` keeps only steps whose `paths` match files changed against the merge base with `origin/main` plus uncommitted files, and runs tests only for changed modules.
  - `tools/setup.py`: installs locked; creates a lockfile only when none exists (SQ3); starts Postgres; migrates; installs git hooks if `.pre-commit-config.yaml` exists.

- [ ] **Step 1: Write the failing tests**

```python
BASE = ["setup","dev","agent","fix","lint","typecheck","test","verify-fast","verify","e2e","verify-full","api","health","screens","decision","add-dep","new-module","new-feature","new-screen","new-adapter","new-migration"]
def test_targets_are_exactly_the_spec_list():
    assert make_targets(rendered("min-low")) == sorted(BASE)
    assert make_targets(rendered("full-high")) == sorted(BASE + ["worker", "new-job", "new-ai-job"])
def test_makefile_never_reads_env_files(): assert ".env" not in (rendered("min-low")/"Makefile").read_text()
def test_pack_commands_cover_every_target(): assert set(pack.commands) == set(BASE) | {"worker","new-job","new-ai-job"}
def test_pack_versions_are_exact_pins(): assert all(re.fullmatch(r"\d+\.\d+(\.\d+)?", v) for v in pack.versions.values())

def test_worktree_env_is_stable_and_distinct():
    assert derive("shop") == derive("shop") and derive("shop").db_port != derive("shop-task-12").db_port
@pytest.mark.parametrize("name", ["my app (2)", "x" * 90, "données", "-"])
def test_worktree_env_odd_names(name):
    e = derive(name); assert re.fullmatch(r"[a-z][a-z0-9_]{0,62}", e.db_name) and 5500 <= e.db_port < 5900
def test_worktree_env_port_clash_moves_to_next_free(): assert derive("shop", taken_ports={derive("shop").db_port}).db_port not in {derive("shop").db_port}

def test_ladder_levels(): ...           # fast ⊂ verify ⊂ full; verify has makemigrations-check and api-drift; only full has e2e and slow
def test_fast_mode_skips_steps_whose_paths_did_not_change(): ...
def test_verify_logs_one_line(): ...    # {"ts","level","seconds","ok","head"}
def test_first_failing_step_stops_and_is_named(): ...
def test_setup_explains_docker_down(): ...      # fake `docker` exiting 1 → message contains "Start Docker"
def test_setup_locks_only_when_no_lockfile(): ...
```

- [ ] **Step 2: Run, expect FAIL.** `uv run pytest tests/pack -q`
- [ ] **Step 3: Implement.** `tools/*.py` are stdlib-only and copied, not rendered; their settings come from `verify_steps.toml`. Base steps: `format` (ruff format --check, prettier --check), `lint` (ruff, eslint), `types` (pyright, tsc), `migrations` (`manage.py makemigrations --check --dry-run`), `api-drift`, `decisions` (`tools/decision.py check`), `unit` (pytest, vitest), `e2e`, `slow`. `verify-full` runs `unit` in parallel shards, each with its own database name from `derive(folder + "-shard-N")`.
- [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: manifest, Makefile, verify ladder, setup, per-worktree database and port"`

---

### Task 2: Backend base

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create under `templates/backend/`: `manage.py`, `config/{urls,api,asgi,wsgi}.py`, `config/env.py`, `config/settings/{base,local,test,production}.py`, `modules/core/{api,clock,adapters,events,AGENTS.md,CLAUDE.md}`, `modules/core/jobs.py.j2` *(if E4)*, `modules/core/tests/test_{clock,adapters,events,jobs}.py`, `conftest.py`; `templates/pyproject.toml.j2`
- Test: `tests/pack/test_backend_base.py`

**Interfaces:**
- Produces (rendered repo): `modules.core.api`: `now() -> datetime` (aware, UTC), `today() -> date`, `Adapter` (base class: `name`, `timeout_s`, a `fake()` classmethod every subclass must define), `notify(event: str, **payload) -> None` and `subscribe(event: str)` (in-process, synchronous), `job(*, queue="default")` *(if E4; wraps Procrastinate so R017's later move touches one file)*; `config.env`: `env.str/int/bool/list(name, default=…)`, the only reader of `os.environ`; `config.api.api` (the `NinjaAPI`); `manage.py export_openapi_schema`.

- [ ] **Step 1: Write the failing tests** (rendered-repo tests first, as templates; then the static test)

```python
# templates/backend/modules/core/tests/test_clock.py
def test_now_is_aware_utc_and_moves_with_time_machine(time_machine): ...
# test_adapters.py
def test_adapter_without_fake_cannot_be_defined(): ...
# tests/pack/test_backend_base.py
def test_only_env_py_reads_os_environ():
    assert files_containing(rendered("min-low")/"backend", "os.environ") == ["config/env.py"]
def test_jobs_helper_only_with_e4():
    assert not (rendered("min-low")/"backend/modules/core/jobs.py").exists()
    assert (rendered("full-high")/"backend/modules/core/jobs.py").exists()
def test_tests_use_postgres_not_sqlite(): ...
@pytest.mark.sample
def test_backend_tests_pass(): assert run(rendered("min-low"), "make", "test").returncode == 0
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** Settings take the database name and port from the variables `worktree_env.py` prints. `production.py` serves the built React app (one service, one domain). · [ ] **Step 4: Run, expect PASS** (static and `-m sample`).
- [ ] **Step 5: Review (Opus), commit.** `git commit -m "Pack: backend base (settings, env, core module)"`

---

### Task 3: Accounts, roles and sign-in

**Build:** Opus · **Review:** Fable

**Files:**
- Create under `templates/backend/modules/accounts/`: `api.py`, `models.py.j2`, `roles.py.j2`, `adapters.py`, `signin/{endpoint,service,schemas}.py`, `tests/…`, `migrations/0001_initial.py.j2`, `AGENTS.md`, `CLAUDE.md`
- Test: `tests/pack/test_accounts.py`

**Interfaces:**
- Consumes: `roles` (A2), `answers.E3`.
- Produces: `accounts.api`: `Role` (a `StrEnum` with one member per A2 role), `require_role(*roles: Role)` (Ninja auth callable: 401 without a session, 403 for the wrong role), `current_user(request) -> User`, `ROLE_SCREENS: dict[Role, list[str]]` (screen ids, generated from the same data as `nav.ts`, T6), `Organisation` *(if E3)*. `GET /api/accounts/me` returns `{id, role, screens}`. allauth headless in browser mode (session cookie + CSRF); email and password only (E2's default).

- [ ] **Step 1: Write the failing tests**

```python
# rendered: modules/accounts/tests/test_roles.py
def test_me_requires_a_session(client): assert client.get("/api/accounts/me").status_code == 401
@pytest.mark.parametrize("role", list(Role))
def test_each_role_gets_only_its_screens(client_as, role): ...
def test_wrong_role_is_403_not_404(client_as): ...
def test_signin_sets_a_session_cookie_and_no_token_in_the_body(client): ...
def test_csrf_is_required_on_post(client): ...
# tests/pack/test_accounts.py
def test_role_enum_matches_a2(): ...        # min-low and full-high
def test_organisation_model_only_with_e3(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: session and CSRF settings, no tokens in the browser, production cookie flags), commit.** `git commit -m "Pack: accounts, roles, sign-in"`

---

### Task 4: Module shape, scaffolds, layer map, AI and jobs variants

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `templates/tools/scaffold/{new_module,new_feature,new_adapter,new_migration,new_job,new_ai_job}.py`, `templates/tools/scaffold/shapes/…`, `templates/architecture/layers.toml.j2`, `templates/backend/modules/ai/…` *(if B4)*, `templates/backend/tests/{rules,architecture}/__init__.py`, `templates/docs/spec/module.md.j2`
- Modify: `packs/django-react/files.toml`
- Test: `tests/pack/test_scaffolds.py`, `tests/pack/test_layers.py`

**Interfaces:**
- Consumes: `modules` (SQ1).
- Produces: `make new-module NAME=x [ABOVE=y]`, `make new-feature MODULE=x NAME=y`, `make new-adapter MODULE=x NAME=y`, `make new-migration MODULE=x`, `make new-job MODULE=x NAME=y`, `make new-ai-job NAME=y`. `new_module.create(root, name, layer_index) -> list[Path]` writes section 04's module shape (`api.py`, `models.py`, `adapters.py`, `AGENTS.md`, `CLAUDE.md` = `@AGENTS.md`, `tasks.py` if E4), adds the module to `layers.toml` and `INSTALLED_APPS`, and writes `docs/spec/<name>.md`. `new_feature` writes `endpoint.py`, `service.py`, `logic.py`, `schemas.py`, `tests/test_logic.py` (an input → output table). The render calls the same `create` functions for every module in `modules.layers` and for `modules.first_feature` (SQ7), so scaffolded and rendered shapes can't differ. `architecture/layers.toml` as section 13 (`layers`, `critical`, `public_api = "api.py"`); the pack's own `accounts` and `core` (and `ai` if B4, directly above `core`) are appended at the bottom.
- AI module *(if B4)*: `ai/api.py` (the only importer of provider packages), `prompts/<job>/v<N>.md`, `eval_cases/<job>.json`, `live.toml`, `evals/` (formats: overview).

- [ ] **Step 1: Write the failing tests**

```python
def test_rendered_modules_equal_scaffolded_modules(tmp_path): ...     # render vs `make new-module` on an empty tree: same files
def test_module_shape_matches_section_04(): assert names(module) >= {"api.py","models.py","adapters.py","AGENTS.md","CLAUDE.md"}
def test_feature_shape_matches_section_04(): ...
def test_every_agents_md_has_its_claude_stub(): assert all((p.parent/"CLAUDE.md").read_text().strip() == "@AGENTS.md" for p in agents_files)
def test_layers_toml_matches_profile_and_section_13(): ...
def test_new_module_refuses_bad_or_taken_names(): ...                 # exit 2, message says the fix
def test_ai_module_only_with_b4(): ...
def test_tasks_py_and_new_job_only_with_e4(): ...
@pytest.mark.sample
def test_scaffold_then_verify_passes(): ...   # new-module + new-feature + new-migration, then `make verify`
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: module and feature shapes, scaffolds, layer map"`

---

### Task 5: Frontend base, API client, sign-in calls

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create under `templates/frontend/`: `package.json.j2`, `vite.config.ts`, `tsconfig*.json`, `eslint.config.js.j2`, `.prettierrc`, `index.html`, `src/main.tsx`, `src/lib/config.ts`, `src/shared/api/` (generated, committed), `src/shared/auth.ts`, `src/shared/auth.test.ts`, `src/shared/ui/` (shadcn/ui base: Button, Input, Field, Table, Dialog, Skeleton, EmptyState, ErrorState), `src/styles/theme.css` (Tailwind 4 `@theme` tokens), `src/test/{setup.ts,msw.ts}`; `templates/pnpm-workspace.yaml.j2`; `templates/tools/api.py`
- Test: `tests/pack/test_frontend_base.py`

**Interfaces:**
- Produces: `make api` = `tools/api.py`: export the schema to a temp file, run openapi-ts into a temp folder, and replace `src/shared/api/` only if both succeed; `tools/api.py --check` exits 1 when the committed client differs (the `api-drift` step). `shared/auth.ts`: `signIn(email, password)`, `signOut()`, `session()`, each sending the CSRF header to `/_allauth/browser/v1/…`. `lib/config.ts` is the only reader of `import.meta.env`. Vite proxies `/api` and `/_allauth` to Django.

- [ ] **Step 1: Write the failing tests**

```python
def test_openapi_ts_is_an_exact_pin(): assert re.fullmatch(r"\d+\.\d+\.\d+", pkg["devDependencies"]["@hey-api/openapi-ts"])
def test_typescript_is_6(): assert pkg["devDependencies"]["typescript"].startswith("6.")
def test_only_config_ts_reads_import_meta_env(): ...
def test_no_barrel_files(): assert not list((fe/"src").rglob("index.ts"))
def test_api_failure_keeps_old_client(tmp_path): ...    # fake export exits 1 → folder unchanged, exit 1
@pytest.mark.sample
def test_api_check_is_clean_after_render(): assert run(repo, "uv", "run", "python", "tools/api.py", "--check").returncode == 0
@pytest.mark.sample
def test_frontend_lint_types_and_unit_tests_pass(): ...
```
`auth.test.ts` (rendered): sign-in posts to the allauth URL with the CSRF header; a 401 gives a typed error; nothing is put in `localStorage`.

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: frontend base, generated API client, sign-in calls"`

---

### Task 6: The screen map

**Build:** Sonnet (use the `impeccable` skill for the shell) · **Review:** Opus (keyboard paths, contrast, 44 px targets, screenshots at 390 and 1280 px)

**Files:**
- Create under `templates/frontend/src/`: `app/nav.ts.j2`, `shared/links.ts.j2`, `app/routes/{__root,index,sign-in}.tsx`, `app/routes/<role>.home.tsx.j2` (one per role), `app/routes/<first feature>.tsx.j2`, `app/routeTree.gen.ts`, `app/shell/{Menu,Tabs,Breadcrumbs,guard}.tsx`, `features/<first_feature>/{View.tsx,use<Name>.ts,logic.ts,logic.test.ts}.j2`; `templates/tools/screens.py`, `templates/tools/scaffold/new_screen.py`
- Test: `tests/pack/test_screen_map.py`

**Interfaces:**
- Produces:
  ```ts
  export type ScreenState = "loading" | "empty" | "error";
  export type Screen = { id: string; label: string; to: RoutePath; roles: Role[]; tabs?: { id: string; label: string; to: RoutePath }[]; canonicalFor?: Entity; homeFor?: Role[]; states: ScreenState[] };
  export const screens: Screen[];
  ```
  `links.ts`: one helper per entity (`orderLink(id)`), the only place a path string is built. Menu, tabs, breadcrumbs and route guards read `screens`; no label or path is written elsewhere. `tools/screens.py <name>` prints every screen and every `links.ts` helper use that points to `<name>`. `make new-screen NAME=x ROLES=a,b [ENTITY=y]` writes the route, the `nav.ts` entry, the `links.ts` helper and the state stubs. A build step writes `backend/modules/accounts/role_screens.json` from `nav.ts`; `accounts.ROLE_SCREENS` (T3) loads it, so server and menu share one map.

- [ ] **Step 1: Write the failing tests**

```python
def test_nav_for_one_and_six_roles(): ...          # every role has exactly one homeFor screen; ids unique
def test_labels_and_paths_appear_only_in_nav_and_links(): ...
def test_screens_command_lists_screens_and_links(): ...
def test_new_screen_writes_route_nav_entry_link_and_states(): ...
def test_role_screens_json_matches_nav(): ...
@pytest.mark.sample
def test_frontend_builds_and_route_tree_is_fresh(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Opus, with screenshots), commit.** `git commit -m "Pack: screen map, links, shell, new-screen scaffold"`

---

### Task 7: Seed data, browser tests, screenshot helper

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `templates/backend/seed.py.j2`, `templates/backend/tests/test_seed.py`, `templates/frontend/playwright.config.ts`, `templates/frontend/e2e/{fixtures.ts,first-flow.<role>.spec.ts.j2,screenshot.ts}`
- Test: `tests/pack/test_seed_e2e.py`

**Interfaces:**
- Produces: `python backend/seed.py` (idempotent; one demo login per role, `<role>@example.test`, one shared demo password constant; refuses when `ENVIRONMENT=production`); `seed.restore()` used by a Playwright global fixture after each spec file, so browser tests never leave seeded rows wiped. `e2e/fixtures.ts`: `test` extended with `asRole(role)`; `screenshot(page, name)` saves at 390 and 1280 px (SQ20), order set by F2. `make e2e` = Playwright against a server started on the worktree's ports. First-flow specs are placeholders: sign in as the role, land on its home screen.

- [ ] **Step 1: Write the failing tests**

```python
def test_seed_one_login_per_role(): ...
def test_seed_refuses_production(): ...
def test_seed_twice_changes_nothing(): ...
def test_one_flow_spec_per_role(): ...
def test_screenshot_widths_and_order_follow_f2(): ...     # both → [390, 1280]; desktop → [1280, 390]
@pytest.mark.sample
def test_make_e2e_passes_and_seed_is_restored(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: seed data, browser tests, screenshot helper"`

---

### Task 8: AGENTS.md, docs, dependency settings

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `templates/AGENTS.md.j2`, `templates/CLAUDE.md`, `templates/docs/{product.md.j2,glossary.md,deploy.md.j2,cleanup.md,parked.md,handoffs/learned.md,plans/active/.gitkeep,plans/done/.gitkeep}`, `templates/docs/research/README.md` *(if B4)*, `templates/renovate.json.j2`
- Modify: `templates/pyproject.toml.j2` (uv `exclude-newer`, `no-build` at High), `templates/pnpm-workspace.yaml.j2` (`minimumReleaseAge`, `onlyBuiltDependencies`)
- Test: `tests/pack/test_agents_md.py`, `tests/pack/test_dependency_settings.py`

`NOTICE.md.j2` already exists from plan 05 T1 (vendored credits): add the pack's own credits to it, don't recreate it.

**Interfaces:**
- Consumes: `derived.ask_first`, `derived.dep`, `rules`, `answers.A1`.
- Produces: `AGENTS.md` (seeded) with section 04's six parts in order: "What this is" (A1's first two lines), "Commands" (the targets; "run these, never the bare tools"), "Who decides, and ask first", "When you do X, read Y" (when `flags.has_ui`, one line: UI work → the `design` skill; Impeccable is written guidance only, never run its installer, launcher or scripts, R026), "Traps" (empty), "Never" (the first five rules by: nevers first, then default rules in table order; then a pointer to `docs/rules.md`). Every doc has front matter `last_verified: <created>`. `docs/deploy.md` lists every variable name `config/env.py` declares, no values. Kinds: all docs `seeded`; `renovate.json`, `pyproject.toml`, `pnpm-workspace.yaml`, `package.json` `owned`.

- [ ] **Step 1: Write the failing tests**

```python
def test_agents_md_has_the_six_parts_in_order_and_under_100_lines(): ...
def test_agents_md_names_only_things_that_exist(): ...     # every `make x` is a target; every path exists (both profiles)
def test_agents_md_has_no_version_list_or_architecture_overview(): ...
def test_never_part_has_at_most_five_lines_and_the_pointer(): ...
@pytest.mark.parametrize("profile,days", [("min-low", 1), ("full-high", 7)])
def test_cooldown_days_in_uv_pnpm_and_renovate(profile, days): ...
def test_no_source_builds_only_at_high(): ...
def test_no_license_file_and_no_devcontainer_in_v0(): ...   # SQ9, SQ15
def test_deploy_md_lists_env_names_without_values(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: AGENTS.md, docs, dependency settings"`

---

### Task 9: The pack passes from scratch

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `tests/samples/run_sample.py`
- Test: `tests/pack/test_from_scratch.py`

**Interfaces:**
- Produces: `run_sample(profile_path: Path, work: Path, *, steps=("render","setup","verify","e2e")) -> SampleResult(ok, failed_step, log_path, seconds)`; each sample gets its own Compose project name and is torn down (containers, volumes) at the end, pass or fail. Plan 07 adds the `planted` and `health` steps.

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.sample
@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_render_install_verify_first_time(profile, tmp_path):
    r = run_sample(fixture(profile), tmp_path)
    assert r.ok, f"{r.failed_step}: see {r.log_path}"
    assert r.seconds_by_step["verify"] < 600           # section 05's budget
def test_nothing_is_left_running(): ...                 # no containers with the sample's project name afterwards
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement; fix whatever the from-scratch run exposes, each fix with a test in the task that owns the file.** · [ ] **Step 4: Run, expect PASS** for both profiles, twice in a row.
- [ ] **Step 5: Review, commit.** `git commit -m "Pack: from-scratch sample run"`

---

## Self-review notes

- Spec coverage: section 04's tool table, versions, targets, tree, both shapes, screen map, AGENTS.md parts, "does not write" list. Left to other plans, by design: `tools/guard`, `.claude/`, `make agent` and `make add-dep` scripts (04; the targets exist here and call them), `tools/health` and `nightly.yml` (06), `.github/` and `.pre-commit-config.yaml` (03, 05), `docs/design.md` (05), `docs/rules.md` (01).
- Until plans 04 and 06 land, `make agent`, `make add-dep` and `make health` print "not installed yet" and exit 1; 07 T4 checks none of those stubs is left.
