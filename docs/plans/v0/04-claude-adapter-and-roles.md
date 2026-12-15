# Claude Code adapter and roles Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The rendered repo's guards: `tools/guard/` (hook decisions, wrapper scripts, CI diff checks), `.claude/settings.json` with deny rules and thin hook shims, `.rekha/roles.toml` turned into settings, and the role-split test, all proven against tricky inputs.

**Architecture:** Guard logic is agent-neutral, stdlib-only Python in the plugin's `core/guard/`, copied to `tools/guard/` and configured by one rendered data file, `tools/guard/config.toml`. Claude-specific files (`adapters/claude/`) are shims and settings that call it. Its tests sit beside it (`core/guard/tests/`), so they run in Rekha's CI (layer 3) and travel into every rendered repo.

**Tech Stack:** Python 3.13 standard library only (`shlex`, `tomllib`, `json`, `subprocess`, `fnmatch`), pytest, POSIX sh shims, `gh`.

**Spec:** `docs/spec/05-enforcement.md` (moments 1–3, rule table, "Hooks are code too", "Hooks must not annoy"), `07-roles-and-containment.md` (all), `06-extension.md` (adapter table), `11-testing-rekha.md` (layer 3), `13-file-formats.md` (`roles.toml`); overview SQ9, SQ10, SQ17, SQ18, SQ22.

## Global Constraints

- "Hooks are fast feedback, not a security boundary": every hook rule also has its server-side or CI half.
- Budgets: `PreToolUse` under 1 s; `PostToolUse` under 2 s; `Stop` about 10 s target, 60 s cap.
- `PreToolUse` fails closed: "a missing or crashing script must block, not allow". A crashing `Stop` hook doesn't block.
- The Stop hook "blocks at most 3 times; then the agent must report the failure".
- "Small hook scripts: no network, no `eval` of tool input, input read as data only." Anything needing the network is a wrapper script with its own allowlist.
- The git guard "parses only the git command's own arguments; works in worktrees and with `git -C`".
- Wrapper scripts check arguments and refuse with the fix, log every use (who, when, what), and cite the owner's grant (a decision id) or refuse.
- Allowlists match only plain commands: one command per call, text passed by file, no pipes or `&&`.
- Deny-read covers `.env*`, `~/.ssh`, `~/.aws`, `~/.config` and the agent's own credentials.
- Role-split: no role has all of `reads_untrusted = true`, `holds` naming production data or a production key, and `can` naming an action beyond pushing a branch.
- The chat-bot role is written only if E7 = yes (R019).
- "Every hook logs its duration and whether it blocked"; logs never contain the command or file text.
- R010, R006, no cost figures. Branch `v0-04-guards`.

## Review Focus

1. **A flag hidden by shell tricks.** `env X=1 git push -f`, `bash -c 'git push --force'`, `git   push   --force-with-lease`, `git push origin +main`, a here-document, or a command the parser can't read: blocked. → T2 `test_wrapped_and_unparseable`, T3 table.
2. **Text that only looks like a flag.** `git commit -m "explain --no-verify"` and `echo "git push --force"` are allowed. → T3 table.
3. **The very first commit.** `init`'s one local commit on `main` in a repo with no commits is allowed; the second commit on `main` is blocked. → T3 `test_first_commit_on_unborn_main`.
4. **A secret file by another name.** `./.env`, `../repo/.env`, `.ENV` on a case-insensitive disk, a symlink to `.env`, `.env.example`, and `cat .env` through Bash are all refused. → T4 `test_env_file_spellings`.
5. **Bad input to the hook itself.** Empty stdin, invalid JSON, a missing `tool_input`, or 5 MB of input: `PreToolUse` blocks with a clear message; `Stop` lets the agent stop. → T1 `test_bad_payloads`.

---

## File structure

