# 02 · Commands

## The rule that shapes everything: guardrails live in the user's repo

Rekha is the tool that **writes and maintains** the setup. The setup itself (the page, the facts, the checks, the guard, the skills) is committed into the user's repo.

- **Why:** files in the repo reach every clone, every teammate and every agent, with or without Rekha installed. Uninstalling Rekha removes no guardrail.
- **Never plugin hooks:** each person must install a plugin, so guardrails can't depend on one.
- **A plugin's own CLAUDE.md is not loaded into projects,** so every instruction Rekha needs at run time is inside its skills.
- **The guard is fast feedback, not a security boundary** (section 05). What holds a repo on GitHub is server-side: branch protection and required checks.

## Interview and render are separate

`init` has two halves:

1. **The interview** (section 03) writes `.rekha/profile.json`.
2. **The render** turns a profile into a repo: `rekha render --profile .rekha/profile.json`. It's a plain script, the same every time, with no model involved.

So the render can be tested automatically (section 11), `upgrade` can later start from a saved profile, and a team can re-create the setup without the interview.

## What the plugin contains

```
rekha/
  .claude-plugin/          plugin.json, marketplace.json
  scripts/rekha            the CLI below. Not in `bin/`: claude.ai doesn't install a plugin with that folder
  hooks/                   at the start of a session, puts `rekha` last on the PATH of Claude's commands
  core/                    stack-neutral parts: the CLI, interview.toml, stakes.toml, rules.toml, capabilities.toml,
                           templates, the repo's health checks (section 06)
  parts/react/             the React front end, which packs share (section 06)
  packs/django-react/      the first stack pack (sections 04, 06)
  packs/node-react/        the same repo with a back end in Node and TypeScript (section 04)
  adapters/claude/         the Claude Code adapter: the guard, settings, the repo's skills (section 06)
  adapters/codex, cursor, gemini   the same guard and skills for those programs (section 06)
  skills/init, skills/health, skills/change, skills/upgrade
  evals/                   sample profiles, probes and trials (section 11)
  docs/                    this spec, decisions, research and sources
```

- **Language:** Python, run through uv; templates are Jinja2.
- **The commands are user-started only** (`disable-model-invocation: true`).

| Command | What it does |
|---|---|
| `rekha interview next`, `answer`, `playback`, `confirm`, `never` | The interview as data: what to ask next, saving each answer, the one page to confirm (section 03) |
| `rekha render` | A profile into a repo |
| `rekha change <id> <answer> [--apply --words "…"]` | One answer changed after the setup: what it changes, then the change itself (below) |
| `rekha upgrade [--apply] [--keep-edits] [--answer ID=…]` | A repo an older Rekha set up, brought up to this one: what changes, then the change itself (below) |
| `rekha check preflight` | What the folder holds and which tools are missing |
| `rekha identities (--repository <host>/<owner>/<name> \| --from-origin) [--no-github-checks]` | Records in the profile where the project lives and whether GitHub's automatic checks run there, and nothing else. No login is asked for |
| `rekha health --repo <path>` | The read-only score of a repo Rekha didn't set up (below) |

## What Rekha keeps in the user's repo

| File | What | Why there |
|---|---|---|
| `.rekha/profile.json` | Every answer, the pack, the Rekha version (section 13) | The render's input |
| `.rekha/manifest.json` | Every file Rekha wrote, **owned** or **seeded**, with a hash | **Owned** files (the guard, CI, lint and boundary configs, the facts page) are Rekha's: a team edit needs a decision. **Seeded** files (`AGENTS.md`, docs, skills) are written once and are then the team's |
| `.rekha/tools.pyz` | Rekha's own tools, in one file locked by its hash | Below |
| `.rekha/as-written.zip` | The team's files as Rekha last wrote them | So a later change can tell their lines from Rekha's (`/rekha:upgrade`, below) |
| `docs/facts.md` | The answers that change what an agent does, on one short page | Read in every session |
| `docs/decisions/` | One file per decision, its id from a script | Parallel agents never edit the same file |

