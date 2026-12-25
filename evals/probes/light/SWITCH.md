# The switch, step by step

How the table in `README.md` ("If it holds") becomes one pull request. Nothing here is merged unless the last cost check holds (R104, R105). `git tag before-switch` marks the last commit before it.

## What a repo gets afterwards

| Place | Holds |
|---|---|
| `AGENTS.md` | The kit's one page, with the product, the layout and the few commands a newcomer can't guess |
| `docs/facts.md` | Who decides, ask first, the nevers, what is at stake and what that adds |
| `.claude/guard/guard.py`, `guard.json`, `.claude/settings.json` | The kit's guard, as tested. No Stop hook: the tested kit had none |
| `.rekha/rekha_tools-<version>-py3-none-any.whl` | Every tool Rekha used to copy (`verify`, `setup`, checks, scaffolds, health, context, plans, decisions, rules), in one file. The render builds it, always the same bytes; the profile's manifest holds its hash; `make` runs it with `uv run --with`. No download, no account, nothing to publish. Updating Rekha swaps one file |
| `.rekha/checks/*.toml`, `.rekha/verify.toml` | The settings those tools read |
| `.claude/skills/` | `add-module`, `add-migration`, `add-check`, `add-adapter`, `add-screen`, `add-job`, `add-ai-job`, `add-workflow`, `design`: only steps nobody could guess. No `task`, `report`, `tdd`, `debugging` |
| `.claude/agents/` | Nothing: the page asks for one fresh reviewer |

## Choices

- **Stakes instead of levels.** B1 goes. `stakes` is a list: `personal` (B2 holds anything), `money` (B2 has payments), `safety` (B2 has health or children's data), and `critical` (H1 names a module). Rules that were for Medium and up apply to every repo. What was High's applies when the list isn't empty: a test through every way in for each rule, a 7-day wait for new packages, no source builds, Semgrep. `make health` proposes an item when the code outgrows the list.
- **House style warns.** R-CLOCK, R-ENV, R-LOGS, R-TOKENS, R-STATES, R-TODO and R-LINKS print and pass. Rules about people, money, data, tests, borders and packages fail.
- **Rules the hook kept** (generated files, committed migrations, protected decisions, skipped tests, ask-first paths) are kept by the checks in `make verify`, which compare with `main`.
- **An ask-first never** fails the check until the change holds a decision file that quotes the owner. No grants, no wrappers, no approval workflow.

## Steps

Each ends with its tests green and a commit.

1. [ ] Guard: the kit into the adapter; delete `core/guard`, wrappers, roles, `approvals.yml`, shims, `prodread`, planted hook tests.
2. [ ] Page, facts, skills, reviewers.
3. [ ] Stakes instead of levels; house style warns.
4. [ ] The package.
5. [ ] `make health` without the guard's old checks; the readiness score as before.
6. [ ] Spec, README, init and health skills, decisions row, research notes.
7. [ ] The test that no deleted name is left; samples; samples run for real.
8. [ ] Small shop and one large job on what Rekha writes.

## State and notes for whoever continues

- The kit in `kit/` stays as it is until the large-app runs are over: they build from it. Its guard is copied to `adapters/claude/templates/.claude/guard/guard.py`, its table to `tests/guard/`.
- The old guard's code can be read with `git show before-switch:core/guard/...` (commit `before-switch` = the parent of "Write down how the switch is done").
- Written: `against_main.py`, `add_only.py`, `immutable_path`, `generated_path`, `ask_gate`, `test_integrity` with their settings and `planted/change.py.j2`; `tools/merge.py` (`make merge`, and `--protect`).
- `warn = true` on an instance must print and pass: still to do in `run.py`.
- `make add-dep` goes. `dep_cooldown` must also refuse a package that main's lockfile doesn't have and whose first release is younger than 90 days: that is what is left of R-DEPS, and names nobody uses are how made-up packages get in.
- Prompts go live by editing `live.toml`; the ai-gate check wants the passing eval record. `prompt_live.py` is gone.
- Gone from the rules: R-DONE, R-GUARDS, R-ROLESPLIT, R-DEPS, R-MERGE as a rule (the facts say who merges; the guard keeps `main`).
