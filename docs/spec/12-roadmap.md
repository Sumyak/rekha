# 12 · Roadmap

What gets built when. v0 is `init` plus a basic `health` (R015), built by agents with the owner watching (R023). Anything that doesn't fit goes to v0.1, not into a longer v0.

## v0: a new repo that works first time

**Goal:** `/rekha:init` on an empty folder gives the first user's product a repo whose checks pass first time, and whose rules catch planted mistakes.

**Done when:** the tests in section 01 pass.

### What's in it

| Part | Contents | Sections |
|---|---|---|
| Core | The file formats in section 13; the questions as data; `rekha interview` and `rekha render`; the manifest; Rekha's tools as one locked file | 02, 03, 06, 13 |
| Interview | The core questions, then the offer of 6 more; every other question defaulted and listed | 03 |
| Django + React pack | The repo tree, tool configs, the scaffolds, seed data with a demo login per role, the screen map | 04 |
| Checks | Every rule in section 05, each with its planted violation; the same checks in CI, or on the owner's computer where CI doesn't run | 05 |
| Claude Code adapter | The guard for what can't be undone, deny rules, `CLAUDE.md` | 05, 07 |
| Repo skills | One per scaffold, `add-check`, and `design` for an app with screens | 09 |
| Review | One fresh reviewer per change, named on the page | 09 |
| Continuity | `make context`, decision files, plans and handoff notes | 08, 13 |
| Health | `/rekha:health` and `make health`: levels 1 to 3 with a fix for each finding; the night run; a read-only readiness score for a repo Rekha didn't set up | 10 |
| Rekha's tests | Layers 1 to 3 with the two v0 sample profiles; a first small set of plugin evals; trials with and without Rekha | 11 |

**Version 0 was built once with much more, then cut (R104, R106).** Trials on a large app showed that the model it now runs on kept the owner's rules without most of it, and that the rest cost more than it caught. Gone: the risk levels, the agent roles and their wrappers, typed approvals, the agents' own account, six reviewers and the QA agent, four process skills. What was measured is in [research](../research/large-app.md). Nothing of these comes back without a trial that shows it helps.

### How v0 is proven

1. **The owner onboards the first user's product** with `/rekha:init` on a new, empty repo, and looks at what it wrote.
2. **The owner records what Rekha got wrong,** in two kinds:
   - **missed:** Rekha should have done it. Rekha is fixed now, with a test, and the repo is re-rendered from its saved profile;
   - **not reached yet:** it only matters once the product grows. It goes into this roadmap.
3. **The first flow is built** in the new repo. The owner tries it.
4. **Lessons from that flow** go back into Rekha the same way. This loop repeats for each flow.

## v0.1: what the trials and the first real use show

**The order, and each step in detail, is in [the next steps](../plans/v0.1/next-steps.md) (R109).** The first user's own setup can start at any time and holds nothing up; what it shows goes to the front.

- Building in the cloud (R108): a repo Rekha wrote sets itself up, checks itself and keeps `main` safe in a cloud session, and `/rekha:init` starts one there.
- The back end, then the front end: trials on jobs that go wrong in real use, and the worst fixed first.
- Fixes from the first user's first week, each with a test.
- `rekha change`: an answer changed after `init` (R033, built in R120).
- The other two sample profiles and the toy second pack (section 11).
- Cleanup: dead code, unused packages, old TODOs, a weekly cleanup agent (section 10, built in R123).
- Checks on flows across modules, beyond the scaffold's refusals and the generated tests; a look-up at the provider after an unknown outcome, instead of a person.
- The production reader (R064): production reads are off in v0 (R057).
- An app that grows: the same trial after 10, 50 and 100 features.

## v1: open to everyone

**Public release** happens only after the trials, so the launch states what they showed, including where Rekha didn't win.

| Item | Why |
|---|---|
| **Measuring agents (R013):** merge rate, reverts, fix rounds, time to merge, tokens per task | So a team can see whether its setup is helping |
| `/rekha:rule` | Add a "never" later through the interview, not by editing the profile |
| `/rekha:upgrade` | A repo an older Rekha set up gets the newer one, with the team's changes kept (section 02, built in R124) |
| `/rekha:adopt` | Existing repos: score, then write the setup and pin today's violations in the ratchet (counts that can only go down). The second user is an existing JavaScript repo (React + Node), so adopt needs a Node backend pack too |
| Adapters for Codex, Cursor and Gemini CLI | `AGENTS.md` already works for them. Add their hook and settings files, calling the same guard |
| Detailed interview questions | The full set from section 03, for teams that want them |

## After v0, as an add-on: a break-in test (R083)

`/rekha:pentest`, offered and never forced: agents try to break into the app on the owner's own computer, set up there with made-up data, and never into a live site. A local page shows the attempts as they happen, with the feel of a game: what was tried, what held and what was found, with the tokens used beside it. Results are kept, so runs can be compared. The owner picks how far it goes and sees first that going deeper costs more. Two notes of ours: a finding stays out of a public repo until it is fixed, and each hole becomes a failing test. Open for the owner when it is planned: the levels (Quick or Deep), and where results are stored.

## Later

- **More stack packs.** Candidates: FastAPI + React, Node/TypeScript full stack, Rails. Each follows the pack contract (section 06).
- **Monorepos** with several apps (`apps[]` in the profile).
- **Teams:** several owners, decisions by area, code owners per module.
- **Agents that run unattended** in a box, with budgets and a watchdog.
- **A marketplace listing,** once the trials and the first users' results support it.

## Not planned

- Writing the product's features.
- Running CI or hosting for the user.
- A hosted dashboard or account: Rekha stays a plugin and files in the user's repo.
- Weakening a check to make adoption easier. `adopt` uses the ratchet instead.
