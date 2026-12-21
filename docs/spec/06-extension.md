# 06 · Extension: core, stack packs and agent adapters

Rekha is built so a new stack or a new agent tool is a new folder, not a change to the core. This is the hexagonal idea used where it pays off: the core knows nothing about Django or Claude, and packs and adapters plug in.

```
core/              stack- and agent-neutral
packs/<stack>/     how a stack implements the core's capabilities
adapters/<tool>/   how an agent tool receives rules, hooks, skills and review agents
```

(Adapters aren't in an `agents/` folder: Claude Code would load every `.md` there as the plugin's own subagent.)

## Core (never stack-specific)

- **The interview and `profile.json` schema:** product, stage, risk, never rules, roles, decisions.
- **Rule capabilities:** stack-neutral ids that every rule maps to:
  - `boundary`, `banned-api`, `generated-path`, `immutable-path`, `immutable-record`;
  - `scoped-data`, `secret-scan`, `deny-read`, `git-guard`, `merge-guard`;
  - `test-integrity`, `stop-check`, `guard-owners`, `pii-guard`, `ai-gate`;
  - `ask-gate`, `log-shape`, `nav-map`;
  - `dep-gate`, `dep-cooldown`, `dep-lock`, `dep-audit`, `sast` (section 05);
  - `role-split`, `pr-shape`, `doc-fresh`, `rule-test` (sections 05, 07, 08);
  - `a11y`, `design-tokens`, `ui-states` (rules in section 05, designed in section 09).
- **Decisions, the manifest (owned, seeded or vendored), health scoring, the task flow, the report style.**
- **Guard logic** (`tools/guard/`), plain scripts that read a tool call and decide.

## A stack pack (`packs/<stack>/pack.toml`)

Every pack must provide:

| Item | Example (Django + React) |
|---|---|
| `detect` | `manage.py` and `package.json` exist |
| `requires` | uv, node, docker, gh |
| Capability flags | `has_ui`, `has_db`, `has_api_contract` (all true for the v0 pack); `has_jobs`, `has_ai` from E4 and B4; `has_sensitive_data` from B2 (2026-12-19, R083) |
| Its own questions | Sign-in options, job queue |
| Command map | The `make` targets listed in section 04, each mapped to the stack's own commands |
| Capability → check map | `boundary` → import-linter + eslint-plugin-boundaries; `banned-api` → ruff banned-api + ESLint restricted syntax; `immutable-record` → Postgres trigger |
| Planted-violation fixtures | One per capability it implements |
| Scaffolds | Module and feature shapes |
| CI fragment | Jobs for `verify` and nightly |
| Versions | Pinned versions of every tool it installs |

**Capabilities a pack doesn't have simply drop the rules and questions that need them:**
- no UI: no F questions, screenshots, QA agent or `nav-map`;
- no database: no migration, tenant or append-only rules;
- no API contract: no client drift check.

That's how a CLI tool or a library still gets a sensible setup.

**Monorepos:** the profile holds `apps[]`, each app with its own pack and path. Rules and verify commands run per app, and the boundary map can span apps.

## An agent adapter (`adapters/<tool>/`)

| Item | Claude Code (v0) | Others (later) |
|---|---|---|
| Instructions file | `AGENTS.md` + `CLAUDE.md` = `@AGENTS.md` | Codex reads AGENTS.md (32 KiB cap, unverified); Gemini CLI needs an opt-in (unverified); Cursor reads AGENTS.md |
| Hook shims | `.claude/settings.json` → `tools/guard/*` | `.codex/hooks.json`, `.cursor/hooks.json` call the same scripts (similar events and exit-2 blocking; to verify per tool) |
| Permissions | allow / ask / deny lists, one set per role from `.rekha/roles.toml` (section 07) | Per tool |
| Skills | `.claude/skills/` (`disable-model-invocation` is Claude-only) | Skills are an open format; side-effect skills need each tool's own "don't auto-run" setting |

**The floor for every agent, and for people:** git hooks, CI, branch protection and code owners. Agent hooks only add earlier feedback on top.

## Teams bigger than two

- `CODEOWNERS` from the interview's decider and owners.
- Decisions as one file each, so parallel work never conflicts.
- Per-person agent settings stay in `settings.local.json` (not committed).
- **The ownership path for skills:** a personal skill proves itself, then moves to the team's skills by a PR with a decision.

## Adding a stack later (how we'll know the seam works)

A toy second pack in v0.1 (section 11) proves the seam early. v1 adds the first real one (Node/TypeScript backend + React, for the second user) **without editing `core/`**. Any core change it needs is a design bug, logged as a decision.

## Addition (2026-12-21, R100): a pack's part of the readiness score

A pack may add checks to the read-only readiness score of a repo Rekha didn't set up (section 10's addition of this date), as data in `pack.toml`; no code of the pack runs:

```toml
[readiness]
stacks = ["Python", "JavaScript"]   # the stacks its checks cover, as the score names them

[[readiness.check]]
id = "types-backend"                # shown as <pack>.<id>
level = 2                           # 1-3
what = "the backend's types are never checked, …"
where = "backend/pyproject.toml"    # where the fix goes
fix = "add a [tool.pyright] table to backend/pyproject.toml, …"
any_of = [{ file = "backend/pyrightconfig.json" }, { file = "backend/pyproject.toml", contains = "[tool.pyright" }]
```

A pack is matched when every path in its `detect` is in the repo. Each check passes when any `any_of` file (a pattern, `*` crossing folders) is in git and, where given, holds the text `contains`. The pack's stacks are then said to be checked by it. The django-react pack checks the backend's and the frontend's lint and type settings and `makemigrations --check` in CI. The Node pack (v1) adds its own the same way, without a change to core, with one limit today: `stacks` can only name a stack core's table names (JavaScript, Python, Go, Rust, Ruby, PHP, Java, in `core/rekha/readiness/checks.py`), as that table is what finds a stack's manifests. A pack for a stack core doesn't know needs a line there first (or a later way for a pack to name its own manifests).
