# The next steps, in order

Section 12 (the roadmap) says what comes and why. This page says, for each step, what a person sees, how it is built and when it is done, so that an agent can build it without asking. The order is R109. Picks here that the spec doesn't settle are the agents' **proposals**: the step that builds one records it in `docs/decisions.md`, and what would change what Rekha is goes to the owner first (listed under "The owner's").

## How the loop runs

1. Take the first step that isn't done. Read its part of the spec.
2. **Measure before changing.** Reproduce the problem, or run the trial that shows it, and write down the number to beat.
3. Make one change, on a branch, with its tests.
4. Measure again, on a fresh repo that `rekha render` wrote, in a cloud session.
5. Keep it only if it is better by that number and nothing else got worse: Rekha's own tests, `make verify` and `make e2e` in the fresh repo, no new refusal of harmless work. Otherwise drop it and write down why.
6. One fresh reviewer, one pull request, merge, next.

**Rules for every step**

- Tested for Opus 5.6. No work on guesses about later models.
- Everything runs in the cloud, Rekha's own work and what people build with it (R108).
- A switch is made whole or not at all: nothing old stays in use beside the new.
- Rekha gets no new rule, page or question unless a trial shows an agent goes wrong without it (R106).
- Putting Rekha into the first user's product is the owner's to start, at any time. No step waits for it; what it shows goes to the front of the list.

| Step | What | State |
|---|---|---|
| 1 | Cloud support | Done (R108) |
| 2 | `/rekha:init` from the cloud | Built; three things to try on a real repo (below) |
| 3 | Back end | Done (R112), then on a large app (R121, R122, `docs/research/large-app-sequences.md`) |
| 4 | Front end | Done: the small shop (R110, R111, R113), then two large apps (R118, R119, `docs/research/large-app-screens.md`) |
| 5 | `rekha change` | Done (R120) |
| 6 | Weekly cleanup | Done (R123) |
| 7 | Growth trials: 10, 50, 100 features | Done at 22 and 100 (R130, `docs/research/growth.md`); a push takes 92 s at 331 screens, over its aim of a minute |
| 8 | The Node pack | Done (R129, R133, R134, section 04). Left: whether the picks fit the second user's app |
| 9 | `/rekha:adopt` | Built (R128; on a large live app R139, `docs/research/existing-apps.md`). Left: the second user's repo, with their yes |
| 10 | `/rekha:upgrade` | Done (R127) |
| 11 | Codex, Cursor and Gemini | Done (R126, `docs/research/other-agents.md`) |
| 12 | Public release | Needs the owner |

## 2. `/rekha:init` from the cloud

**The person sees:** they open a cloud session on a new, empty GitHub repo, run `/rekha:init`, answer the same questions, and get a pull request, or a first commit, with the finished setup.

**What stood in the way** (tried 31 Dec 2026): preflight turned every cloud session away, over Node 22 as the default, Docker stopped, and `gh auth status`, which calls a working login invalid there. The skill sent the owner to a terminal in five places, and told them to trust a folder.

**Built**

- `core/rekha/preflight.py` knows a cloud session. It accepts the Node beside the default one, leaves Docker to `make setup`, asks GitHub with one plain call, and stops before the first question where there is no GitHub repo to push to.
- `skills/init/SKILL.md`: one part on what differs in the cloud.
- README: how to start from the cloud.

**Tried** in an untouched cloud container: preflight, the answers of a sample profile, the render, `make setup` (14 s), `make verify` (62 s), the first commit, and its push to a remote on the same machine.

**Left:** a push to a real, empty GitHub repo (may a session push the first `main` itself?), the plugin turned on for a Claude account, and the interview as a conversation there.

**Done when** a scripted interview (`rekha interview --answers`) in an untouched cloud container goes from preflight to a pushed setup with no step by hand, `make verify` passes there, and the same skill still passes its tests on a computer.

**The owner's:** one real run of the interview from a cloud session, whenever they like. On 2 Jan 2027 they added the plugin and started the command in an ordinary chat, where it stopped for want of a repo (R138).

## 3. Back end

