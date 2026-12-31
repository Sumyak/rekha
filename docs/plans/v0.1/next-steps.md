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
| 2 | `/rekha:init` from the cloud | Built; a real owner's run is left |
| 3 | Back end | Next |
| 4 | Front end | Starts from the running front end trial |
| 5 | `rekha change` | |
| 6 | Weekly cleanup | |
| 7 | Growth trials: 10, 50, 100 features | |
| 8 | The Node pack | |
| 9 | `/rekha:adopt` | Needs 8 for the second user |
| 10 | `/rekha:upgrade` | |
| 11 | Codex, Cursor and Gemini | |
| 12 | Public release | Needs the owner |

## 2. `/rekha:init` from the cloud

**The person sees:** they open a cloud session on a new, empty GitHub repo, run `/rekha:init`, answer the same questions, and get a pull request, or a first commit, with the finished setup.

**What stands in the way today** (read in the code, not yet tried):

- Preflight fails on three things a cloud session has: Node 22 as the default, Docker stopped, and `gh auth status`, which can call a working login invalid there.
- Its fixes are for a person at a computer ("Open Docker Desktop", "open a new terminal window").
- The skill ends by committing to `main` and pushing. A cloud session may be allowed to push only its own branch.
- The last step tells the owner to open `claude` in the folder and trust it. There is no such step in the cloud.
- The plugin itself: a cloud thread has the plugins enabled on the person's account, not those of a computer.

**Build**

- `core/rekha/preflight.py`: in a cloud session (`CLAUDE_CODE_REMOTE`), use the Node beside the default one, start Docker, and ask GitHub with one REST call (`gh api user`) instead of `gh auth status`. The rules are the ones `tools/worktree_env.py` and `tools/setup.py` have since R108; both places get one test that they agree.
- `skills/init/SKILL.md`: one short cloud part. The first commit goes to `main` if the push is let through (nothing is there yet). If it is refused, the setup goes on the session's branch and the owner merges the pull request.
- `rekha identities` and `tools/merge.py --protect` use `gh api` only.
- README: how to turn the plugin on for cloud sessions, once tried.

**Done when** a scripted interview (`rekha interview --answers`) in an untouched cloud container goes from preflight to a pushed setup with no step by hand, `make verify` passes there, and the same skill still passes its tests on a computer.

**The owner's:** one real run of the interview from a cloud session, whenever they like.

## 3. Back end

**What we know:** on Opus 5.6 every version, with or without Rekha, kept the rules in a small app and a large one (`docs/research/opus-5-6.md`, `large-app.md`). So the easy traps show nothing, and more instructions are not the answer.

**First, find what does go wrong.** Five jobs on a freshly rendered app, chosen because they fail in real use and pass a quick look. Hidden tests, no model as judge. Each once in the rendered repo and once in the same app without Rekha's page, checks and scaffolds; the two that differ most run again.

| Job | The trap |
|---|---|
| Two people take the last place | A check, then a write, with nothing between them that locks |
| An outside service calls us twice, late and out of order | Money counted twice; an old state written over a new one |
| A list page over 50,000 rows | One query per row; no index; everything loaded to count it |
| A background job for one organisation | The job has no request, so the scoping by organisation is lost |
| A required column on a filled table | A migration that locks the table, or fails on the rows that are there |

Also measured, with no agent: how long `make verify` takes, which step costs most, and how often a check stops right work.

**Then fix the worst first.** Where the starter code can make the right way the short way (a helper, a base class, a scaffold that already locks), prefer that to a check, and a check to a sentence on the page.

**Waiting here from the roadmap,** taken up only when a job shows the need: checks on flows across modules, beyond the scaffold's refusals and the generated tests; a look-up at the provider after an unknown outcome, instead of a person.

