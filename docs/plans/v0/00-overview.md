# Rekha v0: plan overview

Seven plans build v0. This page gives their order, what can run in parallel, the contracts between them, when v0 is done, and what slips first. Spec: `docs/spec/` (sections 01–13) and `docs/decisions.md` (R001–R025). Read against spec commit `4fe520b`.

## Spec questions (for the owner; each with a recommendation)

The plans are written on the recommendation, so nothing is blocked. Overturning one changes only the tasks named.

| # | Gap or contradiction | Recommendation | Touches |
|---|---|---|---|
| SQ1 | `profile.json` (13) has no module list, but the render must write `layers.toml` and module shells without AI. | Add `"modules": {"layers": [[…]], "first": "orders", "first_feature": "place_order"}`. The init agent proposes it from A3 and H1; it's shown in the playback. `critical` stays `answers.H1`. | 01 T2, 02 T3 |
| SQ2 | 04 says the render "pins the latest stable release at that moment"; 02 and 11 say the render is the same every time, compared to golden files. | Exact pins live in `packs/django-react/pack.toml [versions]`, updated per Rekha release. `interview confirm` copies them into the profile; the render reads only the profile. | 01 T4, 02 T1 |
| SQ3 | The tree lists `uv.lock` and `pnpm-lock.yaml`, but resolving needs the network. | The render never writes lockfiles. `make setup` creates one only when missing, then always installs locked. Golden trees leave them out. | 02 T1, 07 T2 |
| SQ4 | `rekha check` is named in 02 and never defined. | `rekha check preflight <dir>` (init step 1: folder state and required tools) and `rekha check profile <file>` (schema). | 01 T7 |
| SQ5 | Only `rekha interview --answers` is specified, but each answer must be "saved at once" and the question logic is data. `answers.json` has no format. "Skip" has no meaning for open questions. | Add `interview next / answer / playback / confirm`, used by the init skill. `answers.json` = `{"answers": {…}, "nevers": […], "modules": {…}}`. A1–A3 can't be skipped; skipping B3 or H1 takes Rekha's proposals. | 01 T4, 05 T7 |
| SQ6 | Detailed questions are defaulted in v0, yet `regulated-high` covers append-only records (B5), and R019 needs E7. | v0 renders only the recommended value of each detailed question, except B5, E7 and F3, which a profile or answers file may set. Any other non-default detailed answer fails validation with "not supported in v0". B5 is a list of `"<module>.<Model>"`. | 01 T2, 03 T5 |
| SQ7 | A rule can name a target that doesn't exist at init (a table, a model, a module), while "no empty rules" says a rule matching nothing fails. | The render writes an empty shell for every module in `modules.layers` (same scaffold as `make new-module`). A rule whose model or table isn't written yet is `pending`: listed by `health` every time, as R-RULES already does for "rule without a test". | 01 T3, 03 T1 |
| SQ8 | Neither v0 sample profile is said to cover E3 = yes, E4 = yes or S1 = pilot, so R-TENANT, R-STAGE and jobs would ship with no installed proof. | `regulated-high` uses section 13's example answers (pilot, many organisations, jobs) plus an `immutable-record` and a `rule-test` never. | 07 T1 |
| SQ9 | The tree (04) still lists `.devcontainer/`, `tools/watchdog/`, `docs/cleanup.md`, which 12 moves to v0.1. Roles map `network` to sandbox settings (07). | v0 doesn't render `.devcontainer/` or `tools/watchdog/`. It does seed `docs/cleanup.md`, `docs/parked.md` and `docs/handoffs/learned.md` as headed, empty docs (skills point to them). Sandbox settings wait for v0.1 with the box; `roles.toml` carries `network` already. | 02 T8, 04 T7 |
| SQ10 | Re-render: what happens to an owned file the team edited, to an owned file no longer produced, and how a decided edit is recorded so `health` stops reporting it. | Render stops (exit 3) and lists drifted owned files unless `--overwrite-owned`. Owned files no longer produced are removed and reported. A decided edit is recorded by `tools/guard/accept_edit.py <path> --decision NNNN`, which updates the manifest entry's hash and adds `"decision"`. | 01 T5–T6, 04 T6, 06 T3 |
| SQ11 | `add-check` now writes the check by hand "following the capability's pattern" and records it in the profile "so a later render keeps it". Nothing ensures the two match. | Checks are data-driven: instances live in `tools/checks/<capability>.toml`, and each planted test is three lines calling a shared harness. A registry test fails if profile, data files, `docs/rules.md` and planted tests disagree. | 03 T1, 05 T5 |
| SQ12 | Formats shared by two subsystems but missing from 13. | See "Formats added" below; add them to section 13. | 03, 04, 06 |
| SQ13 | Init step 10 writes CODEOWNERS always; 03 and R-GUARDS make it Medium and up. | Medium and up only. | 03 T8 |
| SQ14 | R-STAGE's "check for new flag definitions" has no pattern, and v0 has no flag library. | Ban new settings named `FEATURE_*`, `ENABLE_*`, `*_ENABLED` in `config/`, `VITE_FEATURE_*` in the frontend, and imports of `waffle`, `flags`, `launchdarkly`. | 03 T2 |
| SQ15 | The tree lists `LICENSE`; the interview never asks the product's license. | Don't render `LICENSE`; the init report lists it as the owner's to-do. `NOTICE.md` is always rendered. | 02 T8 |
| SQ16 | R-CVE runs at PR and nightly, but no `make` target runs an audit, and exceptions have no home. | `make health ONLY=dep-audit` (no new target). Exceptions in `.rekha/exceptions.toml`. | 03 T7, 06 T1 |
| SQ17 | Wrappers: `deploy` has no host in v0 (E5 defaulted); the production reader's "ids, counts and codes only" has no rule a script can apply; `make add-dep`'s "some age and downloads" has no numbers. | No deploy wrapper in v0. `prod_query.py` (Low and Medium only): read-only transaction, 5 s timeout, 100-row cap, and it prints only numbers, booleans, dates, UUIDs and values matching `^[A-Z0-9_-]{1,32}$`; anything else shows as `<hidden>`. `add-dep`: first release at least 90 days old and at least 1,000 downloads last month, both in `tools/guard/config.toml`. | 04 T6 |
| SQ18 | `make agent` must set the agent identity's token as the only credential; where the token comes from isn't stated. Where the agent login and the owner's pinned account id are stored isn't either. | v0 supports a machine account added with `gh auth login`; the launcher reads `gh auth token --user <agent-login>` into the session's environment and refuses if it's missing. A GitHub App comes in v0.1. Store `"identities": {"owner_github_login": …, "owner_github_id": …, "agent_github_login": …}` in the profile at init step 10. | 04 T6, 05 T7 |
| SQ19 | Which decision the first rules cite; duplicate ids from parallel branches ("next free number" is per branch). | Init writes one decision, `0001-initial-setup.md`, quoting each B3 answer. `make decision` also counts ids on `origin/main`; a verify test fails on duplicate ids, and the later branch renumbers. | 01 T8 |
| SQ20 | "Score by area", `make health`'s exit code, the docs' `last_verified` limit, and the F2 screenshot widths have no values. | Score = passed ÷ applicable checks. Exit 0 unless `MIN_LEVEL=N` isn't met (exit 1) or a check crashed (exit 2). `limits.doc_fresh_days` = 90. Widths 390 and 1280 px, always both; F2 sets which is designed first. | 06 T1, 02 T7 |
| SQ21 | Section 13 still says `docs/rules.md` is read by "the R-PURE check"; 05 moved that to R-RULES. | Read it as R-RULES. | 03 T4 |
| SQ22 | Claude Code setting names come from the spec (`onFailure: "block"`, the hook `if` filter, `stop_hook_active`, the 8-block override). | 04 T1 checks each against the current Claude Code docs before any template is written. If the docs differ, the docs win and the difference is logged as a decision. | 04 T1 |