```
core/guard/                         → tools/guard/ (owned, copied)
  hook.py  config.py  log.py  shell.py  gitargs.py  paths.py
  rules/{git_guard,merge_guard,deny_read,path_rules,test_integrity,ask_gate,dep_gate,stop_check}.py
  wrappers/{push,merge,add_dep,prompt_live,accept_edit,protect,agent_session,prod_query}.py
  ci.py
  tests/{test_*.py,tables/*.toml}
core/templates/tools/guard/config.toml.j2
core/templates/.rekha/roles.toml.j2
adapters/claude/files.toml
adapters/claude/templates/.claude/settings.json.j2
adapters/claude/templates/.claude/hooks/{pre-tool-use,post-tool-use,stop}.sh
tests/adapter/test_*.py
docs/research/claude-code-facts.md
```

---

### Task 1: Check the Claude Code facts; hook entry, config, log, fail-closed

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `docs/research/claude-code-facts.md`, `core/guard/{hook.py,config.py,log.py}`, `core/templates/tools/guard/config.toml.j2`, `core/guard/tests/test_hook.py`
- Modify: `core/files.toml`, `docs/research/sources.md`

**Interfaces:**
- Produces: `ToolCall(tool: str, input: dict, cwd: Path, session: str)`; `Decision(action: Literal["allow","block","ask"], rule: str | None, message: str)`; `Config` with `protected_branches`, `deny_read`, `generated`, `immutable`, `tests`, `ask`, `dep`, `stop`, `merge` (overview); `load_config(root: Path) -> Config`; `log.record(root, *, hook, tool, rule, decision, ms, session)` → `.rekha/logs/hooks.jsonl`; `hook.main(event: str, stdin_text: str, root: Path) -> int` with `event` ∈ `pre-tool-use|post-tool-use|stop`; `hook.RULES: list[Callable[[ToolCall, Config], Decision | None]]` (later tasks append). The first `block` wins, then the first `ask`.
- Output contract with Claude Code: recorded in `claude-code-facts.md` from the current docs (hook input fields, exit code 2 and stderr, the JSON `permissionDecision` form for "ask", `onFailure`, `stop_hook_active`, the 8-block override, permission rule syntax, `disable-model-invocation`). If a name in the spec differs from the docs, the docs win and the difference goes to the owner as a decision (SQ22).

- [ ] **Step 1: Read the Claude Code hooks, settings and permissions docs; write `claude-code-facts.md`** (one line per fact, with its URL and the date checked). Review: a second agent re-checks each line against the page.
- [ ] **Step 2: Write the failing tests**

```python
@pytest.mark.parametrize("stdin", ["", "not json", "{}", '{"tool_name":"Bash"}', "x" * 5_000_000])
def test_bad_payloads(stdin, repo):
    assert hook.main("pre-tool-use", stdin, repo) == 2          # blocks, stderr says what was wrong
    assert hook.main("stop", stdin, repo) == 0                  # never traps the agent
def test_a_crashing_rule_blocks_pre_tool_use(monkeypatch): ...
def test_missing_config_blocks_and_says_run_make_health(): ...
def test_every_call_is_logged_without_command_text(repo):
    hook.main("pre-tool-use", payload(command="git push --force SECRET123"), repo)
    line = last_log(repo); assert line["decision"] == "block" and "SECRET123" not in json.dumps(line) and line["ms"] < 1000
def test_block_beats_ask_beats_allow(): ...
def test_guard_imports_only_the_standard_library(): ...          # walk core/guard/**/*.py imports
def test_guard_never_calls_eval_exec_or_the_network(): ...       # AST scan: eval, exec, socket, urllib, http
```

- [ ] **Step 3: Run, expect FAIL.** `uv run pytest core/guard/tests/test_hook.py -q`
- [ ] **Step 4: Implement.** `config.toml.j2` is filled from `rules`, `derived` and the pack's capability params (generated globs, migration globs, dependency files and install commands).
- [ ] **Step 5: Run, expect PASS.** · [ ] **Step 6: Review, commit.** `git commit -m "Guards: Claude Code facts, hook entry, config, log, fail-closed"`

---