**The tools are one locked file (R106).** The scripts behind `make` (the runner, the checks, `make context`, `make health`, the scaffolds) were about four fifths of the lines in a new repo, and nobody reads or edits them. They are now one archive, `.rekha/tools.pyz`, in git. Every `make` command goes through it: it unpacks the scripts under `tools/`, where git ignores them, and runs the one asked for.

- **Locked:** the archive is the same bytes for the same Rekha version, and the manifest holds its hash. A changed archive fails the manifest check; a changed script is put back at the next command, which says so.
- **Readable:** the unpacked scripts are plain Python with no packages, there to read.
- **Still files in git:** the settings the team's work changes (`tools/checks/*.toml`, `rules.json`, `verify_steps.toml`, `context_kinds.toml`).
- **Works without Rekha installed,** offline and in CI, since the archive is in the clone. A package from a registry would add an account, a release process and a download to every clone.

## `/rekha:init`: set up a new repo

1. **Preflight.** `rekha check preflight` reads the folder and the tools (git and a name for it, uv, Node at the pack's version, Docker installed and running, gh signed in) and lists what's missing with its install line.
   - `empty` and `new-git` go on. `has-draft` (a draft and nothing else) offers to resume. `unfinished-setup` (a confirmed profile, no commit on any branch) offers to carry on from the render. `has-profile` points to `/rekha:health`. Anything else, a link in place of `.rekha`, or a git repo that can't be read, is `not-empty` and stops.
2. **Look before asking.** Read the folder and any brief. Facts are Rekha's job; only decisions go to the owner.
3. **The interview** (section 03). Each answer is saved at once to `.rekha/profile.draft.json`.
4. **Play back, then confirm.** One short page; nothing is rendered until a clear yes. After it, only a never's kind of check can change (`rekha interview never`, before the first commit); any other answer changes with `rekha change`, below.
5. **Render.** Then the agent writes only the prose: the product doc and what the first spec page lacks.
6. **Say what each never became:** its kind of check, on now, waiting for its code, or prose only with the reason.
7. **Verify.** `make setup`, then `make verify`, which also proves every planted violation is caught. Three tries, then the agent stops and says exactly what fails.
8. **First commit.** The owner first chooses GitHub, or this computer for now. With GitHub: the remote is added with nothing pushed, `rekha identities --from-origin` (with `--no-github-checks` where they don't run), render and verify again, then one commit.
9. **The remote.** The first push of that commit, by the owner or on their yes. Where GitHub's checks don't run, the owner gets the one command that turns Actions off for the repo, so no pull request gets a red mark that means nothing.
10. **Protection,** by the owner: `tools/merge.py --protect` shows what it would switch on (a pull request before merging, `verify` and `e2e` passed on the newest `main`, no force-push), and `--protect --apply`, in the owner's own terminal, does it. A free private repo has none; the skill says so, and the pre-push hook is then the floor.
11. **Report.** What was made, how to run it, what the owner must do by hand (secrets go in the host; Rekha never asks for them), and the night run: GitHub's, or `make nightly-on` where that doesn't run.

## In a cloud session (R108)

People build in Claude Code's cloud sessions and in a project's cloud threads, so the repo works there as it does on a computer. Each session is a fresh Linux machine with a fresh clone, and nobody there to open Docker or install a tool. `make setup` finishes by itself:

- **Node:** the session's default can be older than the repo needs. Where the right one is beside it (`/opt/node<major>/bin`), every `make` command puts it first on PATH.
- **Docker:** installed and stopped. Setup starts it. On a person's own computer it never does; it asks.
- **The tests' browser:** its download can be blocked by the session's network. The browser tests there then use the Chrome that is there (`CHROME_PATH`).
- **Git's hooks** go in right after the Python packages, before anything that can fail, so a setup that stops half way still checks commits and pushes.
- **GitHub:** a cloud session lets only GitHub's REST calls through, so Rekha's tools use `gh api`, never `gh pr`.

What the guard does there is in section 05.

**`/rekha:init` from a cloud session** works on a session opened on a new, empty GitHub repo. Preflight knows what a cloud session looks like: another Node beside the default, Docker stopped (setup starts it), and a GitHub login that takes plain calls only (`gh auth status` calls it invalid). Without a GitHub repo to push to it stops before the first question, since only what is pushed is kept. An owner lands there easily, by typing the command in an ordinary chat: on their yes, with a name, the skill makes an empty private repo, attaches it and carries on in its clone, where preflight also tries a push that sends nothing (a session may be allowed less than its account); where the session can't do one of these it gives the steps by hand, with the page to start on (R138). Preflight says beforehand whether the session may make a repo, by reading the account's list of repos: a session held to the repos it was started with is refused that, and then nothing is offered (R139). The skill has one part on what differs there: questions in plain chat where there is no question tool, no remote to create, GitHub's own pages where a computer's owner gets a line for their terminal, and `make check-pr` before the owner merges on GitHub. The person turns the plugin on for their Claude account first; a cloud session has none of a computer's plugins. An owner added the plugin to their account and started the command there (2 Jan 2027). Not tried yet: the repo made from a chat, a real owner's whole interview there, and whether a session may push the first `main` itself.

## `/rekha:change`: an answer changed later (R120)

The owner says "we will take payments after all". `rekha change B2 '["personal", "payments"]'` prints what follows and writes nothing: the answer before and after, other answers that come, go or are now better otherwise, what is at stake, which rules are checked from now on and which no longer, the files that change, every place a person must change, and the work left. On the owner's yes, `--apply` with their words writes it on a branch.

**How it knows.** It plans the render twice, with the old answer and with the new one. What differs is what the answer decides, and nothing else. It refuses where the files aren't the ones this Rekha writes for the profile as it is, so no upgrade rides along, and where somebody edited one of them, so no edit is passed over.

| What | What `--apply` does |
|---|---|
| Rekha's own files | The render writes them; a file the team made its own stays and is listed |
| The team's files | **Only the lines Rekha wrote and nobody touched since** change. Any other place that would have to change stays as it is and is listed with its line; for a file the team moved, what it needs is listed |
| A file written for the old answer | Goes if nobody ever changed it, else it is listed |
| Migrations | Never rewritten and never removed, since a database may have run them. A model that changed gets a new one |
| Tables whose code goes | Listed: they stay, with what they hold, until somebody deletes them on a yes |
| A name that is gone (the product's, a role's), and an import of what Rekha's modules no longer offer | Listed, wherever the team's files still have it |
| The record | A decision with the owner's words, and a plan in `docs/plans/active/` when work is left |

- **All or nothing.** If it stops on the way, every file is put back as it was.
- **Who may merge** (C2) changes for agents only once the owner has merged it: the guard reads main's settings (section 05).
- **On a branch, with nothing uncommitted, never on `main`.** Before the first commit it needs neither words nor a decision.
- **The work no render can do** is in `core/change.toml`, a few lines for each question: accounts that hold a role that goes, the three migrations that give stored rows an organisation, data that is now sensitive.
- **Not changed here:** a never (`add-check`), a module (`make new-module`), and an answer v0 can't build, refused in the interview's own words.
- **Changing an answer is asked first**, like the rest of that list: the owner's own words for it are the yes.

`/rekha:change` finds the question from the owner's sentence, shows the result in plain words, and does the work left.

## `/rekha:upgrade`: a newer Rekha (R127)

The owner has updated the plugin and wants its setup in a repo an older one wrote. `rekha upgrade` prints "Rekha 0.1.0 -> 0.2.0", what changes for a person (`core/upgrades/`, section 13), which rules are checked from now on, the files, and every place to change by hand, and writes nothing. `--apply` writes it on a branch. Asking for the upgrade is the yes: no answer and no rule of the owner's changes with it.

**How it knows.** The merge is the one of `rekha change`, from what the older Rekha wrote to what this one writes. The older Rekha isn't fetched or run: a cloud session often can't reach it. Each render keeps the team's files as Rekha wrote them in `.rekha/as-written.zip`, and under each file of Rekha's that the team made its own, Rekha's version. A repo from before that file gets them from its own git history, by the hashes in the manifest. Where neither knows (a file changed before the first commit), the file is listed, to be compared whole.

| What | What `--apply` does |
|---|---|
| Rekha's own files and tools | Written again |
| A file of Rekha's that was changed by hand | The upgrade stops and names it. With `--keep-edits`, the owner's word, it becomes the team's own version. Such a version gets what is new merged in |
| The team's files | Only the lines Rekha wrote and nobody touched since change. Every other place is listed with its line, and in full in a file inside `.git`, with all that Rekha changes in that file |
| New imports and names in `__all__` | Go in beside what the team added there: their order says nothing |
| A version number the team has raised itself | Stays, and isn't listed |
| A file Rekha no longer writes | Goes if nobody ever changed it, else it is the team's |
| A module made with `make new-module` | Left alone: no render wrote it |
| Migrations | Never rewritten. A model that changed gets a new one; one of Rekha's that lands beside the team's own is named, with the command that joins them |
| A question that is new | Takes Rekha's recommended answer and is listed for the owner; without one, the upgrade stops and asks for `--answer` |
| Versions of Python, Node and the like in the profile | The pack's |

- **One version at a time writes a repo.** `rekha render` and `rekha change` refuse a repo another version wrote, and say to upgrade first. A newer Rekha's own files among an older one's leave an app that doesn't start: tried on a repo of a week earlier, `make setup` failed and 7 of 16 quick checks with it.
- **Rekha's version goes up with every change to what it writes or does.** Claude Code keeps an installed plugin at its version until that number changes, so without it nobody gets the change.
- **All or nothing, on a branch, with nothing uncommitted,** as `rekha change`. Work left goes into a plan.
- **A line that stands in a file more than once** is changed only where the lines around it say which one is meant; else the place is listed.
- **A line of the team's right beside lines that change** makes it a place to look at: when Rekha takes out a target to which they added a line, that line would end up in the one above.
- **A clone with only the last commits** is refused where the repo keeps no copy of what Rekha wrote: the answer is in the rest of its history.
- **Too old:** a repo from before the tools were one file (R106).

## Adding a rule later

The repo's `add-check` skill restates the rule, picks its kind of check and parameters, records it in the profile and runs `make rules`, which rebuilds the rule list and the `## Never` part of `docs/facts.md`. The owner's own words for a rule are the yes. If no kind of check fits, the rule goes in as "prose only" with a reason, and `make health` lists it.

## `/rekha:health`: is the setup still true?

`make health` runs in the repo, without the plugin, and at night. `/rekha:health` runs it and explains the result: a level, a score by area, and findings, worst first, each with its fix (section 10). It fixes only on a branch, as the repo's own rules say, and never takes the owner's reading of decisions as done (`make health SEEN=1` is the owner's).

### A repo Rekha didn't set up (R024, R100)

- **`rekha health --repo <path> [--json]`** (default: this folder) prints the score: a level, the score by area, what it doesn't cover, each stack it found and whether a pack checked it, and the findings worst first, each with what is wrong, where, and one fix. The text ends: "Next: `/rekha:adopt` sets this repo up beside what it has, and keeps today's gaps from growing." Exit 0 with a report, whatever the level; 2 when the folder isn't there, or is one Rekha set up (it says to run `make health` there) or began to (an unfinished interview: `/rekha:init`) and this computer recorded it as the owner's; 4 for such a folder with no record (nothing of it runs; third review, 22 Dec). With `--json` a Rekha folder gets `{"kind": "rekha-setup", "setup": "profile"|"draft", "mine": …, "message": …}`.
- **`rekha health --mine <folder>`** records a Rekha folder as the owner's on this computer, in `~/.config/rekha/owned.json` (`~` from the system's account list, never `$HOME`): its real path, device and inode numbers. It refuses a coding agent (its variables, as `make db-reset` reads them) and needs a person at a terminal. `rekha interview answer` records the folder it works in (it refuses beside a profile), so the owner's own `/rekha:init` needs no extra step; `rekha render` records nothing.
- **`/rekha:health [folder]`** (default: this folder) runs `rekha health --repo <folder> --json` first and takes the path its exit says: the score (0), the repo's own check or `/rekha:init` (2), or nothing at all, with the message's line for the owner (4). It says the level, then what the score doesn't cover and each stack with no pack and what that leaves unchecked, then the findings worst first, one line each, and closes with `/rekha:adopt`, which sets such a repo up. In this path it makes no fix and writes no file, and never runs the repo's own commands.
- **Read only.** It writes nothing in the folder (`.git` included), starts no program (no git, no package manager, no test, no hook), imports nothing of the repo and uses no network. The files git holds are read from `.git/index` by Rekha itself. It follows no link and opens only plain files. A secret-looking value is shown by file, line and kind, never its text, and no absolute path is printed, so the report is the same from any folder.
- **Nothing of the folder it starts in runs.** The `rekha` shim starts Python isolated (`python -I -X utf8 -m rekha`), for every command, so a `rekha/` folder, an `argparse.py` or a `sitecustomize.py` there is never imported (`python -m` would put that folder first on the import path); `uv`, given Rekha's own project, reads no `uv.toml` or `.python-version` from it. The skill passes the folder as an absolute path (`--repo "$PWD"`). The shim narrows what a session's environment can steer (second and third reviews, 22 Dec): the plugin's own copy, found from its own place (links followed), never from `CLAUDE_PLUGIN_ROOT`; `uv` only from an absolute `PATH` entry (`~/` expanded); every `UV_` variable dropped but `UV_SYSTEM_CERTS` and `UV_NATIVE_TLS` (they only choose which certificates to trust), and no uv settings file read but the owner's own (`.config/uv/uv.toml` in their account's home, from the account list, never `$HOME` or `$XDG_CONFIG_HOME`; `--no-config` without one: a network that checks its own certificates needs it), so the Python, the environment, the cache and the index are the plugin's `uv.lock` and uv's defaults. The real protection for an untrusted folder is a session started elsewhere.
- **A folder nobody vouched for.** The normal `/rekha:health` runs the repo's own `tools/health` and `make verify`, so the skill takes it only for a folder the CLI says this computer recorded as the owner's (a profile file is easy to copy); any other gets neither, and the skill shows the line the owner may type in their own terminal and stops (it never runs that line). It never looks for the profile itself, and on exit 2 or 4 from the score's path shows the message and stops. The score itself reads only, but a Claude Code session opened in a folder already takes its settings, hooks and `CLAUDE.md`: such a folder is scored from a session started elsewhere, `rekha health --repo <path>` (second review, 22 Dec).
- **It is the plugin's** (`core/rekha/readiness/`), never rendered: a rendered repo has its own `make health`. The levels, the checks and what they can't see are in section 10's addition of this date; how a pack adds its checks, in section 06's.

## `/rekha:adopt`: an app that already exists (R128)

What it writes, and why so little: section 04, "An app that exists". The steps are in `skills/adopt/SKILL.md`; the program does what an agent would do differently each time.

1. **Look.** The score (`rekha health`) and the facts (`rekha adopt look`): main branch, commands, migrations, tests, pages for agents, other agents' programs, the env files git holds. Both only read.
2. **Check the facts.** The agent tries each command before it is written down, and drafts three to five nevers from what the code guards today.
3. **Ask** one round: the sensitive data, how changes get in, ask or decide, the stage. Then the drafted nevers, for the owner to correct. A fact the code shows is never a question.
4. **Show.** The answers go into `.rekha/setup.json`; `rekha adopt plan` says what will be added, what stays, how each never is kept or that nothing checks it, how often each is broken today, and which of the last 50 changes would have waited for the owner's yes, and for what: an approval that is asked for too often is given without reading (R139). Only the owner's clear yes goes on.
5. **Write.** `rekha adopt write`, the app's own formatter and checks, `sh .rekha/check prove`, one pull request, which the owner merges whatever they answered.

- `write` refuses on the main branch, and writes nothing when a file of the app's stands where one of Rekha's goes, or when somebody changed one of Rekha's by hand. It also stops when an answer names a place that holds no file, since a rule on one would never say a word. Each stop names its fix.
- **To change an answer,** run it again: it rewrites only what follows from that answer. A newer Rekha comes in the same way. A second run with nothing changed writes nothing.
- A repo Rekha made from the start is refused: that is `/rekha:change`.

## Later (not v0)

- `/rekha:rule` (v1): `add-check` from the plugin, with the interview's question style.
- More stack packs (section 06).