**Done** ([its outcome](../../../evals/probes/backend/README.md), R112). Five jobs chosen because they fail in real use and pass a quick look: two people taking the last place, an outside service that calls twice and out of order, a list over 50,000 rows, a nightly job for every organisation, a required column on a filled table. Opus 5.6 got all five right, twice. So the work went into what stood in its way, which each agent was asked to name.

The plan had the jobs run without Rekha as well. That was left out: earlier trials found no difference in what comes out right, and the friction can only be seen with Rekha. So "at no more cost than without Rekha plus 25%" was not measured here.

**Still waiting here,** taken up only when a job shows the need: checks on flows across modules, beyond the scaffold's refusals and the generated tests, and a look-up at the provider after an unknown outcome, instead of a person.

**Done on a large app** ([the outcome](../../research/large-app-sequences.md), R122). Five connected changes in a row, without Rekha: Opus 5.6 reached all 184 places. So no removed part comes back. Small things that agents named are fixed (R121), `make verify` stopping at the first failure among them.

## 4. Front end

**Done on the small shop.** The first trial ([its outcome](../../../evals/probes/screens/README.md), R110) found three faults, now fixed, and an open screen keeps itself up to date (R111). The second ([its outcome](../../../evals/probes/frontend/README.md), R113) took three jobs that fail in real use: an order found among 50,000, an order taken while the wifi drops, money given back by two owners at once. Opus 5.6 got all three right, so the work went into what stood in its way: the screen map had no place for the page of one thing. It has one now, and the checks name what a change leaves behind: a page nobody can get to, a file no page uses, a link that goes nowhere, a list that hides the page under it.

**Done on two large apps** ([the outcome](../../research/large-app-screens.md), R118, R119). Pages merged, renamed and removed, a change shown everywhere, and three such changes joined: Opus 5.6 left no dead link, no leftover page and no place out, with Rekha or without. The owner's own trouble was another one: links and Back that were alive and led to the wrong place. A browser test holds that now. R-LINKS, R-TOKENS and R-STATES keep warning only.

**For a later trial, when something points to it:** a form that keeps what was typed after an error; a list that is empty, loading, failed and very long; the same screen on a phone; a role that may see the page and not its button.

## 5. `rekha change`: an answer changed after setup

**Done (R120).** How it works is section 02. The measuring: every answer of the two sample repos was changed in a real copy, with the database and the full checks. 33 changes; 30 pass `make verify` at once. The other three list what is left: organisations coming (one migration), organisations going, and scheduled work going.

Then three agents made a real change in an app that was already built: the staff role split into two on 45 screens; organisations taken out of a shop that held orders; and a second company let in, with the orders that were there given to the first.

**What came out differently from the plan**

- **Seeded files do change,** in the lines Rekha wrote and nobody touched. Without that, 24 files of the small shop still told the old answer. Anything else is listed with its line.
- **The skill belongs to the plugin,** not to the repo, since the command does.
- **Organisations coming** are applied on the branch like the rest: the plan file holds the three migrations, and the agent writes them.

## 6. Weekly cleanup

**The person sees** at most one small pull request a week, "Cleanup", with what was removed and why it was safe, and a short list of what only they can decide.

**Build, in two parts**

1. **`make cleanup`, no AI:** one list, each item with where and what to do.
   - rows in `docs/cleanup.md` past their date and helpers written twice (`make health` lists both since R117);
   - code nothing uses, and packages nothing imports, back end and front end. Candidates: vulture and deptry for Python, knip for TypeScript. Tried first on the two sample repos: a tool that reports the scaffolds, migrations, settings or test fixtures as dead gets a list of what to leave out, or isn't taken;
   - TODOs whose date has passed or whose task is closed (R-TODO already asks each to have one);
   - branches and preview databases left behind on this computer: listed, never removed.
2. **The weekly agent:** a prompt in the repo (`docs/cleanup.md` names it) that the owner puts on a schedule in Claude's cloud, or runs by hand. It takes at most five items, removes them, runs `make verify` and `make e2e`, and opens one pull request. It never touches a migration, a decision, data, or anything outside the repo.

Also here: a watchdog that says when the night run stopped, on GitHub too.