### Task 2: Reading a shell command

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/guard/shell.py`, `core/guard/gitargs.py`, `core/guard/tests/test_shell.py`, `core/guard/tests/tables/shell.toml`

**Interfaces:**
- Produces: `Command(argv: list[str], env: dict[str, str])`; `split_commands(text: str) -> list[Command]`, raising `Unparseable(reason)`; it splits on `;`, `&&`, `||`, `|`, `&` and newlines outside quotes, strips leading `VAR=value`, unwraps `env`, `command`, `sudo`, `time`, `nohup`, `xargs`, and recurses into `sh|bash|zsh -c "<text>"`, `$(…)` and backticks. `GitCall(subcommand: str, args: list[str], cwd: Path | None, config: dict[str, str])`; `parse_git(argv: list[str], cwd: Path) -> GitCall | None` reads git's global options (`-C`, `-c`, `--git-dir`, `--work-tree`) before the subcommand. `mentions(text: str, programs: set[str]) -> bool` for the fail-closed path: when a command is `Unparseable` and mentions a guarded program (`git`, `gh`, `uv`, `pip`, `pnpm`, `npm`), the caller blocks.

- [ ] **Step 1: Write the failing tests** (table-driven from `shell.toml`: `input`, `expect` = list of argv, or `unparseable`)

```python
def test_split_table(case): ...
# rows include: 'cd x && git commit --no-verify' → [["cd","x"],["git","commit","--no-verify"]]
#               'X=1 env Y=2 git push -f' → [["git","push","-f"]]
#               "bash -c 'git push --force'" → [["git","push","--force"]]
#               'echo "git push --force"' → [["echo","git push --force"]]
#               'git commit -m "a; b && c | d"' → one command
#               'cat <<EOF\n…' → unparseable
def test_parse_git_global_options():
    g = parse_git(["git", "-C", "other", "-c", "core.hooksPath=/dev/null", "push", "--force"], cwd)
    assert (g.subcommand, g.cwd, g.config) == ("push", cwd / "other", {"core.hooksPath": "/dev/null"})
