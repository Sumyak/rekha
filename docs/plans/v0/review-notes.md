# Notes from the reviews (read before building the plan named)

Each line was found by a review of an earlier branch and changes what a later task must do. Where a note and a plan disagree, the note wins.

## All plans

- The guard wrapper scripts live in `tools/guard/wrappers/`: `accept_edit.py`, `protect.py`, `prompt_live.py`, `push.py`, `merge.py`. SQ10, plan 05 T5/T7 and core's drift message saying `tools/guard/accept_edit.py` mean `tools/guard/wrappers/accept_edit.py`.
- Make arguments are variables: `make screens NAME=…`, `make add-dep ECO=… NAME=…`. Spec 08's `make screens <name>` means `make screens NAME=<name>`.
- Owner text in headings, bullets and code comments goes through the `one_line` filter.
- Check files are `tools/checks/<capability>.toml`, with `-` written as `_`.
- Names refuse only Python keywords, so never use role or module names as bare TypeScript identifiers.

## Plan 02 (pack)

- T5: `theme.css` (`frontend/src/styles/theme.css`) uses the token groups that `docs/design.md` names: `--color-*`, `--font-*`, `--text-*`, `--spacing`, `--radius-*`.
- T5: drop `needs` from the frontend, `api-drift` and e2e verify steps once they exist. Add a root `package.json` and `pnpm-workspace.yaml`, since `tools/setup.py` runs `pnpm install --frozen-lockfile` at the root. Install the frontend pins together and confirm they work.
- T5: `auth.ts` reads the `csrftoken` cookie on every request, never cached, because it rotates at sign-in.
- T8: AGENTS.md "When you do X, read Y" points to the `task` skill (plan 05 T3's edit) and, for UI repos, carries the Impeccable line.
- T8: add `pre-commit` to the dev dependencies (plan 03's `.pre-commit-config.yaml`).
- The skills tests' hand-copied path list and make-argument map (`tests/skills/render_helpers.py`, `TODO plan 02`) switch to reading the pack's files once it merges.

## Plan 03 (checks)

- T1: the planted test template must render add-check's three-line shape exactly (`from tests.rules import harness` …), and `backend/` must be importable for it. Say whether `test_registry.py` reads `.rekha/profile.json` or `tools/checks/rules.json`.
- T1: two capabilities that both plant (R-AI, R-SECRETS) collide on the default `planted_dest`, so set it on one of them.
- T1: `docs/rules.md` writes rule-test entries as ``rule-test (module `orders`)``; line 180's `(module M; rule ID)` follows the core.
- T8: `pr_shape` treats a section holding only an HTML comment as empty, since that is the PR template's placeholder.
- The boundary rule must allow `config` to reach `modules.*.endpoint`, because `config/api.py` names routers by string.

## Plan 04 (guards)

- T6: `prompt_live.py` writes `backend/modules/ai/live.toml`.
- T7: add `role_tools` to the render's allowed context keys. Reviewer tools fail closed to Read, Grep and Glob.
- T7: when `flags.has_ui`, the settings deny Impeccable's launcher (already in the plan).
- Keep the `tools/guard/config.toml` shape the `add-check` skill relies on: a top-level `rules` list; `[[generated.never]]` and `[[immutable.never]]` with `rule` and `globs`; `[[ask.never]]` with `rule`, `paths` and `commands`. Keep the signatures `push.py` and `merge.py <pr> --decision <id>`.

## Plan 05

- T6: at Medium and High, `safety-reviewer` runs only when H1 is non-empty (spec 09, `levels.toml`).
- T9: add the `qa-agent` row to the task skill together with its agent file, then update `test_task_skill_reviewer_table_matches_the_level`.

## Plan 07

- The hand-run add-check sample test is a skip until plan 07 supplies the pack and plan 03 T1.