**Readings taken (no decision needed, each has a test):** `--force-with-lease` and `+refspec` count as force-push. The first commit of `init` is allowed on `main` while the repo has no commits. `.env.example` is covered by the `.env*` deny. R-DEPS's hook blocks raw installs at every level; Low/Medium/High changes only what `make add-dep` does with a doubtful package. The render seeds `docs/product.md` with A1 word for word; the init agent then edits it.

## The plans

| # | Plan | Builds | Needs |
|---|---|---|---|
| 01 | [core](01-core.md) | The `rekha` Python package: profile, interview, rules, manifest, render, CLI; `make decision`; `docs/rules.md` | — |
| 02 | [pack-django-react](02-pack-django-react.md) | The rendered repo: Makefile, verify ladder, backend, frontend, screen map, seed, docs, AGENTS.md | 01 T1–T6 |
| 03 | [checks](03-checks.md) | Every commit-time and CI-time rule with its planted violation; pre-commit; `verify.yml` | 01, 02 |
| 04 | [claude-adapter-and-roles](04-claude-adapter-and-roles.md) | `tools/guard/` (hooks, wrappers, CI diff checks), settings, `roles.toml`, role-split test | 01 T1–T6; T7 needs 02 T1; T9 needs 03 T1 |
| 05 | [skills-and-reviewers](05-skills-and-reviewers.md) | `/rekha:init`, `/rekha:health`, repo skills, review agents, vendored skills, issue and PR templates | 01 T4, T7; text tasks need only the spec |
| 06 | [health](06-health.md) | `core/health/` → `tools/health/`: levels 1–3, nightly workflow, issue filing | 01, 03, 04 |
| 07 | [rekha-ci-and-samples](07-rekha-ci-and-samples.md) | Sample profiles, golden renders, sample-repo CI, guard tests in CI, first plugin evals, the v0 acceptance run | all |

