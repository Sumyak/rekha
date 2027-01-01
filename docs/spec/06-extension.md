# 06 · Extension: core, stack packs and agent adapters

Rekha is built so a new stack or a new agent tool is a new folder, not a change to the core. This is the hexagonal idea used where it pays off: the core knows nothing about Django or Claude, and packs and adapters plug in.

```
core/              stack- and agent-neutral
parts/<name>/      a piece that several packs share: the React front end
packs/<stack>/     how a stack implements the core's capabilities
adapters/<tool>/   how an agent tool receives the pages, the guard and the skills
```

(Adapters aren't in an `agents/` folder: Claude Code would load every `.md` there as the plugin's own subagent.)

## Core (never stack-specific)

- **The interview and the profile's schema.**
- **What is at stake,** as data (`core/stakes.toml`, section 03).
- **Rule capabilities,** the stack-neutral kinds every rule maps to (`core/capabilities.toml`):
  - borders and code: `boundary`, `banned-api`, `generated-path`, `immutable-path`, `immutable-record`, `log-shape`;
  - data and secrets: `scoped-data`, `pii-guard`, `secret-scan`, `deny-read`;
  - ways of working: `git-guard`, `test-integrity`, `ask-gate`, `rule-test`, `pr-shape`, `doc-fresh`;
  - packages: `dep-cooldown`, `dep-lock`, `dep-audit`, `sast`;
  - AI and screens: `ai-gate`, `nav-map`, `a11y`, `design-tokens`, `ui-states`.
- **Decisions, rules, plans and `make context`; the manifest (owned, seeded or vendored); the tools' archive; health.**

## A stack pack (`packs/<stack>/pack.toml`)

Every pack must provide:

| Item | Example (Django + React) |
|---|---|
| `detect` | `manage.py` and `package.json` exist |
| `requires` | uv, node, docker, gh |
| Capability flags | `has_ui`, `has_db`, `has_api_contract` (all true for the v0 pack); `has_jobs`, `has_ai`, `has_sensitive_data` come from the answers |
| Command map | The `make` targets listed in section 04, each mapped to the stack's own commands |
| Capability → check map | `boundary` → import-linter + eslint-plugin-boundaries; `banned-api` → ruff banned-api + ESLint; `immutable-record` → Postgres trigger |
| Planted-violation fixtures | One per capability it implements |
| Scaffolds | Module and feature shapes |
| CI | `verify` and nightly |
| Versions | Pinned versions of every tool it installs |

**Capabilities a pack doesn't have simply drop the rules and questions that need them:** no UI, no F questions and no screen rules; no database, no migration, tenant or append-only rules; no API contract, no client drift check. That's how a CLI tool or a library still gets a sensible setup.

**Monorepos:** the profile holds `apps[]`, each app with its own pack and path. Rules and verify commands run per app, and the boundary map can span apps.

**Where a stack keeps its things** is data too: `[layout]` in `pack.toml` (section 13). The render writes it into the repo as `tools/stack.toml`, and the core's tools, checks and health read the folders, file endings and commands there. None of them names a stack's folder for itself, unless it first looks whether the folder is there.

**How a stack speaks** in the pages and skills that every stack gets: `words.j2` in the pack, a page of short phrases ("a Django migration"), which the adapters' skills take in. A skill that wraps a scaffold is written only where the pack has that `make` command.

**A rule without a check.** A standard rule keeps the checks the pack has, and is dropped when none is left. The playback and `make health` name those rules, and the rules that are checked only in part. An owner's own never is not dropped: the interview refuses one that this stack can't check, and offers to write it down as `prose-only`.

## A part (`parts/<name>/`)

A piece that more than one pack uses, such as the React front end (`parts/react/`). A pack lists it under `parts`; its files, checks, commands and versions then come with it, and where both say a command, a version, a check or a layout key, the pack wins; a file has one writer, so a pack can't replace a part's. What the part asks of the pack is in its `README.md`, and under `needs` in `part.toml`: a pack without it doesn't load.

## An agent adapter (`adapters/<tool>/`)

Four are built, and every new repo gets all four, with no question: nobody knows at the start who will open it, or with what. A folder holds the tool's settings and a `README.md` with what the tool can't do.

| Item | Claude Code | Codex | Cursor (Grok Build) | Gemini CLI and Antigravity |
|---|---|---|---|---|
| Pages | `AGENTS.md`; `CLAUDE.md` = `@AGENTS.md` and `@docs/facts.md` | `AGENTS.md`, which names the facts page | `AGENTS.md` | `.gemini/settings.json` names `CLAUDE.md`; Antigravity reads `AGENTS.md` |
| What runs the guard | `.claude/settings.json` | `.codex/hooks.json` | `.cursor/hooks.json`; its terminal program `.claude/settings.json` | `.gemini/settings.json`; `.agents/hooks.json` |
| Permissions | Deny rules for secrets files | The person's own | Its terminal program keeps to Claude Code's deny rules | The person's own |
| Skills | `.claude/skills/` | `.agents/skills`, a link to it | Either one, each skill once | `.agents/skills` |
| Before it works | Trust the folder | Trust the folder, and the guard in `/hooks` | Trust the folder | Trust the folder |

**One guard.** `.claude/guard/guard.py` takes a call in any of these programs' words, turns it into Claude Code's (`calls_in`), and judges that. So a rule is written once. It refuses with exit code 2, and for Antigravity with the answer it asks for. It refuses an agent's changes to the files that run it; a script that an agent writes and runs gets past that, as it does in Claude Code (section 05). A tool it doesn't know is judged by what it carries: a command, a patch or a path. **It sees only the tools its settings name:** a tool that a program adds later isn't seen until Rekha names it.

The other adapters run the guard that `claude` brings, so a profile always has that one.

**What was tried** (`docs/research/other-agents.md`): Codex, Gemini CLI and Cursor's terminal program ran for real, with scripted answers in place of a model. Of Cursor's app only the code that runs hooks did, and Antigravity was built from its documentation.

**The floor for every agent, and for people:** git hooks, `make verify`, CI and branch protection. The guard only adds an earlier stop on top.

## Teams bigger than two

- Decisions as one file each, so parallel work never conflicts.
- Per-person agent settings stay in `settings.local.json` (not committed).
- **The ownership path for skills:** a personal skill proves itself, then moves to the team's skills by a PR with a decision.

## Adding a stack later (how we'll know the seam works)

A toy pack proves the seam (section 11; `tests/fixtures/stacks/packs/toy-cli`): a command in plain JavaScript, with no screens, no database and no API. It is never offered to anyone. v1 adds the first real one (Node/TypeScript backend + React, for the second user) **without editing `core/`**. Any core change it needs is a design bug, logged as a decision.

## A pack's part of the readiness score (R100)

A pack may add checks to the read-only readiness score of a repo Rekha didn't set up (section 10), as data in `pack.toml`; no code of the pack runs:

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
