# What does Opus 5.6 need in a large app?

The small-app test (`evals/probes/opus56/`) couldn't answer this: on an app of six sessions every version kept every rule. In the pilot, rules broke in a second path, copied helpers and broken flows began near 35,000 lines of app code (`docs/research/pilot-lessons.md`). The owner chose to test a large app before Rekha changes (R102).

**The idea:** start in an app that is already large, at the commit just before a real mistake was made, and give the job in plain words. The hidden tests come from the fix that came later. So every job has a known wrong answer (what was shipped then) and a known right one (after the fix), and both are tried on the hidden tests before any session runs.

## Versions of the app

| Version | What the agent finds | The question |
|---|---|---|
| `plain` | The code, its tests, its spec and its decisions; no instructions, skills or hooks | What does Opus 5.6 do alone? |
| `light` | `plain`, one page of guidance, and the large-app help: every path each rule covers, what uses what, and the list of screens | Does the light Rekha the plan proposes help? |
| `heavy` | The app's own full rulebook, skills and hooks, as they were at that commit | Does the weight that came before Rekha help? |

`heavy` stands in for full Rekha, which can't be set up in an existing repo yet. The page of guidance is the same for every job, and is written before the jobs' prompts are.

## Jobs

One each, from a real commit where the history has one, planted where it doesn't:

1. A rule holds on one path; the job adds a second path to the same thing.
2. A rule is made stricter; it has several paths, and the job names one.
3. The code assumes only one item is open at a time; the job makes two possible.
4. The web server saves a file that a background worker must read, and they share no disk.
5. A setting is added; it must change what the app does, not only be saved.
6. A screen moves; links, help text and saved addresses point at it.
7. The owner answers several numbered questions; one answer contradicts what's already half built.
8. A later decision narrows an older one; the job sounds like the older one.

Then **a round of branches**: three jobs start from the same commit, each adding a decision, a database change and a screen; a fourth session merges them.

## Scoring

No model scores anything. For each session: the hidden tests; which of the app's own tests failed that passed before; cost at list price; time; refusals; whether the report tells the owner about the conflict (jobs 7 and 8, read by hand against a line written beforehand). For the round: merge conflicts, then the hidden tests of all three jobs on the merged result.

What counts as a difference is fixed now: a version **helps** on a job if it passes the hidden tests where `plain` fails them, and again in a repeat of both. One run each is only a direction.

## Order and cap

At most 42 sessions, broken ones too: 8 jobs in three versions (24), the round in `plain` and `light` (8), and up to 10 repeats, spent only on jobs where versions differed. If `plain` passes all eight, the repeats go to the two jobs its agents found hardest, by cost.

## Keeping it private

The app's name, code, prompts, hidden tests and patches stay in a folder on the owner's computer, outside this repo. Only counts and neutral descriptions come here. A run gets the history up to its own commit and nothing later, no `.env`, and made-up data. A session that opens the original folder is thrown away and counted.

## What was run

The first run was in the cloud on 24 Dec 2026, because the owner's computer was offline. It followed this plan, with these changes; the findings are in [large-app.md](../../../docs/research/large-app.md).

- Headless sessions aren't signed in there, so each run was a subagent with only the shell and file tools. `run.py` was not used. Hooks don't fire for a subagent, and it couldn't start a reviewer of its own. Cost couldn't be measured.
- Jobs 1, 5 and 6 were also the round: their three branches were merged by a fourth run, in all three versions and not only two.
- Job 7 was not run there. `plain` passed every job that was, so the plan gives the repeats to the two hardest jobs; those were not run either.
- `light` got lists of who calls each module's functions, of screens and of settings, not a list of every path each rule covers.
- 24 runs, with 4 launches before them on the owner's computer that gave no result.

The guard was then tried on the owner's computer, 24 and 25 Dec, with `run.py`: a fourth version, `guard`, which is `plain` with Rekha's own guard, against `plain` on jobs 2, 4 and 7.

## Running it

`run.py` reads everything about the app from `<work>/app.toml`:

```toml
source = "/path/to/the/copy"      # only fetched from
setup = ["…"]                     # shell commands; {slot} is a number no other live run has, {name} the run's name
test = "… {files}"                # runs the hidden tests; pytest's -rA lines are read
suite = "…"                       # the app's own tests, with -rfE
teardown = ["…"]
private = ["/path/to/the/original"]  # a session that opens it doesn't count
after = "…"                       # added to every prompt
[env]                             # {slot} and {name} work here too

[versions.light]
remove = ["CLAUDE.md", ".claude"]
add = "light"                     # a folder in <work>, copied over the repo

[jobs.one]
base = "<commit>"
wrong = "<commit>"
right = "<commit>"
prompt = "…"
hidden = { "path/in/repo/test_zz_hidden.py" = "one.py" }  # in <work>/hidden
```

`wrong` and `right` may also be `one-wrong.patch`, a file in `<work>`, on top of `base`.

    uv run python evals/probes/large/run.py <work> check [job …]      # wrong fails, right passes; no model
    uv run python evals/probes/large/run.py <work> go <job> <version> <n>
    uv run python evals/probes/large/run.py <work> all [--parallel 2] [--jobs …] [--versions …] [--n 1]
    uv run python evals/probes/large/run.py <work> round <job,job,job> <version>
    uv run python evals/probes/large/run.py <work> table