### Order and parallel work

At most 3–4 heavy agents at once.

1. **Wave 1:** 01 (one Opus builder, tasks in order). In parallel: 05 T1–T2 (vendoring, adapted skills; Sonnet), which need only the spec.
2. **Wave 2,** once 01 T6 is merged (the interfaces below are then fixed): 02 backend tasks (Sonnet) ∥ 02 frontend tasks (Sonnet) ∥ 04 T1–T6 (Opus; guard logic is plain Python, independent of the pack) ∥ 05 T3–T6 (Sonnet).
3. **Wave 3,** once 02 is merged: 03 (Opus and Sonnet by task) ∥ 04 T7–T9 ∥ 07 T1–T3 (profiles, golden harness).
4. **Wave 4:** 06 ∥ 05 T7–T9 (init and health skills, QA agent).
5. **Wave 5:** 07 T4–T7.

Each plan is one branch (`v0-0N-<name>`), one PR, merged by the owner. Never commit to `main`.

### Who builds, who reviews

Each task names both. Sonnet builds templates, UI, docs and skill text; Opus (xhigh) builds risky code (render engine, guards and hooks, roles and security, health, auth). A Sonnet build is reviewed by Opus; an Opus build by a second Opus or a Fable pass. The reviewer checks the diff against the plan task and the spec lines it cites, fixes gaps with a test, and reports what it checked and fixed. No task is done before that.

## Interfaces between the plans

Formats in section 13 are binding: `profile.json`, `interview.toml`, `pack.toml`, `manifest.json`, `layers.toml`, `roles.toml`, `docs/rules.md`, decision files.

### Plugin layout (section 02)

```
.claude-plugin/{plugin.json,marketplace.json}
bin/rekha                   sh shim → uv run python -m rekha
pyproject.toml  Makefile  tests/
core/rekha/                 the Python package (import name: rekha)
core/{profile.schema.json,interview.toml,rules.toml,capabilities.toml,levels.toml}
core/files.toml  core/templates/     stack-neutral rendered files
core/guard/                 → tools/guard/   (plain Python, copied, stdlib only)
core/health/                → tools/health/  (plain Python, copied, stdlib only)
packs/django-react/{pack.toml,files.toml,templates/,checks/,planted/}
adapters/claude/{files.toml,templates/,vendor/}
skills/{init,health}/SKILL.md
evals/{profiles/,cases/,transcripts/}
```

