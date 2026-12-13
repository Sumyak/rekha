# 06 · Extension: core, stack packs and agent adapters

Rekha is built so a new stack or a new agent tool is a new folder, not a change to the core. This is the hexagonal idea used where it pays off: the core knows nothing about Django or Claude, and packs and adapters plug in.

```
core/                 stack- and agent-neutral
  ├─ packs/<stack>/   how a stack implements the core's capabilities
  └─ agents/<tool>/   how an agent tool receives rules, hooks and skills
```

## Core (never stack-specific)

- **The interview and `profile.json` schema:** product, stage, risk, never rules, roles, decisions.
- **Rule capabilities:** stack-neutral ids that every rule maps to:
  - `boundary`, `banned-api`, `generated-path`, `immutable-path`, `immutable-record`;
  - `scoped-data`, `secret-scan`, `deny-read`, `git-guard`, `merge-guard`;
  - `test-integrity`, `stop-check`, `guard-owners`, `pii-guard`, `ai-gate`;
  - `ask-gate`, `log-shape`, `nav-map`;
  - `dep-gate`, `dep-cooldown`, `dep-lock`, `dep-audit`, `sast` (section 05);
  - `role-split`, `pr-shape` (sections 07, 08);
  - `a11y`, `design-tokens`, `ui-states` (section 09).
- **Decisions, the manifest (owned vs seeded), health scoring, the task flow, the report style.**
- **Guard logic** (`tools/guard/`), plain scripts that read a tool call and decide.

## A stack pack (`packs/<stack>/pack.toml`)

Every pack must provide:

| Item | Example (Django + React) |
|---|---|
| `detect` | `manage.py` and `package.json` exist |
| `requires` | uv, node, docker |
| Capability flags | `has_ui`, `has_db`, `has_api_contract`, `has_jobs`, `has_ai` |
| Its own questions | Sign-in options, job queue |
| Command map | `setup`, `fmt`, `lint`, `typecheck`, `test`, `verify-fast`, `verify`, `verify-full`, `api`, `new-module`, `new-feature`, `screens` |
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

## An agent adapter (`agents/<tool>/`)

| Item | Claude Code (v0) | Others (later) |
|---|---|---|
| Instructions file | `AGENTS.md` + `CLAUDE.md` = `@AGENTS.md` | Codex reads AGENTS.md (32 KiB cap, unverified); Gemini CLI needs an opt-in (unverified); Cursor reads AGENTS.md |
| Hook shims | `.claude/settings.json` → `tools/guard/*` | `.codex/hooks.json`, `.cursor/hooks.json` call the same scripts (similar events and exit-2 blocking; to verify per tool) |
| Permissions | allow / ask / deny lists | Per tool |
| Skills | `.claude/skills/` (`disable-model-invocation` is Claude-only) | Skills are an open format; side-effect skills need each tool's own "don't auto-run" setting |

**The floor for every agent, and for people:** git hooks, CI, branch protection and code owners. Agent hooks only add earlier feedback on top.

## Teams bigger than two

- `CODEOWNERS` from the interview's decider and owners.
- Decisions as one file each, so parallel work never conflicts.
- Per-person agent settings stay in `settings.local.json` (not committed).
- **The ownership path for skills:** a personal skill proves itself, then moves to the team's skills by a PR with a decision.

## Adding a stack later (how we'll know the seam works)

v1 adds a second pack (likely Node/TypeScript backend + React) **without editing `core/`**. Any core change it needs is a design bug, logged as a decision.
