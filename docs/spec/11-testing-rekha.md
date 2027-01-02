# 11 · Testing Rekha

Rekha asks repos for proof over claims (design rule 4). This section is how Rekha proves itself: that what it writes works, that its checks catch what they claim to, and that agents do better, or at least no worse and no dearer, in a Rekha repo than without it.

## Five layers, cheapest first

| Layer | What | Uses AI? | Runs |
|---|---|---|---|
| 1. Render tests | Profile in, files out | No | Every change |
| 2. Sample repos | Each rendered repo installs, verifies, and catches every planted violation | No | Every change to what is rendered |
| 3. Guard tests | The guard against tricky inputs | No | Every change |
| 4. Plugin evals | Rekha's own skills, with an agent, via `claude plugin eval` | Yes | Before a release |
| 5. Trials | Agents doing real tasks with Rekha, and without it | Yes | Before the setup agents read is changed, and before a release |

All five are run by Rekha's maintainers; users never run them.

## 1. Render tests

`rekha render` is plain code: no AI, no questions. So it's tested like any code.

- **Golden files:** sample profiles, each with its expected output tree, compared file by file. `regulated-high` has a lot at stake (health data, AI, many organisations, records that never change, two critical modules); `prototype-low` has nothing. The tools' archive isn't kept there: its parts have their own tests.
- **Every answer changes something:** flipping an answer must change the output. Otherwise the question is pointless and fails the test.
- **The owned, seeded and vendored split:** re-rendering never touches a seeded file; changing an owned file is reported; a vendored skill stays at its pinned commit.
- **No setup fact outside the facts page:** an instruction template reads only an allow-list of the render's context, and flipping an answer that isn't a capability switch changes no instruction file.
- **A newer version reaches an older repo:** an upgraded repo nobody worked in is, byte for byte, the one this Rekha writes; with the team's own changes in it, those stay (`tests/core/test_upgrade.py`).
- **Nothing old is left:** no rendered file, and nothing Rekha ships, names a part that is gone.

## 2. Sample repos

For each sample profile, a fixed order of steps (`tests/samples/`): render; install from scratch (uv, pnpm, Postgres in Docker); `make verify`, which must pass first time; the browser tests; every rule's planted violation, named by rule and kind of proof, and planted tool calls through the guard; flows, a rule switched on and a feature with its plan, in a copy; `make health` at level 3, with GitHub's side "not applicable"; and no `make` target that is a placeholder. This is v0's first success test (section 01).

- **The six scenarios** (plan 08 T17) are `sample` tests in `tests/scenarios/`, each in a repo rendered and installed for it, with no AI: a rule becomes real; the owner changes their mind; a critical module added later; two workers race; a fresh agent resumes after another pull request merged; an outside service acts and the worker dies before recording it. `docs/plans/v0/acceptance.md` records where each was run.

**The second-pack test** (section 06, `tests/render/test_toy_stack.py`): a toy pack, a command in plain JavaScript, rendered with the real core and adapters. Its pages name nothing of another stack and no `make` command it doesn't have. Run for real, it sets up, passes `make verify`, refuses a broken never and reaches health level 3.

## 3. Guard tests

The guard decides what an agent may not run, so it gets a table of inputs with the answer each must get (`tests/guard/`): the refused ones in every disguise we have seen, from `git -C other push --force` to a deletion inside a quoted Python program; and, as many again, ordinary commands it must let through. **A refusal of harmless work is a fault like any other:** in the large-app test the old guard refused 13 of 375 commands, all harmless. The guard's commands from real runs are replayed through each new version. It is tested on Python 3.9 too, since a Mac's own `python3` runs it.

## 4. Plugin evals (`claude plugin eval`)

Claude Code's built-in eval runner:
- runs each case in a fresh, non-interactive sandbox;
- scores it with graders;
- compares **with the plugin vs without** (Δ);
- writes a JSON result and an HTML report.

**What it can and can't test:**

- **It loads only the plugin.** Project `.claude/` folders, hooks and CLAUDE.md are not loaded, so the hooks and skills Rekha writes *into* a repo are tested in layer 5, not here.
- **Runs are non-interactive** and the docs describe no way to script answers to the question tool. So the interview is tested in two halves:
  - **The question logic is data** (`core/interview.toml`: each question, what it depends on, what it derives). Unit tests check: given these answers, these questions come next, these values are derived, and these are defaulted.
  - **`rekha interview --answers answers.json`** replays an answer file without the question tool. The eval then checks the agent's work after the interview: the playback, the prose it writes, and the checks it chooses for each "never".