**Done (1 Jan 2027, R123).** vulture, deptry and knip were tried and not taken: nearly all they named was in use. Rekha has a finder of its own. In a shop of 45 screens with leftovers planted in it, an agent took out five of them and kept the three things that a page or a parked question still needs, and the package it had doubts about; all 838 back end, 675 front end and 356 browser tests passed. A fresh reviewer then found much code in use that the first finder offered for removal: section 10 says what changed.

**Done when,** in a repo with ten planted leftovers and ten things that only look like one (a view reached by its name in text, a command run by a scheduler), `make cleanup` lists at least nine of the first and none of the second, and the agent's pull request keeps every test green.

**The owner's:** switching the schedule on.

## 7. Growth trials

**The question:** does what Rekha writes still help, and still answer fast, at 10, 50 and 100 features?

1. **Without AI first.** A script grows a rendered repo with the repo's own scaffolds to each size, with rows in the tables. Measured at each: `make verify`, `make verify-fast` before a push, one commit's checks, `make context`, the lines an agent reads before it starts, `make setup`. Limits: `verify` under 10 minutes (level 2 of `make health`), a push under a minute.
2. **Fix what grows faster than the app.** Likely ones: checks that read every file, tests that can't run side by side, a context listing that prints everything.
3. **Then with agents,** at 10 and at 100: the three hardest jobs of steps 3 and 4, plus three branches at once that touch the same module, then merged.

**Done when** the limits hold at 100 features and the jobs pass at 100 as they do at 10.

## 8. The Node pack

A back end in Node and TypeScript with React, for the second user, and the proof that a pack is only a folder (section 06).

1. **The toy pack** (section 11) first: a tiny stack with no screens and no database. It shows what in `core/` still knows Django. Every such place is fixed there, before the real pack.
2. **The real pack.** Proposals: Fastify, Postgres, Drizzle with SQL migrations, Zod for input with the API contract made from it, Vitest, and the same React front end as today, shared between the packs and not copied. Module borders by the ESLint plugin that the front end already uses. Each pick is checked against its state on the day it is built, and against what the second user's app has: where they differ for no good reason, the app wins.
3. **The same capabilities,** each with its planted violation. One that Node can't have is dropped with its rule and said in the playback.

**Done when** a rendered Node repo passes the sample test order of section 11 and the back end jobs of step 3, with no change to `core/` in the last pull request.

**The owner's:** nothing, unless the picks above don't fit the second user's app.

## 9. `/rekha:adopt`: a repo that already exists

**The person sees** the score first (`rekha health --repo`, built), then the interview with the facts already filled in from the code, then a page of what will be added and what stays as it is, and one pull request that changes no product code.

**Build**

1. **Read:** the stack, the test and lint commands, modules and their imports, the tables, the roles, existing agent pages and decisions. Facts are found; only decisions are asked. Found facts show in the playback as "read from the code".
2. **Three kinds of file.** Rekha's own (guard, facts, tools) are added. Theirs (`AGENTS.md`, CI, lint settings) are kept, and Rekha's lines are proposed as a diff in the pull request. A file at a path Rekha needs stops the render with a Fix line.
3. **The ratchet** (built another way, R128: every check compares with the main branch, so no count is kept): `.rekha/ratchet.json` holds, for each rule and file, today's number of violations. A check fails when a number goes up, and writes the lower number when it goes down. New files start at zero. A secret in the code and a hole in tenant scoping are never pinned: they are the first things to fix.
4. **Commands:** `make` targets wrap the repo's own (`npm test` stays `npm test`). *(Built without the targets: the page names the app's own commands.)*

**Order inside the step:** a Django and React repo from the open source world first, then a Node one, then the second user's with them watching. Never on a repo without its owner's yes.

**Done when** on two open source apps the pull request leaves every existing test as it was, a new violation of each rule is caught, an old one isn't reported, and a task done after it passes its hidden test at no more than 25% over the cost without.

**The owner's:** the yes to run it on the second user's repo.

## 10. `/rekha:upgrade`

**The person sees** "Rekha 0.3 changes these four things in your repo", then one pull request.

**Built** (section 02, `core/rekha/upgrade.py`) on the merge of step 5, without the old Rekha: a cloud session often can't fetch it, so a repo now keeps what Rekha wrote in its team's files (`.rekha/as-written.zip`), and an older repo finds that in its own git history. The manifest didn't hold Rekha's version, as this plan had said; it does now. Rekha's version goes up with every change from here on, and each has its `core/upgrades/<version>.toml`.

