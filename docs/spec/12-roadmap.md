# 12 · Roadmap

What gets built when. v0 is cut to fit the time box (R003: 1–2 days, two people; R015: `init` plus a basic `health`). Anything that doesn't fit goes to v0.1, not into a longer v0.

## v0: a new repo that works first time

**Goal:** `/rekha:init` on an empty folder gives the first user's product a repo whose checks pass first time, and whose rules catch planted mistakes.

**Done when:** the five tests in section 01 pass.

### What's in it

| Part | Contents | Sections |
|---|---|---|
| Core | Profile schema; `core/interview.toml` (questions, dependencies, what each derives); `rekha interview --answers`; `rekha render`; the manifest (owned vs seeded); `make decision` | 02, 03, 06 |
| Interview | The 12 core questions, plus F1 and F2 when there's a UI, plus H1 Critical; everything else defaulted and listed | 03 |
| Django + React pack | The repo tree, tool configs, seed data with a demo login per role, `nav.ts` and `links.ts`, the devcontainer | 04 |
| Checks | Every rule in section 05 at all three strictness levels, each with its planted violation; CI `verify` and `nightly` | 05, 09 |
| Claude Code adapter | Settings, deny rules, hook shims calling `tools/guard/`, `CLAUDE.md = @AGENTS.md` | 05, 06 |
| Roles | `.rekha/roles.toml`, wrapper scripts, the role-split test (the chat-bot role only if E7) | 07 |
| Repo skills | `task`, `report`, `design`, `tdd`, `debugging`, `add-check`, and the pack skills | 08, 09 |
| Review agents | Spec, safety, migration, security, design | 09 |
| Health | `/rekha:health` and `make health`: levels 1–3, with the fix for each finding | 10 |
| Rekha's tests | Layers 1–3 on every PR; a first small set of plugin evals | 11 |

### Who builds what

| | Person A | Person B |
|---|---|---|
| Day 1 | Core: profile, interview data, render, manifest, the `init` skill | Pack: repo tree, tool configs, the checks with planted violations, CI |
| Day 2 | Claude adapter, roles, repo skills, review agents, `health` | Sample profiles and layers 1–3 in CI; then the first user's run (section 01, test 2) together |

Each part gets an agent's build and a different agent's review, as the owner's working rules require.

### What slips first if day 2 runs out

In this order, each moved to v0.1:

1. The QA agent.
2. Health level 4 and the unattended box.
3. The plugin evals beyond the first few cases.
4. The design reviewer. The `design` skill and the UI checks stay.

The checks, planted violations, render and interview never slip. They are the product.

## v0.1: what the first user's real use shows (the week after)

- Everything that slipped from v0.
- **Running unattended:** the box, budgets, the watchdog, health level 4 (sections 07, 10).
- **The nightly job's cleanup sweep, the cleanup ledger and the weekly cleanup** (section 10).
- **Repo behaviour evals:** Rekha vs a bare repo (section 11). The first honest numbers.
- Fixes from the first user's first week, each with a test.

## v1: open to everyone

**Public release** happens only after the behaviour evals have run, so the launch states what they showed, including where Rekha didn't win.

| Item | Why |
|---|---|
| **Measuring agents (R013):** merge rate, reverts, fix rounds, time to merge, tokens per task | So a team can see whether its setup is helping |
| `/rekha:rule` | Add a "never" later through the interview, not by editing the profile |
| `/rekha:upgrade` | Re-render owned files from a newer Rekha; seeded files stay the team's |
| `/rekha:adopt` | Existing repos: audit, score, then the ratchet (counts that can only go down) |
| Adapters for Codex, Cursor and Gemini CLI | AGENTS.md already works for them. Add their hook and settings files, calling the same `tools/guard/` |
| Detailed interview questions | The full set from section 03, for teams that want them |

## Later

- **More stack packs.** Candidates: FastAPI + React, Node/TypeScript full stack, Rails. Each follows the pack contract (section 06).
- **Monorepos** with several apps (`apps[]` in the profile).
- **Teams:** several owners, decisions by area, code owners per module.
- **A marketplace listing,** once the evals and the first users' results support it.

## Not planned

- Writing the product's features.
- Running CI or hosting for the user.
- A hosted dashboard or account: Rekha stays a plugin and files in the user's repo.
- Weakening a check to make adoption easier. `adopt` uses the ratchet instead.

## Open for the owner

1. **The day split above:** who is Person A and who is Person B? *(Recommended: whoever knows the first user's pilot setup best takes the pack and checks, Person B.)*
2. **The v0 slip order:** is it right? *(Recommended: as listed. The QA agent goes first because it's the hardest to calibrate.)*