**Done when** all five jobs pass their hidden tests in the rendered repo, twice, at no more cost than without Rekha plus 25% (the limit of R104's trial).

## 4. Front end

The running trial of the front end reports first: what it finds is this step's list, worst first. The same loop as step 3. Known before it reports:

- **Pages that belong together.** The first user's worst experience: a change fixed one page and missed the ones linked to it. The screen map (`make screens`) and the `nav-map` check exist for this; the trial has a job for it.
- **The screen rules that only warn** since R106 (R-LINKS, R-TOKENS, R-STATES): each goes back to failing only if the trial shows an agent ignoring the warning.

**Jobs, if the trial leaves them open:** a page renamed that other pages and saved links point to; a form that keeps what was typed after an error; a list that is empty, loading, failed and very long; the same screen on a phone; a role that may see the page and not its button.

**Done when** those jobs pass their hidden browser tests in the rendered repo, twice.

## 5. `rekha change`: an answer changed after setup

**The person says** "we will take payments after all", and sees, before anything is written, what that changes: which rules get stricter or looser, which files Rekha rewrites, and what is left to build. After a yes it is one pull request.

**Today** the profile can't be changed after `confirm`; a change means starting again.

**Build**

1. **Measure.** For each question, flip its answer in a rendered, committed repo, render again, and run `make verify`. The result is a table: works as it is; leaves a seeded file behind the facts; needs building (new tables, a tenant column); makes no sense any more. This table decides the rest.
2. **`rekha change <question> <value> --profile …`** (`core/rekha/change.py`), with the interview's own validation, so an answer that the interview refuses is refused here. Without `--apply` it writes nothing and prints: the answer before and after, what is at stake before and after, rules added or dropped, owned files that change, seeded files that still say the old thing (each with the line), and the work left.
3. **With `--apply`:** the new profile, the render (`--keep-edits`), a decision file with the owner's words, and a plan file for the work left. On a branch, never on `main`.
4. **The repo's skill** `change-setup`: says which question the owner's sentence belongs to, shows the dry run in plain words, applies on a yes. Changing an answer joins the ask-first list: the owner's own words for the change are the yes.

**Proposals**

- Adding protection (data, payments, a never) applies in full. Taking one away also names what it leaves unguarded.
- Organisations (E3) from No to Yes, once tables hold rows, is never applied by the command: it writes the plan (column, fill, constraint, scoped queries, leak test) and the agent builds it.
- The name and the roles change everywhere the render put them; roles in use by accounts are listed as work, never deleted.
- The product's stage is an answer like any other. An answer the version can't build yet is refused with the same words as in the interview.

**Done when** every answer can be flipped both ways in the two sample repos, with either `make verify` green or a plan that names what is left, and no seeded file touched.

## 6. Weekly cleanup

**The person sees** at most one small pull request a week, "Cleanup", with what was removed and why it was safe, and a short list of what only they can decide.

**Build, in two parts**

1. **`make cleanup`, no AI:** one list, each item with where and what to do.
   - rows in `docs/cleanup.md` past their date (and a check of the page's shape, which nothing checks today);
   - code nothing uses, and packages nothing imports, back end and front end. Candidates: vulture and deptry for Python, knip for TypeScript. Tried first on the two sample repos: a tool that reports the scaffolds, migrations, settings or test fixtures as dead gets a list of what to leave out, or isn't taken;
   - TODOs whose date has passed or whose task is closed (R-TODO already asks each to have one);
   - branches and preview databases left behind on this computer: listed, never removed.
2. **The weekly agent:** a prompt in the repo (`docs/cleanup.md` names it) that the owner puts on a schedule in Claude's cloud, or runs by hand. It takes at most five items, removes them, runs `make verify` and `make e2e`, and opens one pull request. It never touches a migration, a decision, data, or anything outside the repo.

Also here: a watchdog that says when the night run stopped, on GitHub too.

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
3. **The ratchet:** `.rekha/ratchet.json` holds, for each rule and file, today's number of violations. A check fails when a number goes up, and writes the lower number when it goes down. New files start at zero. A secret in the code and a hole in tenant scoping are never pinned: they are the first things to fix.
4. **Commands:** `make` targets wrap the repo's own (`npm test` stays `npm test`).

**Order inside the step:** a Django and React repo from the open source world first, then a Node one, then the second user's with them watching. Never on a repo without its owner's yes.

**Done when** on two open source apps the pull request leaves every existing test as it was, a new violation of each rule is caught, an old one isn't reported, and a task done after it passes its hidden test at no more than 25% over the cost without.

**The owner's:** the yes to run it on the second user's repo.

## 10. `/rekha:upgrade`

**The person sees** "Rekha 0.3 changes these four things in your repo", then one pull request.

**Build:** the manifest already holds the version and each file's hash, so: render with the new version; owned files not edited are replaced; edited ones are shown as a three-way difference with a proposal; seeded files stay the team's, and what a new version would write there is listed as advice. Each version ships `core/upgrades/<version>.toml`: what changed for a person in one line each, files gone, questions that are new (asked), and settings that moved. Rekha's own version number goes up with every release from here on.

**Order:** the format of the upgrade file is fixed in step 5's pull request, since `rekha change` and upgrade share the dry run.

**Done when** a repo rendered by each earlier 0.x version, with three edits of the team's own, comes up to date with those edits kept and `make verify` green. Repos from before the lighter Rekha (R107) get one hand-written path, or are said to be too old.

## 11. Codex, Cursor and Gemini

`AGENTS.md` and git's hooks already work for them. For each tool: how it loads the page, whether a hook can stop a call and what it receives, where permissions live, how skills load. **Looked up in its own docs and tried, at the time:** these change every few months. Then one folder in `adapters/` with its settings, calling the same `guard.py` through a small translation of the call.

**Done when,** for each tool, the guard's test table passes through its translation, one real session refuses a push to `main`, and what the tool can't do is written in the adapter's page and said by `make health`.

## 12. Public release

Only after steps 2 to 7, so the launch can say what the trials showed, where Rekha didn't win included. A clean install by someone who has never seen it, from the README alone; the licences of everything vendored; no trace of the first users; `SECURITY.md`; a changelog.

**The owner's:** the date, the name on it, and the marketplace listing.

## Beside the order

Small, or waiting for a need. Each can go in front when something shows it matters.

| What | When |
|---|---|
| `/rekha:rule`: a "never" added later from the plugin | With step 5: the same dry run |
| The other two sample profiles (section 11) | With step 5, which flips every answer |
| Measuring agents (R013): merge rate, reverts, fix rounds, time to merge, tokens per task | After step 7, which builds most of the counting |
| Detailed interview questions (section 03) | When a team asks |
| The production reader (R064) | When a product built with Rekha is live |
| The break-in test (R083) | When the owner asks. Section 12 has its outline |