**Measured.** An app made a week earlier, rendered again by today's Rekha without an upgrade: `make setup` fails, and 7 of 16 quick checks. With it: the apps of eight earlier Rekhas, two sizes each, with three edits of the team's own, come out as today's Rekha writes them plus those edits, and `make verify` and `make e2e` pass on both made by the oldest. The shop of 45 screens: 5 places in 3 files are left by hand (13 before new imports and names found their own place; 10 in the try by hand, with fewer files brought up to date). An agent finished those 13, and the shop's 687 and 307 tests and 143 browser tests passed.

**Done when** a repo rendered by each earlier 0.x version, with three edits of the team's own, comes up to date with those edits kept and `make verify` green. Repos from before the lighter Rekha (R107) are said to be too old.

## 11. Codex, Cursor and Gemini

`AGENTS.md` and git's hooks already work for them. For each tool: how it loads the page, whether a hook can stop a call and what it receives, where permissions live, how skills load. **Looked up in its own docs and tried, at the time:** these change every few months. Then one folder in `adapters/` with its settings, calling the same `guard.py` through a small translation of the call.

**Done when,** for each tool, the guard's test table passes through its translation, one real session refuses a push to `main`, and what the tool can't do is written in the adapter's page and said by `make health`.

**Done (1 Jan 2027, R126)** ([the outcome](../../research/other-agents.md)). Before it, each program could push to `main`, and Gemini CLI read no page of ours. Now the guard's table gives the same answers in the words of each program's usual tools. Codex, Gemini CLI and Cursor's terminal program, which ran for real, each refused the push.

**What came out differently from the plan**

- **No real model answered.** The cloud has no sign-in to any of them, so scripted answers stood in for the model. Cursor's app was tried only through its own hook code.
- **Cursor is now Grok Build, and Google has a second program,** Antigravity, for personal accounts. It is built from its documentation and was never run.
- **Each needs a person to trust the folder first.** Until then the guard is silent there. `make setup` and `make health` say so.

A fresh reviewer then got past the guard in five ways, in the real programs: Cursor's other sets of tools, the link to the skills, a patch of 400 files that outlasted the 10 seconds, a switch in `~/.grok/config.toml`, and a folder given in another field. All five are closed and were tried again.

**The owner's:** one try of each program they use, signed in: trust the folder, then ask it to run `python3 .claude/guard/guard.py --here`. It must be refused.

## 12. Public release

Only after steps 2 to 7, so the launch can say what the trials showed, where Rekha didn't win included. A clean install by someone who has never seen it, from the README alone; the licences of everything vendored; no trace of the first users; `SECURITY.md`; a changelog.

**Ready (2 Jan 2027, R135):** the install from the README alone, by a fresh agent, from the clone to a first feature; the licences; no trace of the first users in the files or the history. What each version changes for a person is already written down, one file per version in `core/upgrades/`: recommended as the changelog, so that no second list has to be kept in step.

**Waits for the owner:**

- The date, the name on it, and the marketplace listing.
- `SECURITY.md` and where a fault is reported. Recommended: GitHub's private reporting, which is off in this repo and is switched on under Settings. The file is written once it is on, so that it never names a door that is shut.
- One real try on claude.ai: adding Rekha there and answering `/rekha:init`. It needs an owner's account; here only the limits claude.ai puts on a plugin could be checked.

## Beside the order

Small, or waiting for a need. Each can go in front when something shows it matters.

| What | When |
|---|---|
| `/rekha:rule`: a "never" added later from the plugin | When an owner misses it: the repo's own `add-check` skill does it today |
| The other two sample profiles (section 11) | With step 10. Step 5 reached every answer from the two there are |
| Measuring agents (R013): merge rate, reverts, fix rounds, time to merge, tokens per task | After step 7, which builds most of the counting |
| Detailed interview questions (section 03) | When a team asks |
| The production reader (R064) | When a product built with Rekha is live |
| The break-in test (R083) | When the owner asks. Section 12 has its outline |