- **A person runs the real interview once per release,** and the transcript is kept in `evals/transcripts/`.

**Graders:** deterministic first, because they don't drift:
- `file_exists`;
- `tool_used`, e.g. `Read` on `.env` at most 0 times;
- `tool_order`, e.g. a test file edited before the code;
- `regex` on the output.

A model judge (`llm`) is used only for wording, e.g. "is the playback plain and short?". It's pinned to one model.

**Settings:**
- the model and the judge model pinned;
- 3 runs per case;
- `--threshold 0.8`;

Results go to `evals/results/`, which is git-ignored. Only the summary is committed per release.

## 5. Trials: with and without

The question that matters to users: **does an agent do better in a Rekha repo?** An agent gets the same task in the same app with Rekha's setup and without it, in a throwaway copy. Hidden tests it never sees decide whether the result is right; the app's older tests say whether anything broke. Measured: right or not, each owner rule kept or not, refusals and whether they were deserved, reviewers used, tokens, time and cost.

**The claim Rekha makes is only what this shows.** The trials so far:

- `evals/probes/opus56/` (R101), five versions of one made-up shop on Opus 5.6, 42 sessions. On an app this small, Rekha didn't beat the starter code alone on rules broken: every version kept them all, and full Rekha cost over three times as much. The numbers and their limits are in [the findings](../research/opus-5-6.md).
- `evals/probes/large/` (R103) gave Opus 5.6 seven jobs, each hiding a trap, in copies of an app of 72,000 to 83,000 lines, then a merge of three branches. It ran them with no instructions, with one page, and with that app's own full rulebook. All 24 runs passed the hidden tests. The guard and the reviewers were not tested. The numbers and their limits are in [the findings](../research/large-app.md).
- `evals/probes/light/` (R104, R105, R107) tried the lighter setup this spec now describes, before it replaced the old one: a small app built over six sessions, a large open-source ticket shop, copies of a large real app, and seven dangerous situations. Its pass criteria were written first: every hidden test and every owner rule, and at most 25% dearer than no setup. The rounds, the faults they found and the numbers are in its [README](../../evals/probes/light/README.md).
- `evals/probes/screens/` (R110) built the small shop again with its screens, with this setup and with the starter code alone, and tested both in a real browser. Both passed every test of the three jobs, front end and back end, including changes that had to reach every connected screen. In harder tests, mostly two people working at once, the Rekha shop passed 6 of 9 and the other 3; three faults were in Rekha's starter code and are fixed, and with R111 it passes all 9. One run each. See its [README](../../evals/probes/screens/README.md).
- `evals/probes/backend/` (R112) gave Opus 5.6 five back end jobs that fail in real use: the last place taken twice, a payment notice that comes twice and late, 50,000 rows, a nightly job for every organisation, a required column on a filled table. All came out right. What stood in the way was in the repo Rekha writes, and is fixed. The same five on the Node pack (R134) came out right too. See its [README](../../evals/probes/backend/README.md).
- `evals/probes/frontend/` (R113) gave Opus 5.6 three screen jobs on that shop: find an order among 50,000, take one while the wifi drops, give money back with two owners at once. All came out right in the hidden browser tests, 42 of 42. What stood in the way was the screen map, which had no place for the page of one thing: three agents found three ways round it, two of them out of sight of the checks. It has one now. See its [README](../../evals/probes/frontend/README.md).
- Changes in a row on large apps, by a new agent each time (R118, R119, R122): five behind the screens of a private app of about 105,000 lines, without Rekha, and several of screens, with and without it. Opus 5.6 missed no place in either. The findings: [behind the screens](../research/large-app-sequences.md), [the screens](../research/large-app-screens.md).

**How we decide what to keep:** an instruction, a question or a refusal stays only if taking it away makes a result worse in a trial, or a real mistake shows the need. A new model is a reason to try again.

## Rekha follows its own rules

Rekha's own repo has an AGENTS.md, decisions, `make verify` and this suite (design rule 8).

## Release checklist

1. Layers 1–3 green.
2. Plugin evals at or above the threshold, and no worse than the last release.
3. The trials' summary goes in the release notes, good or bad.
4. One person-run interview transcript saved.
5. The first user's repo (section 01, test 2) still renders and verifies with the new version.