### Python API (plan 01 produces; all others consume)

```python
load_profile(path: Path) -> Profile                       # rekha.profile
validate_profile(data: dict, *, draft: bool = False) -> list[Problem]   # Problem(path, message, fix)
load_pack(rekha_root: Path, name: str) -> Pack            # rekha.pack
resolve_rules(profile: Profile, pack: Pack) -> list[RuleInstance]       # rekha.rules
derive(profile: Profile) -> Derived                       # rekha.derive
build_context(profile: Profile, pack: Pack) -> dict       # rekha.context
render(profile_path: Path, out_dir: Path, *, overwrite_owned: bool = False) -> RenderResult   # rekha.render
```

- `RuleInstance(id, slug, text, level, source, checks, moments, state)`: `slug` is the id lower-cased with `_` (`R-NEVER-1` → `r_never_1`); `source` is `default` or `never`; `checks` is a tuple of `CheckSpec(capability, params)`; `state` is `active`, `pending` or `prose-only`.
- **Render context keys** (every template may use these and no others): `profile`, `answers`, `strictness` (`low`/`medium`/`high`), `flags` (`has_ui`, `has_db`, `has_api_contract`, `has_jobs`, `has_ai`), `roles` (A2), `modules` (`layers`, `critical`, `first`, `first_feature`), `rules`, `checks_by_capability`, `derived`, `versions`, `limits`, `created`.
- **CLI:** `rekha interview next|answer|playback|confirm`, `rekha interview --answers FILE --out DIR`, `rekha render --profile FILE [--out DIR] [--overwrite-owned]`, `rekha check preflight|profile`. Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift.

### `files.toml` (one per layer: core, pack, adapter)

```toml
schema_version = 1
[[file]]
src = "templates/Makefile.j2"     # .j2 is rendered; anything else is copied byte for byte
dest = "Makefile"
kind = "owned"                    # owned | seeded | vendored
when = "true"                     # a Jinja expression over the context
mode = "644"
[[tree]]
src = "guard"
dest = "tools/guard"
kind = "owned"
```

Two layers writing the same `dest` is an error. `pack.toml` capability tables gain two optional keys beside `template` and `planted`: `dest` (default `tools/checks/<capability>.toml`, with `-` written as `_`: `banned_api.toml`) and `planted_dest` (default `backend/tests/rules/planted/{{ rule.slug }}.py`).

### Formats added (SQ12)

| File | Shape | Writer → reader |
|---|---|---|
| `profile.json` additions | `modules` (SQ1), `created` (ISO date; stamps `last_verified`, so output depends only on the profile), `identities` (SQ18), `limits.doc_fresh_days` | 01 → all |
| `manifest.json` additions | every entry has `sha256` and `mode` (vendored too); optional `decision` | 01 → 04, 06 |
| `tools/checks/<capability>.toml` | `[[instance]] rule = "R-NEVER-1"`, then that capability's params, `message`, `fix` | 03 → 03, 06 |
| `tools/checks/rules.json` | the resolved rule list: `[{"id","slug","state","capabilities"}]` | 03 (render) → 03, 06, 07 |
| `tools/guard/config.toml` | `protected_branches`, `[deny_read]`, `[generated]`, `[immutable]`, `[tests]`, `[ask]`, `[dep]`, `[stop]`, `[merge]` | 04 (from rules) → guards |
| `.rekha/logs/hooks.jsonl` (git-ignored) | `{"ts","hook","tool","rule","decision":"allow\|block\|ask","ms","session"}`; never the command or file text | 04 → 06 |
| `.rekha/logs/wrappers.jsonl` (git-ignored) | `{"ts","script","who","args","decision_id","result"}` | 04 → 06 |
| `.rekha/logs/verify.jsonl` (git-ignored) | `{"ts","level":"fast\|verify\|full","seconds","ok","head"}` | 02 → 06 |
| `.rekha/exceptions.toml` | `[[exception]] rule, target, reason, expires (date), decision` | owner → 03, 06 |
| `backend/modules/ai/live.toml`, `evals/<job>/v<N>.json` *(if B4)* | `[jobs] <job> = <version>`; record: `{job, version, settings:{model,temperature,tools}, runs_per_case (≥ 3), cases, passed, safety_failed, kind:"auto\|manual", evidence}` | 04 wrapper → 03 test |
| `make health` JSON | `{"schema_version":1,"level":n,"areas":{name:{"passed","applicable"}},"findings":[{"id","area","level","status":"fail\|na\|pending\|info","what","where","fix"}]}` | 06 → 05, 07 |

