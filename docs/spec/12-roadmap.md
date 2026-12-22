# 12 · Roadmap

What gets built when. v0 is `init` plus a basic `health` (R015), built by agents with the owner watching (R023). Anything that doesn't fit goes to v0.1, not into a longer v0.

## v0: a new repo that works first time

**Goal:** `/rekha:init` on an empty folder gives the first user's product a repo whose checks pass first time, and whose rules catch planted mistakes.

**Done when:** the five tests in section 01 pass.

### What's in it

| Part | Contents | Sections |
|---|---|---|
| Core | The file formats in section 13; `core/interview.toml` (questions, dependencies, what each derives); `rekha interview --answers`; `rekha render`; the manifest (owned, seeded or vendored); `make decision` | 02, 03, 06 |
| Interview | The 13 core questions (A0 Name and H1 Critical included), plus F1 and F2; every detailed question defaulted and listed | 03 |
| Django + React pack | The repo tree, tool configs, seed data with a demo login per role, `nav.ts` and `links.ts` (the devcontainer comes in v0.1, with unattended running) | 04 |
| Checks | Every rule in section 05, each with its planted violation; CI `verify` and `nightly`. Built in this order: the rules the first user's High profile needs first, then those only Low or Medium profiles use | 05, 09 |
| Claude Code adapter | Settings, deny rules, hook shims calling `tools/guard/`, `CLAUDE.md = @AGENTS.md` | 05, 06 |
| Roles | `.rekha/roles.toml`, wrapper scripts, the role-split test (the chat-bot role only if E7) | 07 |
| Repo skills | `task`, `report`, `design`, `tdd`, `debugging`, `add-check`, and the pack skills | 08, 09 |
| Review agents | Spec, safety, migration, security, design; the QA agent | 09 |
| Health | `/rekha:health` and `make health`: levels 1–3, with the fix for each finding | 10 |
| Rekha's tests | Layers 1–3 on every PR with the two v0 sample profiles; a first small set of plugin evals | 11 |

### How v0 is built and proven

1. **Agents build Rekha v0** with the owner watching. Each part gets one agent's build and a different agent's review.
2. **The owner onboards the first user's final product** with `/rekha:init` on a new, empty repo, and looks at what it wrote.
3. **The owner records what Rekha got wrong,** in two kinds:
   - **missed:** Rekha should have done it. Rekha is fixed now, with a test, and the repo is re-rendered from its saved profile;
   - **not reached yet:** it only matters once the product grows. It goes into the roadmap.
4. **The first flow is built** (the interview's A3) in the new repo with the `task` skill. The owner reads the code it produces.
5. **Lessons from that flow** go back into Rekha the same way. This loop repeats for each flow.

### If time runs short

Some parts can wait a week without hurting the first user. If v0 takes longer than planned, these move to v0.1, in this order:

1. The QA agent.
2. The plugin evals beyond the first few cases.
3. The design reviewer. The `design` skill and the UI checks stay.

(Unattended running, the box and health level 4 are already planned for v0.1.)

The checks, planted violations, render and interview never wait. They are the product.

## v0.1: what the first user's real use shows (the week after)

- **A readiness score for existing repos:** `/rekha:health` on a repo Rekha didn't set up. Read-only: it changes nothing. It gives a level and a worst-first list with fixes, using the stack-neutral checks plus whatever the matching pack can check. This is the first step of `adopt`, available early. Built (R100): `rekha health --repo`, which `/rekha:health` runs there (sections 02 and 10).

- Everything that slipped from v0.
- The other two sample profiles and the toy second pack (section 11).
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
| `/rekha:adopt` | Existing repos: score, then write the setup and pin today's violations in the ratchet (counts that can only go down). The second user is an existing JavaScript repo (React + Node), so adopt needs a Node backend pack too |
| Adapters for Codex, Cursor and Gemini CLI | AGENTS.md already works for them. Add their hook and settings files, calling the same `tools/guard/` |
| Detailed interview questions | The full set from section 03, for teams that want them |

## After v0, as an add-on: a break-in test (2026-12-19, R083)

`/rekha:pentest`, offered and never forced: agents try to break into the app on the owner's own computer, set up there with made-up data, and never into a live site. A local page shows the attempts as they happen, with the feel of a game: what was tried, what held and what was found, with the tokens used beside it. Results are kept, so runs can be compared. The owner picks how far it goes and sees first that going deeper costs more. Two notes of ours: a finding stays out of a public repo until it is fixed, and each hole becomes a failing test. Open for the owner when it is planned: the levels (Quick or Deep), and where results are stored.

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

## Decided

- How v0 is built and proven, and the onboarding loop (R023).
- A read-only readiness score for existing repos in v0.1; full `adopt` in v1 (R024).

## Addition (2026-12-21, R041 to R058): what plan 08 put in v0, and what it moved to v0.1

Recorded with plan 08 T14.

**v0 gains** (built, pull requests #12 to #28 and #42): the facts file and the owned root `CLAUDE.md` (R033); decision tags, derived supersession and immutable decisions (R041, R042); `make context` for a module or a feature, and `CHANGED=1` for a change, in three tiers (R049); flows across modules in three kinds, with the later-action record and stated recovery (R043, R044); a rule's life, pending to active, and at High rule tests through every way in (R046, R050); feature plans with evidence and a resume routine (R046, R050); auto memory off (R045); Postgres pinned by digest (R048); a critical module added later in one operation; the six acceptance scenarios. The review agents in v0 are four: the design reviewer and the QA agent moved to v0.1 (PQ7). Plan 09, the production reader, moved to v0.1 whole (R064); production reads are off in v0 (R057).

**v0.1 gains:**

- `rekha change` and the seed-changed gate (R033);
- checks on flows, beyond the scaffold's refusals and the generated tests;
- a look-up at the provider after an unknown outcome, instead of a person;
- function-level gateways (v0's are file-level);
- the automatic break-the-rule proof, CI-posted test evidence, transitive action pinning and duplication in `health` (R050);
- the reminder to run `make context` as a hook, if the proof shows agents skip it (R046);
- a short form for a long never, asked in the playback;
- a symbol map;
- the growth eval: a bare repo, Rekha, and Rekha with context, after 10, 50 and 100 features;
- layered rulesets, so the owner skips review but never CI (R055);
- the design reviewer and the QA agent (PQ7).

Plan 08's with-and-without proof (T15) stays in v0, unbuilt: it makes paid model calls and waits for the owner's yes (`docs/plans/v0/acceptance.md`).
