# Notes from the reviews (read before building the plan named)

Each line was found by a review of an earlier branch and changes what a later task must do. Where a note and a plan disagree, the note wins.

## All plans

- The guard wrapper scripts live in `tools/guard/wrappers/`: `accept_edit.py`, `protect.py`, `prompt_live.py`, `push.py`, `merge.py`. SQ10, plan 05 T5/T7 and core's drift message saying `tools/guard/accept_edit.py` mean `tools/guard/wrappers/accept_edit.py`.
- Make arguments are variables: `make screens NAME=…`, `make add-dep ECO=… NAME=…`. Spec 08's `make screens <name>` means `make screens NAME=<name>`.
- Owner text in headings, bullets and code comments goes through the `one_line` filter.
- Check files are `tools/checks/<capability>.toml`, with `-` written as `_`.
- Names refuse only Python keywords, so never use role or module names as bare TypeScript identifiers.

## Plan 02 (pack)

- T5: `theme.css` (`frontend/src/styles/theme.css`) uses the token groups that `docs/design.md` names: `--color-*`, `--font-*`, `--text-*`, `--spacing`, `--radius-*`.
- T5: drop `needs` from the frontend, `api-drift` and e2e verify steps once they exist. Add a root `package.json` and `pnpm-workspace.yaml`, since `tools/setup.py` runs `pnpm install --frozen-lockfile` at the root. Install the frontend pins together and confirm they work.
- T5: `auth.ts` reads the `csrftoken` cookie on every request, never cached, because it rotates at sign-in.
- T8: AGENTS.md "When you do X, read Y" points to the `task` skill (plan 05 T3's edit) and, for UI repos, carries the Impeccable line.
- T8: add `pre-commit` to the dev dependencies (plan 03's `.pre-commit-config.yaml`).
- The skills tests' hand-copied path list and make-argument map (`tests/skills/render_helpers.py`, `TODO plan 02`) switch to reading the pack's files once it merges.

## Plan 03 (checks)

- T1: the planted test template must render add-check's three-line shape exactly (`from tests.rules import harness` …), and `backend/` must be importable for it. Say whether `test_registry.py` reads `.rekha/profile.json` or `tools/checks/rules.json`.
- T1: two capabilities that both plant (R-AI, R-SECRETS) collide on the default `planted_dest`, so set it on one of them.
- T1: `docs/rules.md` writes rule-test entries as ``rule-test (module `orders`)``; line 180's `(module M; rule ID)` follows the core.
- T8: `pr_shape` treats a section holding only an HTML comment as empty, since that is the PR template's placeholder.
- The boundary rule must allow `config` to reach `modules.*.endpoint`, because `config/api.py` names routers by string.

## Plan 04 (guards)

- T6: `prompt_live.py` writes `backend/modules/ai/live.toml`.
- T7: add `role_tools` to the render's allowed context keys. Reviewer tools fail closed to Read, Grep and Glob.
- T7: when `flags.has_ui`, the settings deny Impeccable's launcher (already in the plan).
- Keep the `tools/guard/config.toml` shape the `add-check` skill relies on: a top-level `rules` list; `[[generated.never]]` and `[[immutable.never]]` with `rule` and `globs`; `[[ask.never]]` with `rule`, `paths` and `commands`. Keep the signatures `push.py` and `merge.py <pr> --decision <id>`.

## Plan 05

- T6: at Medium and High, `safety-reviewer` runs only when H1 is non-empty (spec 09, `levels.toml`).
- T9: add the `qa-agent` row to the task skill together with its agent file, then update `test_task_skill_reviewer_table_matches_the_level`.

## Plan 07

- The hand-run add-check sample test is a skip until plan 07 supplies the pack and plan 03 T1.

## From the pack review (02 T1–T4)

- Makefile variables: `screens NAME`, `decision NAME [TITLE]`, `add-dep ECO NAME [DECISION]`, `new-module NAME [ABOVE]`, `new-feature MODULE NAME`, `new-screen NAME ROLES [ENTITY]`, `new-adapter MODULE NAME`, `new-migration MODULE`, `new-job MODULE NAME`, `new-ai-job NAME`, `health [ONLY] [MIN_LEVEL]`.
- `architecture/layers.toml` is seeded, and `profile.modules` goes stale once `make new-module` runs. Plan 03 builds the boundary configs from `layers.toml`, never from `profile.modules`, and adds a test that `layers.toml`'s `critical` equals the profile's H1.
- Plan 03: the R-ENV ban covers `backend/` and `frontend/` only, since the tools read the environment by design. Each first feature's empty logic table shows as one skipped test, which a "no skips" check must allow.
- `pack.toml` has `reserved_modules` and `reserved_features`; core refuses those names at `interview confirm` and `render`.
- Pins were chosen to be at least 7 days old on the pin date, for High's cooldown. Re-pin by the same rule and run `pytest -m network`.
- T5: check that `typescript-eslint` supports TypeScript 6. The frontend port is Django's port + 1000, set in the Makefile and `setup.py`; keep Vite's config in step. Password reset with no mail service isn't tested yet.
- T6: write `role_screens.json` from `nav.ts`, and make it generated (R-GEN). The ids today are `<role>-home`.
- T7: `seed.py` refuses on `settings.ENVIRONMENT == "production"` (Review Focus 5).
- T9: drop `needs` from steps whose files are always rendered, or test that every `needs` path exists, so a deleted Playwright config can't silently skip e2e. `verify-fast` outside a git repo checks nothing (nit).
- Spec 04 and 08 say `make screens <name>`; the right form is `make screens NAME=<name>` (fix in the spec with v0).

## From the guards build (04 T1–T6)

- Hooks Rekha writes into a repo are project hooks: they use `${CLAUDE_PROJECT_DIR}`, never `${CLAUDE_PLUGIN_ROOT}` (that one works only in plugin hooks). Facts F1–F35 are in `docs/research/claude-code-facts.md` on `v0-04-guard`.
- The guard config is split in two. `tools/guard/config.toml` (core) holds the rules. `tools/guard/stack.toml` (the pack writes it in 04 T7) holds the stack's paths and commands: `[stop] command = "make verify-fast"` and `[dep.add]`, the locked add per registry with `{name}` and `{version}`.
- The pack git-ignores `.rekha/logs/`.
- Agents commit with `git commit -F <file>` and create PRs with `gh pr create --body-file`, because here-docs in git and gh commands are blocked. Skills (plan 05) must say so.
- `prompt_live.py` writes `[settings.<job>]` (model, temperature, tools) to `backend/modules/ai/live.toml`, and reads eval records from `backend/modules/ai/evals/<job>/v<N>.json`. The pack's AI module reads the settings from there; plan 03's ai-gate checks them.
- `prod_query.py` reads `PROD_READONLY_DATABASE_URL` from the environment only, refuses at High, and needs `--decision` and `--file *.sql`.
- `protect.py --json` prints `{"schema_version":1,"github":bool,"branch","items":{...}}` and exits 0 whenever it prints. Plan 06's health checks read that. `--apply` needs `owner_github_login` and `agent_github_login` in the profile.
- `agent_session.py` sets `REKHA_AGENT_LOGIN`.
- Core's drift message (`core/rekha/render.py:53`) must say `tools/guard/wrappers/accept_edit.py`. Fix it with plan 04's PR.

## From the guards review (04 T1–T6; Fable, then Sonnet standing in)

- T7: render `Edit(...)` deny rules for the secrets list as well as `Read(...)`, because a `Read` deny doesn't cover NotebookEdit (F36).
- T7: at Medium and above, ship `ask.paths` defaults for the guard's own files (`tools/guard/**`, `.claude/**`, `.rekha/**`, `.githooks/**`), so an agent can't edit `config.toml` and switch the rules off before CI sees it.
- add_dep: pick the newest version older than the cooldown, which needs `dep.cooldown_days` in the guard config. Today it checks the package's first release and relies on uv `exclude-newer` / pnpm `minimumReleaseAge`.
- T9 (health): report a Claude Code older than v2.1.295 (`onFailure`).
- Accepted as known limits (spec 05 lines 5–6, spec 07 lines 66–69): scripts written and then run, make targets, a forged decision file, author swaps, `git reset`/`clean`/`stash`, and reading data out of prod_query through numbers. The container, the owner-only ruleset and PR review are the boundary.
- Still to verify on a live GitHub repo: that `actor_id` 5 is the admin role, and that "Get rules for a branch" returns `ruleset_id` (G3).

## From the pack frontend review (02 T5–T7)

- The API is closed by default: `NinjaAPI(auth=require_role(*Role))`. A route is narrowed with `require_screen(id)` or `require_role(...)` from `modules.accounts.api`. Only routes on the `PUBLIC` list in `config/tests/test_api_auth.py` may be open. Skills (plan 05) must say so.
- Plan 03: allow `config` to import `modules.*.endpoint` and `modules.accounts.api`. The `PUBLIC` allow-list is a rule-test candidate. Add a live test that one role calls another role's route and gets 403, once a feature has a route.
- T9: consider a verify step that builds the frontend and diffs `routeTree.gen.ts`, since the template copies the router plugin's ordering.
- The no-barrel check exempts `shared/api` (the generated client).

## From the checks review (03 T1–T3)

- Plan 05 add-check:
  - the parameter table must list the required keys `side` (banned-api) and `kind = "never"` (boundary);
  - at Low there is no `boundary.toml` to copy from;
  - the `accept_edit` step is now required for the registry to pass;
  - say when to use `kind = "text"`/`"regex"` instead of the inferred `name`; object methods like `objects.raw` aren't caught as `name`;
  - a never's `kind` isn't carried in the profile, so a re-render won't reproduce a hand-set kind. Plan a profile field or record it.
- T4–T9: the registry gates on `has_runner`, so a capability without a runner goes unchecked without any warning. T9 replaces that with an explicit list. Guard capabilities (immutable-path, generated-path, ask-gate) need runners and `planted_*` helpers in `tools/checks`. `planted()` may return several files, and each one must be reported.
- The registry compares owned files under `tools/checks/` and `backend/tests/rules/` with `.rekha/manifest.json`. Any edit needs `tools/guard/wrappers/accept_edit.py <path> --decision <id>` (plan 04).
- The frontend boundary check refuses import aliases (tsconfig `paths`/`baseUrl`, package.json `imports`, Vite `alias`), because zones are judged by path. Skills and scaffolds use relative imports.
- R-GUARDS's CODEOWNERS list adds `tools/checks/**`.
- `Why: docs/rules.md#r-x` anchors must match GitHub's heading anchors.

## Owner decisions to record in docs/decisions.md with plan 03's PR

- R029 (2026-12-14, "yes keep both"): the frontend uses relative imports only, so the boundary check refuses import aliases.
- R030 (2026-12-14, "yes keep both"): any edit to a check, its data or a rule test fails the registry until it is recorded with `accept_edit.py --decision`.

## From the guards build (04 T7–T9)

- Plan 03: `verify.yml` runs the base branch's copy of `ci.py` with `fetch-depth: 0` (the recipe is in `ci.py`'s docstring). CODEOWNERS covers the workflow and `docs/decisions/`. R-SECRETS needs a `planted_dest`.
- Plan 05: the subagents' tools come from `role_tools`. The QA agent writes under the repo, not `/tmp`. Skills need `python3` 3.11 or newer.
- Plan 06 (health): require Claude Code v2.1.295 or newer; skip `rekha-planted` sessions in the logs; warn about sessions not started at the repo root (F48).
- Plan 07: use the `guard-planted` STEPS entry (`STEPS["guard-planted"]`) for hook planted cases.
- `git checkout -- .` is blocked in any repo with a migration on main; agents name the files to discard.

## From the checks review (03 T4–T5)

- Plan 04: eval records need `prompt_sha256`. Manual evidence sits under `docs/research/`. Guard `backend/modules/ai/evals/**` and `live.toml` so only the wrapper writes them. Update the overview's record-format line.
- Plan 05 skills (add-module, add-check, task):
  - keys to shared tables are hidden (`related_name="+"`);
  - upserts name `organisation` in `unique_fields`;
  - finish work inside `scoped(org)` and never `yield` there;
  - fixtures and `loaddata` need `unscoped("why")`;
  - deleting a user or organisation needs a scope.
- Plan 06 health: read production's `pg_trigger` for append-only tables (level 3+).
- Deploy (later): two database roles; the app role does not own the tables.
- Make `core/scoping.py` and `core/append_only.py` owned (proposed R032, pending the owner's yes).
- `accounts.User` is unscoped by design: any module can list every organisation's users through accounts. Note it in the accounts module docs.
- R031 (2026-12-14, the owner's "ok keep going" on the proposal): a scoped-data never without E3 = yes is refused at `validate_profile`, with a fix line. Record it with plan 03's PR.

## Parked for later (owner asked, 2026-12-14)

- An archive step for add-only tables (move old rows to cheaper storage without breaking the rule), in case storage becomes a problem. Today the only route is a decision plus a migration that lifts the lock for that table.

## One source for decision facts (R033, owner: "before adding do research and be sure that this is the best way, and if yes your call")

Research: `docs/research/no-two-truths.md`. The chosen option is (b), not owned regions inside seeded files.

- **The facts file.** `docs/facts.md` is owned, rendered from the profile and at most 40 lines. It holds every setup-decision fact: who decides, who merges, stage, level, ask-first, reviewers, limits, and the top-five Never in the owner's words.
- **Root files.** The root `CLAUDE.md` becomes owned: `@AGENTS.md` plus `@docs/facts.md`. AGENTS.md keeps one plain pointer line to the facts file, for other agents.
- **Seeded files** (AGENTS.md, skills, review agents, docs) hold no decision-derived facts. They point to `docs/facts.md` or cite rule ids instead.
- **Check 1** (Rekha's own tests): a seeded template may not read `answers`, `derived`, `limits`, `strictness` or `rules`, and flipping any answer changes no seeded file.
- **Check 2** (render-fresh): the manifest stores a profile hash, and verify fails if the profile changed without a re-render.
- **Check 3** (extends doc-fresh): every R-id, decision id and facts anchor cited in Markdown must exist.
- **Cut:** marker regions and the "restates a rule" check. The spec reviewer is a backstop only.
- **Owner picks, taken as the research recommended:**
  - the file lives in `docs/facts.md`;
  - the top-five Never stays in it, with add-check updating it and the registry test catching a miss;
  - other agents get a pointer, not an import;
  - `rekha change` (v0.1) needs the plugin.
- **v0.1:** `rekha change <question> <answer> --decision N`, a seed-changed gate, and supersession (`make decision … SUPERSEDES=NNNN`).
- **When:** after plans 03, 04 and 05 T1–T6 merge, as its own branch `v0-08-facts`, about 1–1.5 days. It touches plans 01 T4–T8, 02 T8, 03 T1/T4, 05 T3–T6, 06 and 07 T3.

## Checks T6 review (UI rules), 5836b98

Fixed in the review: stray screen paths/labels outside nav.ts now refused (R-NAV); a lone `x.lazy.tsx` is a route and must be guarded; roles/a11y specs wait for `data-state="loading"` to clear; menu aria snapshots are seeded, not owned; R-STATES, R-TOKENS, R-A11Y gaps closed.

Carry forward:
- Merge into v0-03-checks: keep both sides in files.toml, pack.toml, verify_steps.toml.j2 (`checks` paths `["**"]` plus menu-snapshots), tests/checks/helpers.py IGNORE.
- Guards (plan 04 follow-up): add `frontend/e2e/rules/__snapshots__/**` to the generated globs; sources nav.ts, roles.ts, tools/screens.py, tools/api.py.
- T8/T9: axe tags add wcag21a, wcag21aa, wcag22aa (first-flow spec hard-codes the tags too).
- Design note needed: a path-param screen in a menu (`/orders/$id`) breaks menu links and a11y goto targets.
- add-screen skill (plan 05): read labels with `screenById(id)?.label`, never type them.
- Tell the owner: data screens are inferred from code; R-TOKENS is a Python+Node runner, not ESLint (no in-editor feedback); browser planted tests replaced by one sample test that proves each spec fails for its reason.

## Checks T7 review (deps and code security), 2221b26

Fixed: pnpm settings set via include/configDependencies/pnpmfile; yes/no/on/off spellings; YAML anchors/tags/quoted keys; scanner binaries re-hashed on every use; git/URL/no-time packages need an exception; R-SAST reads migrations and *.gen.*; crashes exit 2 with a Fix line.

Carry forward:
- Owner decision needed: cap on how far ahead an exception may expire (today 9999-12-31 passes).
- Decision row: R-CVE uses OSV-Scanner only (spec 05 names pip-audit too).
- Plan 02 pins: cross-spawn 7.0.6 and js-yaml 4.2.0 (dev-only) carry 6 advisories, so the real audit fails on a fresh render. Re-pin or pnpm overrides before the PR audit is on.
- CODEOWNERS (T8): add pnpm-workspace.yaml (holds allowBuilds) and renovate.json.
- Core drift message says tools/guard/accept_edit.py; should be tools/guard/wrappers/accept_edit.py.
- T9: add a mid-medium fixture; Low renders "1 days".
- Known limits: gitleaks default path skips (PDFs, images, venv/lib); allowBuilds additions need no decision; custom registry/index unchecked; fast run can't see deleted files; other checks skip migrations and *.gen.*; scanner timeout shows a traceback.

## Checks T8 review (commit and PR moments), 8b97c09..69f6362; merged into v0-03-checks at 555afa8

Fixed: CODEOWNERS read as GitHub reads it (unicode separators, size cap, wrong-case file, trailing wildcards), guard list adds pnpm-workspace.yaml, renovate.json, GNUmakefile/makefile, .githooks/; PR sections end at any required heading, invisible/nothing text and edited placeholders refused; workflow runs only for PRs into main (owner may overturn); hooks installed only at git's top level; Prettier --ignore-unknown.

Carry forward:
- Plan 04 protect.py: set require_code_owner_reviews at Medium and up; require e2e as well as verify (spec 05 moment 6) and pin both to the GitHub Actions app; read GitHub's CODEOWNERS errors endpoint (or in health).
- Plan 04 ci.py: docstring recipe -> the .rekha/base sparse checkout; add pnpm-workspace.yaml, renovate.json, tools/checks/**, docs/decisions/** to GUARD_FILES so both halves of R-GUARDS share one list.
- Owner decision: Renovate PRs fail R-PR (no six headings). Recommend: renovate.json's prBodyTemplate fills the six headings.
- Plan 06 health: report missing git hooks.
- T9: guard list lives in three places (CODEOWNERS.j2, guard_owners.toml.j2, GUARDED in test_ci.py); mid-medium fixture asserts the 14 guard paths; pr_shape.toml has an optional template key.
- Limits: a PR can edit verify.yml itself (only code-owner review stops it); a fork PR can post a rival verify; GHE/SSH aliases not seen as GitHub; no hooks until make setup after git init.

## Owner decisions, 15 Dec (PR #4 merged at 651c232)

- R034 spoken approvals (guard follow-up v0-04b-guard): risky wrappers take a recorded decision (`--decision`), no popup; a click stays only for edits to the guard's own files / agent permission settings and for switching the guard off. Plan 05 skills (task, ship, add-dep, prompt-live...) must teach: ask in chat, record the owner's words as a decision, pass `--decision`. Plan 06 health: report wrapper calls without a decision.
- R035 bypass mode off at High only; limits listed in the guard docs.
- R036 sandbox off by default, each project may turn it on; R025's container rule for unattended agents stays.
- To record with the checks PR (rows after R032): R037 exceptions expire at most 90 days after they're written (build it in exceptions.py, with a test); R038 Renovate PRs fill the six PR sections through renovate.json's PR body template, no bot exemption from R-PR (build it); R039 the PR workflow runs only for PRs into main; R040 R-CVE uses OSV-Scanner only, for both lockfiles.
- After the checks PR: merge main (guards) into it and run the 5 skipped guard planted tests; then unify ci.py GUARD_FILES with checks/_guard_paths.j2.

## Outside review (another model), 15 Dec: owner decisions

The owner's words: "yeah growth test in v0.1, else you cna do yes".
- v0 adds: A `make context MODULE=x` with decisions tagged by module (one piece of work with R033 facts); B a pattern + `make new-workflow` scaffold + skill for flows spanning modules (checks in v0.1); C at High each behaviour rule needs a table test and a test through the real endpoint/job; D one persistent plan file per feature in plans/active/.
- v0.1: the growth eval (bare vs Rekha vs Rekha + context, after 10/50/100 features, fresh sessions).
- Research first (web, cited) before any of it is built: docs/research/context-and-workflows.md, then decision rows R041+ and plan edits.

## Owner decisions on the research (docs/research/context-and-workflows.md), 15 Dec

The owner's words: "yes agree with all picks, go ahead". Rows to record with the A+R033 branch:
- R041 supersession in v0: a newer decision names `Supersedes:`; `make context` hides superseded decisions by default.
- R042 every decision names its modules (`repo` for setup decisions).
- R043 a cross-module flow is owned by a module above every module it calls; the scaffold refuses otherwise (peers: change the layer map by a decision).
- R044 flows that call outside services need background jobs; with jobs off only the one-transaction rung exists.
- R045 Claude Code auto memory is off in rendered project settings, at every level.
- R046 wiring tests required at High only (Medium lists the gap in health); a plan file only for features of more than one PR; the `make context` reminder is a warning in v0.
- Also in v0 (research finding, not a decision): schedule Procrastinate's stalled-job retry.

## Outside review, second pass, 15 Dec: verified facts

- R033 design conflict (confirmed): `docs/rules.md` is seeded and renders `rules` (core/files.toml; core/templates/docs/rules.md.j2). The "seeded templates may not read answers/rules" check must split instruction templates (no decision facts) from product documents seeded from answers (rules.md, product.md): the latter get explicit consistency tests instead.
- protect.py sets `strict: False` (main line 279; still in v0-04b-guard): a branch can merge without being up to date with main.
- docker-compose uses `postgres:{{ versions.postgres }}`, a mutable tag, not a digest.
- core/events.py is synchronous and in-memory only: no durable record for an action that must complete after commit (fits B).
- Plan 03 line ~282 still says `onlyBuiltDependencies`; the code (T7) uses `allowBuilds` and refuses `onlyBuiltDependencies`. Plan text is stale only.

## Owner yes on the outside review's second pass, 15 Dec (R047–R050)

The owner's words: "yes add all of them, go ahead" and "be sure what you are making is gonna be better not worse", and to weigh the first user's pilot lessons and the second user's lessons.
- R047 branches must be up to date before merge at Medium and High (protect.py strict; v0-04b-guard review).
- R048 pin the Postgres image by digest, with Renovate proposing updates.
- R049 `make context CHANGED=1` (impact of the current change) and context output in three tiers (must read / likely affected / further reading), always saying what was left out.
- R050 at High a rule's tests cover the blocked case, the allowed case and the boundary; feature plans record the last verified commit and evidence per acceptance item, and a fresh agent re-runs that baseline first. v0.1: automatic break-the-rule proof, CI-posted test evidence, transitive action pinning, duplication in health, a 3-task growth probe.
- Fix the R033 design: instruction templates hold no decision facts; product documents seeded from answers (rules.md, product.md) get consistency tests.

## Guards follow-up review (v0-04b-guard, PR opened 15 Dec)

- Plan 05 skills: a decision used as a grant must name the wrapper (merge.py), the file (accept_edit.py) or the package (make add-dep) on its `- What changed:` line; ask-first files must be named by their real path.
- Open for the owner: prod_query a click in builder sessions (reviewer's pick) vs R034's no-popup; a CI R-ASK check that an ask-first file in the diff cites a decision naming it.
- Don't run protect.py --apply until the checks workflow (jobs verify and e2e) is merged.
- After the checks PR: unify ci.py GUARD_FILES with checks/_guard_paths.j2; guard backend/modules/ai/evals/** once the eval runner exists.

## Owner decisions, 15 Dec evening

The owner's words: "yes merge both, go with all your picks"; "yes make it the 3-way choice, keep going, but be sure its the best way".
- PR #5 merged; PR #6 merging after main is merged in and verify passes.
- Plan 08 picks as the critique gave them (PQ1 yes lean; PQ2 own later.py, models.py, tasks.py, apps.py; PQ3 refuse; PQ4–PQ6 yes; PQ7 QA agent and design reviewer to v0.1, keep init-playback and the four health findings; PQ8 40 lines/4,000 chars, 120, 150); the reminder is an AGENTS.md line, not a hook; `retried` optional; no notify_later; health/protect.py say plainly when CI never runs under R047.
- CI backstop (R-ASK in CI): an ask-first file in the PR diff must cite a decision naming it. Renovate: one standing decision lets it bump the workflow's action pins.
- R051 production access is a 3-way choice in the playback: automatic through a separate production reader (default when there is a production database), a click each time, or none. The builder never runs raw production queries itself. Web research first (docs/research/prod-access.md), then build. Supersedes the earlier "prod reads keep the click" pick.

## R053 production access (owner, 15 Dec: "yes agree with all picks, build it as plan 09")

Research: docs/research/prod-access.md. Picks D1–D11 as the research gives them: the reader is a plain program, not an AI agent; High defaults to automatic with named queries only; free SELECT at Low and Medium; the reader's role sees only allow-listed views at every level and the reader refuses to start otherwise; "a click" is the owner typing y in the reader's own window; no per-query decision id (settles R034's open point: prod_query.py stays a keyless client in the builder's list); full SQL logged outside the repo; budgets 60/30/15 a task and 300/150/60 a day; the reader's address lives in a file outside the repo, never in the session's environment; blocked column kinds need a decision naming the column; full scope (~59 h) as plan 09. The playback says answers reach the AI provider. Built today (prod_query.py output filter, URL in the session env) is known-leaky and is replaced.

## Outside review, third pass (15 Dec): to apply before building plans 08/09

Spot-checked true: push.py takes no --decision while R034's row lists push; protect.py sets enforce_admins false; rules.json carries no rule text; the unit step accepts pytest exit 5. Revise plans 00, 06, 07, 08 per the review (pending-rule lifecycle, facts/registry contracts, later-action race, health proof by rule id and level, CI obligations, experiment method and keep-or-cut rule that can't revoke owner decisions, context blind spots, impact binding, plan evidence, init/module growth, one workflow convention, build order with an integration stage, five acceptance scenarios). The review itself is kept privately (it carries local paths).

## Third review settled (owner, 15 Dec: "your picks man, main is automated, least distraction + agent native")

The outside reviewer's answer to our response agreed with every F-finding and settled both open points. Owner's goal for these picks: main runs automated, the owner is interrupted as little as possible.
- R054 ordinary pushes need no decision. R034's row says instead: "An agent may push its current task branch to the project's configured repository without a separate decision. The push is logged. Force-pushes, deletions, protected branches and skipped checks remain prohibited. Merge permissions are governed separately." push.py: refuse a --branch other than the current one; check every push URL of the remote against the project's repository; no tag or submodule pushes (--no-follow-tags, --recurse-submodules=no); one protected-branch matcher shared with git_guard.py; log the resolved branch and commit SHA.
- R055 keep enforce_admins false (a solo owner cannot approve their own PR and needs a way out when CI is broken), but the owner-only update ruleset's admin bypass becomes bypass_mode "pull_request" (no direct push to main, even by an admin). The agent works under its own GitHub account without admin rights. Health reports which protections admins can bypass, and says "admins can update main" when the repo has more than one admin (protect.py today counts admin roles as owner-only). Live-check the combined settings on a throwaway GitHub repo before shipping. v0.1: layered rulesets so the owner skips review but never CI.
- R056 decisions stop being code-owned at Medium and High when the owner picks "an agent merges". To keep that safe, the transcript check moves from v0.1 into v0: a spoken go-ahead counts only if the owner's quoted words appear in a message the owner typed in the session transcript (not in tool output or a file), and the guard blocks writes to the transcript folder. CI's R052 backstop still checks every ask-first file cites a decision naming it, and health lists every decision merged since the owner last looked (read later, never blocking). Guard files themselves (.claude, tools/guard, the workflows, the checks) stay code-owned at Medium and High: changing the agent's own rules still waits for the owner.
- R057 the current production reader (prod_query.py, known leaky) refuses to run from the day plan 09's work starts until plan 09's reader is in; a half-built reader defaults to unavailable, never to the old one.
- R058 Renovate gets a separate narrow standing grant for the Postgres image digest (image name, tag and service settings unchanged; any other change in the same PR is refused), apart from the action-pin grant.
- Plan 08 adds an acceptance scenario: an outside service performs the action, the worker dies before recording it, another worker resumes; the action is deduplicated or marked for reconciliation, and a provider with no idempotency key needs reconciliation before a retry.
- The five acceptance scenarios are approved. v0 scope freezes once plans 08 and 09 pass the fourth review: build it, then measure with the with/without experiment. A high bar for adding more process.

## Checks fix follow-ups (15 Dec, from the R052 build)

- Renovate's npm and PyPI PRs edit owned files (pyproject.toml, package.json, frontend/package.json) and fail R-GUARDS's owned-file hash check at Medium and up, so dependency updates would wait for a person. That breaks "main is automated". Fix in the guard-tighten lane: a standing grant per lockfile/manifest kind, using the same pins-only route as action pins. A version-only change to a dependency already listed counts; any new package still goes through add-dep.
- The Postgres digest in docker-compose.yml uses the same route (R058) as an image-pin variant.
- The init playback names the standing grants it seeds (0002 action pins and the ones above).

## PR #6 merged (15 Dec); review leftovers for the guard-tighten lane

- Any wrapper accepted the standing decision 0002. Fixed before merge: a decision that names the pins grant is refused everywhere else.
- Open: a push by someone else onto Renovate's branch is not caught, because CI checks who opened the PR, not who pushed each commit. This goes with the owner question on unattended Renovate PRs.
- A re-render onto a repo that already has its own 0002: the render refuses, with a fix line, rather than seeding a second 0002.

## Owner yes on the open picks (15 Dec: "yes to all your picks, merge PR 7")

- PR #7 (plan 05 T1–T6 skills) merged.
- R059 a go-ahead also counts when the owner writes it as a comment on the pull request from their own GitHub account. CI reads the comment through the API and checks that its author is the profile's owner account. An agent's own account never counts. This works from the phone. Tracker comments (ClickUp and the like) come in v0.1, with the same author check. Built in the guard-tighten lane (G3) beside the transcript check, behind the same "approval source" function.
- R060 Renovate's pins-only and version-only PRs merge unattended. CI checks the diff is pins-only or version-only, under the standing grant, opened by Renovate from a `renovate/` branch with no commit by anyone else (every commit's author and committer is Renovate; otherwise the owner's decision is needed). The manifest's hash catches up after merge: the next guard or verify run records it under the grant, with a log line. Built in G4.
- Plan 09 at about 72.5 h is accepted (OQ10).
- Plan 08's owner questions OQ5–OQ14 go as their picks: activation is a recorded decision; a "never" over 300 characters shows as its id plus a link; the proof's cap is 42 runs; the order of precedence (rules and facts, then a current decision, then an older spec line, otherwise ask); the production choice is E9 (auto from the pilot stage, none for a prototype); password, token and session columns are never listable; `make health SEEN=1`; the transcript sits behind one function and fails closed. OQ14 is superseded by R060.

## Fourth outside review (15 Dec): our verdicts

Taken as input, not as the verdict. Claims checked in code: setup.py skips the hooks outside a git repo; `require_decision` passes when any one name matches; verify.yml runs only on `pull_request` with `contents: read`; R-MERGE (and so the update ruleset) exists only when C2 = person. All true.

**Agreed and applied as fixes inside existing tasks (no new process):**
- Approval binding (their Critical 1), G3: a spoken yes counts only in the current session, and only as the owner's next message after the agent's message that names the decision's operation and paths. Old sessions' words never count. A decision whose `- What changed:` grows after the yes loses it.
- R059 contract (Critical 2), G3: the owner's numeric GitHub id comes from the base branch's profile. A separate trusted workflow on `issue_comment` runs only base-branch code, never the PR's. It reads the comment through the API and posts a commit status (`rekha/approvals`) on the PR head; that status is required. A new head commit re-runs it. An edited comment uses its current text; a deleted comment withdraws the approval. A failing or unverifiable API means not approved. One comment may approve several named decisions.
- Our own addition (found while checking R055): the update ruleset, with the admin bypass on pull requests only, is created at every C2, not only when R-MERGE is on. Otherwise "nobody pushes straight to main" is false when an agent merges. Health's sentences are built from the protections actually observed.
- Production reader (Critical 3), plan 09 T4: the reader runs its own code, not only its config, from its trusted copy of main. It starts from an owner launcher outside the builder's checkout. The reader-integrity check moves from v0.1 into T4.
- Column kinds (Critical 4), plan 09 T7:
  - a kind makes a column eligible, not approved: the setup playback lists every column the reader will show, the owner confirms the list once, and any later change to it needs a decision;
  - secret-bearing columns are never listable, whatever their names say;
  - views keep the organisation scope when E3 is on, and cross-organisation reads need an owner decision;
  - the reader compares each deployed view's definition, not only its column names.
- Database role (High 8), plan 09 T6: explicit schema ownership and migration-role grants; checks of effective privileges, including column grants, functions and PUBLIC; account for other roles before revoking from PUBLIC; live tests with three separate identities.
- Stale authority (High 9), plan 09 T4: tighter settings apply at once; wider ones need the owner's confirmation; a refreshed config applies only after every check passes again; a policy older than the refresh interval stops new reads.
- Plan 08:
  - rule activation covers default rules too;
  - activation and critical-module decisions must name both values (a new `require_all`);
  - at High, a new entry point in an active rule's module must be covered or marked not applicable with a reason;
  - the enforcement parameters that can be derived are compared with the profile, and scenario 2 plants a changed fingerprint with the old parameter left in;
  - in T7, an ambiguous result from a provider with no idempotency is `needs_person/outcome_unknown` at once, and the organisation is part of uniqueness when E3 is on;
  - the small-task probe uses a non-critical module, and blocked runs make a comparison inconclusive, never missing.
- Plan 09 T8: the SQL gate gets a named-query mode that accepts `$n` parameters with exact types; the `returns` check stays at High (off the cut list). The SQL log lives with the reader's credentials, with a retention period and crash-safe writes.
- Plan 06: the wiring proof adds up every required entry-point case from the real run, so one skipped or uncollected case fails it; a cached run is the newest applicable one. OQ12's "last seen" is a merge commit, not a decision number.
- Init: `git init` runs before `make setup`, so the hooks are in before the first commit.
- Build order: every dependency correction in their section 3 (stage 0 is done; the repository identity moves to T0/G1; G4's contract is available without waiting for G2's live check; the shared rule rebuild and `ways_in()` move ahead of T9; T17 needs through T13 plus T16; `evals.yml` lands before T15; the Low sample gains a behaviour rule; the High fixture for the superseded-merge scenario has an agent merging).

**Where we differ from the review:**
- Manifest after an unattended merge (High 7): instead of recording or deriving the hash after the merge, the owned-file hash of dependency manifests (pyproject.toml, package.json files) and docker-compose's image line is taken over a normalised form. Version specifiers of packages already listed, and the image digest, are left out; package names, the image name and the tag stay in. A version or digest bump never changes the hash, so nothing goes stale, nothing is written after the merge, and a clean checkout stays clean. A new package still changes it and goes through add-dep. Version-bump risk stays covered by R-COOLDOWN, R-CVE and R-LOCK.
- Renovate's origin (High 6): agreed, and concretely: every commit in the full range (paginated, or compared from the merge base) must be GitHub-verified, with Renovate's bot as author. Unverifiable means not unattended. The diff check stays independent of the author check.

**Owner questions this raises (asked 15 Dec):**
- Q1 At High, a risky go-ahead also needs the owner's PR comment, one tap from the phone; chat alone lets the agent go on locally. At Medium, a bound chat yes is enough.
- Q2 The production reader runs as a separate account on the computer (a one-time setup with the admin password); without it, production reads stay off. The same account can't keep secrets from the agent.
- Q3 Renovate: library and Postgres updates merge unattended; GitHub Actions pin updates stay owner-merged (CODEOWNERS on workflows) until v0.1's layered rulesets. Under C2 = person, the owner merges Renovate's PRs as well.

No fifth design review; the next review is of the built code.

## Owner yes on Q1–Q3 (15 Dec: "yes to all your picks, keep going")

- R061 (Q1): at High, a decision that grants an ask-first action passes CI only with the owner's PR comment (R059). A bound chat yes lets the agent go on locally. At Medium, a bound chat yes is enough.
- R062 (Q2): the production reader runs as a separate OS account, set up once by the owner. Without it, production reads stay off.
- R063 (Q3): Renovate's library and Postgres digest updates merge unattended (normalised hashing, GitHub-verified Renovate commits). GitHub Actions pin updates stay owner-merged until v0.1's layered rulesets. Under C2 = person, the owner merges Renovate's PRs. This narrows R060.

## Plan fixes folded (15 Dec): our picks on what the planner couldn't settle

- R061 with no GitHub remote: at High, a risky decision is approved by the owner running `make approve ID=<n>` in their own terminal. It needs a real terminal (TTY) and the typed `y`, like the reader's click; an agent's shell has no TTY.
- The `rekha/approvals` result is a check run from GitHub Actions on the base branch's workflow, pinned to the Actions app (as protect.py already pins checks). The live check tries forging it from another branch and from a commit status.
- Stated limits, said in the playback rather than built: R062's first setup trusts the computer that day; root or password-less sudo still reaches the reader (health flags password-less sudo); Windows isn't covered in v0; organisation scope at Low and Medium is a guard rail, not a wall, and at High cross-organisation data goes only through reviewed named queries.
- Hours now: plan 08 about 120.5; plan 09 about 93 (R062 adds about 8); the guard-tighten lane about 35.
- Stage 1 starts: 08 T0 (the integration owner) and 07's harness (T1–T2, the step registry, evals.yml), beside the guard-tighten lane.

## R064 plan 09 to v0.1 (owner, 15 Dec: "yes move plan 09 to v0.1")

Production reads stay off in v0 (R057, merged as PR #8). About 93 hours leave v0, and the owner is needed in person twice instead of four times. Plan 09 T2–T12 are v0.1 as written. In v0: no plan 09 targets, profile fields or sample steps are registered, and `derived.prod_access` stays "none". The T1 review's secrets-list items (`PG*` variables, `~/.pgpass`, `~/.pg_service.conf`, hosting CLI tokens and config files, `gh variable list`) stay in v0 as a small guard fix.

## R065 a frontend-only stack (owner, 16 Dec)

The owner's words: "people would have different repo for frontend or backend, they would want only frontend repo to use this, because changes in frontend is easily identifiable and caught, so they might want complete agent native in frontend … later version, when we add onboard, or when we add more support for other tech stack". So the first extra stack after v0 is a React-only one, with the backend, database and API flags off. It reuses the pack's frontend half: the screens map, the browser tests, the accessibility checks and the design skill. It is scheduled with adopt and the other stacks (v0.1 or v1). Not in v0.

## Hands-on try: owner yes, and the ask-or-decide setting (16 Dec)

The try (Claude Code and Codex, 3 tasks each, on a fresh render) built nothing: every session stopped to ask, mostly questions the interview had already answered, because the module spec pages start blank. Findings are in the try's findings file (kept outside the repo); the fixes below go into a "try fixes" task after PR #14.

- **R067 (owner, 16 Dec: "yes to both your picks, keep going"):**
  1. Setup fills each module's spec page from the interview (users, first flow, the nevers that touch it), so an agent finds the answer before it asks.
  2. An agent makes small, easily undone choices itself and writes each one in the pull request; it always asks for the ask-first items (migrations, safety rules, anything an end user receives, money, production).
  3. The try continues with the agents' own suggested picks as answers, re-rendered from main once PR #14 merges; the migration in task 3 waits for the owner's yes.
- **R068 (owner, 16 Dec: "there should be a setting if specs are not clear, they should ask, if specs are clear they should not ask, and there should be a setting of how much they will ask … where i want complete automation i would want agent to fill in the information and their recommendation … is this worth it?? search internet and figure out yourself"):** worth it in a light form, decided by us on the owner's request.
  - Evidence: models are poor at telling clear from unclear tasks on their own (Ambig-SWE, arXiv 2502.13069), targeted questions are where the gain is, and more questions waste the owner's time without better results (CLARITI, arXiv 2604.14624; Ask or Assume?, Findings of EMNLP 2026). So the rule must be explicit, not left to the agent's sense of doubt.
  - **One interview question, "When the spec doesn't say:"** (a) *ask me first*, or (b) *decide, write my pick into the spec page and the pull request, and carry on* (the default when merges are automated). No silent option.
  - The rule the task skill follows: the spec answers it → no question. The spec is silent and the item is ask-first → always ask, at every setting. The spec is silent otherwise → (a) ask with a recommendation, or (b) decide with the recommendation, add it to the module's spec page as "Decided by the agent (date, PR)", and list it under "Picks made for you" in the PR.
  - `make health` lists the agent's picks since the owner last looked, so they can be read later and never block. A pick the owner changes becomes a normal decision.
  - About 3–4 agent hours: the interview question, the task skill, the PR template section, the spec-page line, a health line, tests. Goes into the try-fixes task.

## R069: a shorter interview and a clarify step per feature (16 Dec)

Owner, 16 Dec: "maybe decrease interview question and let specs ask those questions instead, so less guesswork … but maybe vibecoders dont want spec, so interview might help … yeah search and do, your call."

Our call, from Spec Kit's per-feature clarify step and the clarification studies cited under R068:
- **The interview keeps the ~10 questions that shape the repo or its safety:** name, what it is, users, risk level, sensitive data, the nevers (B5's "never changes" folds into them), AI in the product, who merges, organisations, later work, and R068's ask-or-decide question. The rest keep their defaults.
- **Optional at the end:** "Answer 6 more now (first flow, your field's words, the look, languages, phone or desktop first) so agents ask less later?" Default: skip.
- **Clarify step per feature** (folded into 08 T10, feature plans): before building a feature, the agent lists at most 5 open points the spec doesn't answer, each with its recommendation, in plain words. Under R068 (a) it asks them in one batch; under (b) it answers them with its recommendations, writes them into the spec page as "Decided by the agent (date, PR)" and lists them in the pull request. Ask-first items are always asked.
- A vibecoder answers ~10 questions, picks "decide", and is never asked again except for ask-first items.

## Try fixes (one task, before the try reruns)
From the try's findings: setup installs the pinned pnpm itself and checks the Node major; the hook's advice says the real fix; setup tells the owner to trust the folder in Claude Code; `git init` before setup; a leftover partial `pnpm-lock.yaml` no longer breaks setup; a fresh render with no lockfile resolves versions that pass the cooldown (seen live: pnpm's minimumReleaseAge refused a transitive version published within the window instead of picking the older one, failing 15 sample tests for a day); plain words instead of plan numbers in "not built yet" messages; `make verify` runs the guard's own tests only when the guard changed; check-in on the right roles' menus; spec pages filled from the interview (R067); R068's question, task-skill rule, PR section and spec line; R069's interview trim and optional extra round.

## R070 (owner, 17 Dec, relayed by the outside reviewer): all three refinements in v0

"yeah tell claude to include all 3 in v0 and make sure its added to the plan and will be implemented … But only if Claude has agreed and come to a consensus with you." We agree on all three (the 16–17 Dec exchange). Recorded in plan 08 under "R070 additions" with an acceptance test each, assigned to TF (try fixes), T4, T10 and T12: (1) C3 in facts, criteria from stated behaviour need no question, approvals never defaulted or capped; (2) agent defaults recorded as current behaviour with origin, date and PR, never a grant, yielding to owner decisions, and AGENTS' decision rule narrowed consistently with R052/R061; (3) a labelled `Purpose:` line or `unknown` in render and scaffold, flow start separate from confirmed participation, word matches only hints, no exclusions, critical is not participation, code links from callers and workflows, unknowns asked only when material.

## R071 (owner, 18 Dec: "yes your picks are good"): fewer yeses
1. Activating a never-rule the owner gave in the interview needs no new yes: decision 0001 (the interview) is the yes. `make rule-activate` records it against 0001. Lands in T12 (skills) and T9's activate path; test: activating an interview never-rule asks nothing and cites 0001.
2. A migration that only adds tables or columns needs no yes once migration-reviewer passes it. A migration that changes or removes existing tables, columns or data still asks. Lands in the guard's migration rule and the add-migration skill (T12); tests: add-only passes without a yes after the reviewer, an alter/remove/data migration still asks.
3. A feature's ask-first yeses are asked together, once, at the start, each bound to its exact files (one reply, or one PR comment at High). Approvals are still never defaulted, inferred or capped (R070). Lands in T10 (feature plans) and the task skill (T12); test: a feature with two ask-first items produces one batched ask naming both files.
Also accepted: T8's picks (STEPS required; later steps unordered in v0; a flow never calls its own module) and try-fixes-2's picks (new-feature keeps its route by default; no Australian fiction numbers yet).

## R072 (owner, 18 Dec: "yes to both ... build [the parts I need to start on my product] first and merge yourself"): a fast path to the first real use
1. Build first only what the owner needs to start using Rekha on their first product: plan 05 T7 (`/rekha:init`) and T8 (`/rekha:health`), plan 08 T10 (feature plans and the clarify step), T12 (skills pass, with R070 and R071), T16 (growth). Then a short third hands-on try, then the owner's own onboarding.
2. Later, while the owner works on their product, and delivered by re-render: plan 06 T2–T6, plan 08 T13, T14 (final), T15 (the proof), T17 (the six scenarios), plan 07 T7 (the acceptance run).
3. Merges no longer wait for the owner's yes: the integration owner merges a PR once a second agent's review and the tests (make verify, the sample checks, from-scratch) pass, and reports what went in. Ask-first items for the owner are unchanged.
4. Ready PRs may be tested together on one merged branch before they are merged one after another.

## R073 (owner, 18 Dec: "yes mark them proposed"): the playback marks what the agent proposed
On the skip path, the nevers and the module map the agent proposed (saved with `--source default`) are shown in the playback as proposed by the agent, with "say if wrong", never as the owner's own ("Your nevers"). The owner's own answers keep their current wording.

## T12 review: our picks on what it left open (19 Dec)
1. R071.2's proof that migration-reviewer passed is a "migration-reviewer: PASS" line in the PR's Reviews section. The real gate is CI's own classifier, which reads the migration: an agent could write the line itself.
2. Under decide, the agent may pick what happens when a flow finally fails, labelled on the spec page. Anything on the Ask-first list is still asked.
3. Under decide, the agent still asks before adding an outside service the owner hasn't named (cost, data sharing). Facts › Ask first says so too, so it agrees with `add-adapter`.
4. R071.1 covers only the nevers the owner gave in the interview: not the default rules, and not nevers the agent proposed on the skip path (R073).
R071.1, R071.2 and pick 3 are built on branch `v0-fewer-yeses`.

## Third hands-on try (19 Dec, plugin at 0d615df): "yes, after fixes"
Setup finished; a small change and a new screen with its own table were built, worked and passed `make verify`; a feature across two modules got a safety-reviewed plan and 1 of 5 slices. Anything after a typed yes is untested, because `claude -p` can't show one to the guard.
- **Try fixes 4** (branch `v0-try-fixes-4`): a fresh render failing its own checks on ordinary long names; pnpm and Docker in preflight; E3 before B3; the playback's "Defaulted" list; a clear yes to confirm; init report claims (nightly run, health, nothing reaches main without GitHub); `make dev` address; decision ids across branches; planted files clashing between parallel checks; README.
- **Guard round, after `v0-fewer-yeses`:** an agent may delete or change a test file that was never committed (not in HEAD or main); a turn that ends in a question to the owner may end with red checks; R-ASK says when a session can't show a typed yes.
- **Waiting for the owner:** whether labels on screens need a yes, or only text sent to people outside the app; whether to add a local merge command for a repo without GitHub.
- **Before the owner starts:** one real terminal session covering a typed yes, `make rule-activate` and the question tool.