### A check's error message (05; every plan)

```
R-CLOCK broken in backend/modules/orders/checkout/service.py:42: datetime.now() used.
Fix: use core.api.now(). Why: docs/rules.md#r-clock
```

One function writes it everywhere: `broken(rule_id, path, line, what, fix) -> str` in `tools/checks/report.py` (03 T1), also imported by `tools/guard/` and `tools/health/`.

### Which plan owns which rule

Tier 1 is what `regulated-high` renders; tier 2 is what only Low or Medium profiles use (section 12's build order).

| Rules | Owner | Tier |
|---|---|---|
| R-CLOCK, R-ENV, R-TODO, R-LINKS, R-PURE, R-LAYERS, R-LOGS, R-PII, R-RULES, R-MAP, R-APPEND, R-AI (test half), R-NAV, R-ROLES, R-A11Y, R-TOKENS, R-STATES, R-COOLDOWN, R-LOCK, R-CVE, R-SAST, R-SECRETS (scan half), R-PR, R-GUARDS (CODEOWNERS half), R-TENANT, R-STAGE | 03 | 1 |
| R-GIT, R-MERGE, R-TESTS, R-GEN, R-MIGR, R-DONE, R-ASK, R-DEPS, R-SECRETS (deny half), R-ROLESPLIT, R-GUARDS (hash half), R-AI (go-live wrapper) | 04 | 1 |
| R-NEVER-n: `banned-api`, `boundary`, `immutable-record`, `scoped-data`, `pii-guard`, `rule-test` | 03 | 1 |
| R-NEVER-n: `immutable-path`, `generated-path`, `ask-gate` | 04 (config) + 03 (planted) | 1 |
| Low and Medium variants: `add-dep` warn and block modes, cooldown 1 and 3 days, audit weekly and per PR, no Semgrep at Low, `prod_query.py`, C2 ≠ person | 03 T9, 04 T6 | 2 |

## v0 is done when (section 01)

| # | Test | Proven by |
|---|---|---|
| 1 | Rekha's CI renders the v0 sample profiles; each repo's verify passes and every planted violation is caught | 07 T4 |
| 2 | `/rekha:init` on an empty folder, answered for the first user's product, gives a repo whose verify passes first time, no hand fixes | 07 T7 (owner-run) |
| 3 | Each "never" answer produced a check that fails on a planted violation | 03 (every task), 07 T4 step 4 |
| 4 | A second person runs the repo's `task` skill on a small task end to end | 07 T7 (person-run) |
| 5 | The plugin's own evals pass | 07 T6 |

## If time runs short (section 12)

These move to v0.1, in this order: (1) the QA agent (05 T9); (2) plugin evals beyond the first few cases (07 T6 keeps three); (3) the design reviewer (05 T6's last agent; the `design` skill and UI checks stay). Checks, planted violations, render and interview never wait. Unattended running, the box and health level 4 are already v0.1.

## Rules for every plan

- Never name the first or second user's product, company or people (R010). Examples use orders and shops. Never copy private code (R006).
- No cost figures anywhere.
- Behaviour the spec doesn't state is not built: it's added to "Spec questions" here with a recommendation.
- Python 3.13 through uv; Jinja2 templates; pytest. No `jq`, no shell logic beyond thin shims (R025).