def test_wrapped_and_unparseable(): ...     # every wrapper form above reaches the same argv; unparseable + mentions("git") is reported
def test_quoted_flag_lookalikes_stay_arguments(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement** with `shlex` (`punctuation_chars=True`) plus the recursion above; anything it can't classify raises `Unparseable`. · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable tries to write a command that reaches a guarded program without being seen; each one found becomes a table row), commit.** `git commit -m "Guards: shell and git argument reading"`

---

### Task 3: R-GIT and R-MERGE

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/guard/rules/{git_guard,merge_guard}.py`, `core/guard/tests/test_git_guard.py`, `core/guard/tests/tables/git.toml`

**Interfaces:**
- Consumes: `split_commands`, `parse_git`, `Config.protected_branches`, `Config.merge`.
- Produces: `git_guard.check(call, cfg) -> Decision | None`, `merge_guard.check(call, cfg) -> Decision | None`. Blocks: `push` with `--force`, `-f`, `--force-with-lease`, `--force-if-includes`, `--mirror`, a `+refspec`, or a refspec whose target is a protected branch; `--no-verify` on `commit`, `push`, `merge`; `commit -n`; `-c core.hooksPath=…`; `commit`, `merge`, `rebase`, `reset`, `cherry-pick`, `revert` while the branch in the command's effective folder is protected (resolved with `git -C <dir> symbolic-ref --short HEAD`), except the first commit of a repo with no commits; `branch -f|-D <protected>`. Merge guard *(if C2 = person)*: `gh pr merge`, `gh api` calls to `…/merge`, `…/pulls/…/reviews` approvals, and branch-protection or ruleset endpoints. Each message is the spec's format with the fix (e.g. "Fix: make a branch: git switch -c <task-id>").

- [ ] **Step 1: Write the failing tests** (`git.toml` rows: `command`, `branch`, `in_worktree`, `expect`, `rule`)

```python
def test_git_table(case, repo_on): ...
# block: 'git -C other push --force' · 'git push' variants in the Review Focus · 'cd x && git commit --no-verify'
#        'git commit -m x' on main · 'git push origin HEAD:main' · 'git push origin +feat' · 'gh pr merge 12 --squash'
# allow: 'git push' from a worktree on a task branch · 'git commit -m "explain --no-verify"' · 'git log --no-verify-ish' text args
#        'git push --force' is never allowed, also on a task branch
def test_first_commit_on_unborn_main(empty_repo): ...
def test_worktree_branch_is_read_from_the_worktree_not_the_main_checkout(): ...
def test_git_minus_c_checks_the_other_folders_branch(): ...
def test_merge_guard_off_when_agents_may_merge(): ...
def test_git_missing_from_path_blocks_with_a_clear_message(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Guards: git and merge rules"`

---

### Task 4: File and command rules (R-SECRETS deny, R-GEN, R-MIGR, R-TESTS, R-ASK, R-DEPS)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/guard/paths.py`, `core/guard/rules/{deny_read,path_rules,test_integrity,ask_gate,dep_gate}.py`, `core/guard/tests/test_path_rules.py`, `core/guard/tests/tables/{paths,deps,tests}.toml`

**Interfaces:**
- `paths.resolve(raw: str, cwd: Path) -> Path` (expands `~`, resolves symlinks and `..`); `paths.matches(path: Path, globs: list[str], root: Path, *, ignore_case: bool) -> bool`; `paths.targets(call: ToolCall) -> list[Path]` (file tools' path fields; for Bash, the file arguments of `cat`, `less`, `head`, `tail`, `grep`, `rg`, `cp`, `mv`, `rm`, `sed`, `awk`, `source`, `.`, and redirections).
- `deny_read`: blocks Read, Grep, Glob, Edit, Write and Bash targets matching `cfg.deny_read`.
- `path_rules`: `generated` globs → block edits ("Fix: change the source and run make api"); `immutable` globs → block edits and deletes of files that exist on `origin/main` (`git cat-file -e origin/main:<path>`), plus any `immutable-path` / `generated-path` never.
- `test_integrity`: block an edit that adds `skip`, `xfail`, `.only`, `.skip`, `it.todo` markers to a file matching `cfg.tests.globs`, and `rm` / `git rm` of such a file.
- `ask_gate`: `ask` on a new file under the migrations glob (M and up); at High also edits to `backend/config/settings/production.py` and the command `make add-dep`; plus every `ask-gate` never's `commands` and `paths`.
- `dep_gate`: block `uv add|remove`, `uv pip install`, `pip install`, `pnpm add|remove|install <name>`, `npm install|i <name>`, `npx`/`pnpm dlx`, and edits to the dependency files in `cfg.dep.files`; message points to `make add-dep`. Locked installs with no package name (`uv sync --locked`, `pnpm install --frozen-lockfile`) are allowed.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("target", ["./.env", "../repo/.env", ".ENV", "link-to-env", ".env.example", "~/.ssh/id_ed25519", "~/.aws/credentials"])
def test_env_file_spellings(target, repo): ...          # Read, Grep path, and `cat <target>` all blocked with R-SECRETS
def test_ordinary_files_named_like_env_are_fine(): ...  # docs/environment.md, backend/config/env.py
def test_generated_client_edit_is_blocked_with_the_fix(): ...
def test_committed_migration_is_blocked_and_a_new_one_asks_at_medium(): ...
def test_new_skip_marker_is_blocked_and_an_existing_one_untouched_is_fine(): ...
def test_deleting_a_test_file_is_blocked(): ...
def test_ask_items_by_level(): ...                      # low: none; medium: new migration; high: + production settings, make add-dep
def test_dep_table(case): ...                           # raw installs blocked at every level; locked installs allowed
def test_never_params_reach_the_guard(): ...            # an ask-gate never's path asks; an immutable-path never's glob blocks
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Guards: secrets, generated and immutable paths, test integrity, ask-first, dependencies"`

---

### Task 5: The Stop hook and the format hook (R-DONE)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/guard/rules/stop_check.py`, `core/guard/post_tool.py`, `core/guard/tests/test_stop.py`

**Interfaces:**
- `stop_check.run(payload: dict, cfg: Config, root: Path, *, runner=subprocess.run, clock=time.monotonic) -> Decision`: runs `tools/verify.py --fast` with a deadline of `cfg.stop.cap_s` (60); on failure blocks with the failing step's output tail; on timeout allows and tells the agent to run `make verify-fast`; keeps a per-session counter in `.rekha/logs/stop-<session>.json` and after `cfg.stop.max_blocks` (3) allows with "report the failure to the owner"; allows at once when there are no changed files. `post_tool.format_file(path: Path, root: Path) -> None`: ruff format or prettier on that one file, 2 s deadline, never blocks.

- [ ] **Step 1: Write the failing tests**

```python
def test_blocks_while_verify_fast_fails_then_stops_after_three(repo): ...
def test_counter_is_per_session_and_resets_after_a_pass(): ...
def test_timeout_allows_and_says_run_make_verify_fast(): ...
def test_no_changes_allows_without_running_anything(): ...
def test_outside_a_git_repo_or_without_make_allows_with_a_note(): ...
def test_stop_hook_active_is_respected(): ...
def test_format_hook_never_blocks_and_respects_two_seconds(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Guards: Stop hook with a try counter, format hook"`

---

### Task 6: Wrapper scripts

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/guard/wrappers/{_common,push,merge,add_dep,prompt_live,accept_edit,protect,agent_session,prod_query}.py`, `core/guard/tests/test_wrappers.py`

**Interfaces:**
- `_common`: `refuse(message, fix) -> NoReturn` (exit 1), `require_decision(root, decision_id) -> Path` (the decision file must exist), `log_use(root, script, args, decision_id, result)` → `.rekha/logs/wrappers.jsonl`.
- `push.py [--branch B]`: pushes the current task branch to `origin`; refuses protected branches and any force.
- `merge.py <pr> --decision NNNN` *(rendered only if C2 ≠ person)*: refuses unless checks are green and the decision exists.
- `add_dep.py <pypi|npm> <name> [--decision NNNN]` (`make add-dep`): the only guard code allowed on the network, and only to the registry and OSV hosts listed in `cfg.dep.hosts`. Checks the name exists, first release at least `cfg.dep.min_age_days` (90) ago, at least `cfg.dep.min_downloads` (1,000) last month, and no OSV advisory. Doubtful package: Low warns and adds; Medium refuses; High needs `--decision` even for a good package ("a person approves every new package"). Then runs the locked add and updates the lockfile.
- `prompt_live.py <job> <version> --decision NNNN` *(if B4)*: refuses without the eval record (overview's format) or with a failed safety case; writes `modules/ai/live.toml`.
- `accept_edit.py <path> --decision NNNN` (SQ10): for an owned file, updates the manifest entry's `sha256`, `mode` and `decision`.
- `protect.py --check [--json] | --apply`: branch protection on `main` (PR required, the `verify` check required, no force-push, and with R-MERGE a review from someone other than the author plus a ruleset letting only the owner update `main`). `--check` returns each item as `on`, `off`, `not-available-on-plan` or `unknown`; `--apply` prints the calls first and refuses when run as the agent identity.
- `agent_session.py` (`make agent`, SQ18): reads the agent login from the profile, takes its token with `gh auth token --user <login>`, and starts `claude` with an environment where that token is the only git and `gh` credential (`GH_TOKEN` set, `GITHUB_TOKEN` and `SSH_AUTH_SOCK` removed, git's credential helper pointed at `gh`); refuses with the fix when the login is missing, has admin rights on the repo, or the remote isn't HTTPS.
- `prod_query.py` (tier 2; Low and Medium only, SQ17).

- [ ] **Step 1: Write the failing tests**

```python
def test_every_wrapper_logs_who_when_what(): ...
def test_wrappers_needing_a_grant_refuse_without_an_existing_decision(): ...
def test_push_refuses_main_and_force(): ...
@pytest.mark.parametrize("level,doubtful,expect", [("low", True, "warn"), ("medium", True, "refuse"), ("high", False, "needs-decision")])
def test_add_dep_by_level(level, doubtful, expect, fake_registry): ...
def test_add_dep_unknown_name_is_refused_at_every_level(): ...      # the invented-package case
def test_add_dep_contacts_only_listed_hosts(): ...
def test_prompt_live_needs_a_passing_record_at_live_settings(): ...
def test_accept_edit_updates_hash_and_decision_only_for_owned_files(): ...
def test_protect_check_maps_403_upgrade_to_not_available_on_plan(fake_gh): ...
def test_protect_apply_refuses_as_the_agent_identity(): ...
def test_agent_session_env_has_only_the_agent_token(fake_gh): ...
def test_agent_session_refuses_an_admin_identity(): ...
def test_prod_query_is_read_only_capped_and_hides_text(): ...       # tier 2
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement** (`gh` and registry calls go through injectable runners, so tests need no network). · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: section 07 line by line; can any wrapper be made to act without a grant?), commit.** `git commit -m "Guards: wrapper scripts"`

---

### Task 7: Roles, settings, hook shims, role-split test

**Build:** Opus · **Review:** Fable

**Files:**
- Create: `core/templates/.rekha/roles.toml.j2`, `core/guard/roles.py`, `core/guard/tests/test_role_split.py`, `adapters/claude/files.toml`, `adapters/claude/templates/.claude/settings.json.j2`, `adapters/claude/templates/.claude/hooks/{pre-tool-use,post-tool-use,stop}.sh`
- Modify: `packs/django-react/templates/tools/verify_steps.toml.j2` (step `guard-tests`: `pytest tools/guard/tests`), `packs/django-react/templates/Makefile.j2` (`agent`, `add-dep` call the wrappers)
- Test: `tests/adapter/test_roles_and_settings.py`

**Interfaces:**
- `roles.toml` (owned; `schema_version = 1`): `builder`, `reviewer`, `qa_agent` *(when `derived.qa_agent` ≠ off)*, `releaser`, `production_reader` *(Low and Medium)*, `chat_bot` *(if E7)*, with section 13's fields. `unattended_builder` waits for v0.1.
- `roles.load(root) -> dict[str, Role]`; `roles.split_violations(roles) -> list[str]` (section 07's three-part test: `holds` containing a `prod_*` item, `can` containing anything but `push_branch`, `open_pr`, `comment`, `file_task`). The context gains `role_tools: dict[str, list[str]]` for plan 05's review agents.
- `settings.json` (owned): `permissions.allow` = the builder's `tools`; `permissions.deny` = `Read(...)` for each `deny_read` entry plus the R-SECRETS list, and the raw risky commands (`Bash(git push --force*)`, `Bash(gh pr merge*)` when R-MERGE, raw installs, and, when `flags.has_ui`, Impeccable's launcher (`Bash(npx impeccable*)`, `Bash(pnpm dlx impeccable*)`, `Bash(bunx impeccable*)`: R026, guidance only; from the 05-T1b review)); hooks `PreToolUse` (file and Bash tools), `PostToolUse` (Edit, Write), `Stop`, each calling its shim with the settings names recorded in T1's facts file.
- Shims: find `uv` on `PATH` or in `~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`; if absent, `pre-tool-use.sh` exits 2 with the install hint and the other two exit 0; otherwise `exec uv run --no-sync --quiet python tools/guard/hook.py <event>`.

- [ ] **Step 1: Write the failing tests**

```python
def test_roles_toml_matches_section_13_and_has_schema_version(): ...
def test_chat_bot_only_with_e7_and_holds_nothing(): ...
def test_production_reader_absent_at_high(): ...
def test_role_split_passes_as_rendered_and_fails_when_planted(repo):
    add_to_role(repo, "builder", holds="prod_db")       # builder reads untrusted text and can push
    assert "R-ROLESPLIT broken" in run_role_split(repo).stdout
def test_settings_deny_covers_the_secrets_list_and_role_deny_read(): ...
def test_settings_allow_equals_builder_tools(): ...
def test_merge_deny_rule_only_when_a_person_merges(): ...
def test_shims_are_executable_and_call_the_guard(): ...            # mode 755 in the manifest
def test_pre_tool_shim_blocks_when_uv_is_missing(tmp_path): ...     # PATH empty → exit 2, stderr has the install hint
def test_stop_shim_does_not_block_when_uv_is_missing(): ...
def test_settings_use_only_names_listed_in_the_facts_file(): ...
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review (Fable: section 07's "From roles to Claude Code settings" table, row by row), commit.** `git commit -m "Adapter: roles, settings, hook shims, role-split test"`

---

### Task 8: CI diff checks (R-TESTS, R-GEN, R-MIGR, R-GUARDS)

**Build:** Opus · **Review:** Opus (second pass)

**Files:**
- Create: `core/guard/ci.py`, `core/guard/tests/test_ci.py`

**Interfaces:**
- `python tools/guard/ci.py --base <ref> [--pr-body FILE]` exits 1 with one `broken(...)` block per finding. Checks on the diff `base…HEAD`: new skip/xfail/only markers and deleted test files (R-TESTS); an edited test file must be named in the PR body's Tests section; generated files changed without their source (R-GEN, plus `tools/api.py --check`); a migration that exists on the base changed or deleted (R-MIGR); an owned file changed whose manifest hash wasn't updated, or whose manifest `decision` id isn't in the PR body (R-GUARDS, M and up).

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("change,rule", [
    (add_line("backend/modules/orders/place_order/tests/test_logic.py", "@pytest.mark.skip"), "R-TESTS"),
    (delete("frontend/src/features/place_order/logic.test.ts"), "R-TESTS"),
    (edit("frontend/src/shared/api/types.gen.ts"), "R-GEN"),
    (edit("backend/modules/accounts/migrations/0001_initial.py"), "R-MIGR"),
    (edit("Makefile"), "R-GUARDS"),
])
def test_ci_catches(change, rule, repo): ...
def test_edited_test_named_in_the_tests_section_passes(): ...
def test_owned_edit_with_accept_edit_and_decision_in_body_passes(): ...
def test_r_guards_hash_check_absent_at_low(): ...
def test_shallow_clone_without_the_base_fails_with_the_fix(): ...     # "fetch-depth: 0"
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement.** · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Guards: CI diff checks"`

---

### Task 9: Planted cases for hook rules, in the rendered repo

**Build:** Sonnet · **Review:** Opus

**Files:**
- Create: `packs/django-react/planted/{git_guard,merge_guard,deny_read,stop_check,test_integrity,dep_gate,role_split}.py.j2`
- Modify: `packs/django-react/templates/backend/tests/rules/harness.py` (`run_guard(tool_call: dict) -> Decision`)
- Test: `tests/adapter/test_hook_rules_planted.py`

- [ ] **Step 1: Write the failing test**

```python
@pytest.mark.sample
@pytest.mark.parametrize("rule", ["R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN", "R-MIGR", "R-DONE", "R-ASK", "R-DEPS", "R-ROLESPLIT"])
def test_hook_rule_planted_violation_is_caught(rule): assert run_planted("full-high", rule).passed
def test_guard_tests_run_inside_the_rendered_repo(): ...     # `make verify` runs tools/guard/tests
def test_hook_budget(): ...                                   # 50 pre-tool-use calls, median under 1 s through the shim
```

- [ ] **Step 2: Run, expect FAIL.** · [ ] **Step 3: Implement** (R-GIT's planted cases include `git -C`, a worktree and a piped command, as section 05 asks). · [ ] **Step 4: Run, expect PASS.**
- [ ] **Step 5: Review, commit.** `git commit -m "Guards: planted cases for hook rules"`

---

## Self-review notes

- Section 07 items left to v0.1 by the spec: the box, the unattended loop and budgets, the async question route's scheduler side, the `unattended_builder` role. The async route's wording is in the `task` skill (plan 05).
- `deploy` wrapper: not built (SQ17).
