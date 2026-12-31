# Claude Code facts the guards depend on (SQ22)

Checked against the official Claude Code docs on 2026-12-14. One fact per line, with its page. Where a fact
differs from the spec, the docs win; the differences are listed at the end for the owner. Pages:

- H = https://code.claude.com/docs/en/hooks.md (hooks reference)
- P = https://code.claude.com/docs/en/permissions.md (permissions)
- S = https://code.claude.com/docs/en/skills.md (skills)
- M = https://code.claude.com/docs/en/plugins/manifest-reference.md (plugin manifest)

## Hook configuration

| # | Fact | Page |
|---|---|---|
| F1 | Settings shape: `hooks.<Event>[] = {matcher, hooks: [{type: "command", command, args?, timeout?, if?, onFailure?, ...}]}`. | H |
| F2 | `matcher`: `"*"`, `""` or omitted match all; only letters, digits, `_`, `-`, spaces, `,` and `\|` = exact names (`Edit\|Write`); any other character = unanchored JavaScript regex. | H |
| F3 | `if` exists: one permission rule (`"Bash(git *)"`, `"Edit(*.ts)"`), no `&&`/`\|\|`/lists; only on `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `PermissionRequest`, `PermissionDenied`, `PreSkillShellCommand`; on other events a hook with `if` doesn't run. | H |
| F4 | `if` is best-effort: "When Claude Code can't split the Bash input into subcommands, it runs your hook without applying the pattern ... use the permission system rather than a hook to enforce an allow or deny." | H |
| F5 | `onFailure` exists on `command`, `http` and `mcp_tool` hooks: `"continue"` or `"block"`; requires v2.1.295 or later. Without it, a failing hook lets the action through. | H |
| F6 | With `onFailure: "block"`, these count as failure: can't start (script or executable missing), exit code other than 0 or 2 (even with JSON that allows), timeout, invalid JSON output. A failure then does what exit 2 does on that event; a `PreToolUse` failure blocks the tool call. | H |
| F7 | `onFailure` "has no effect" on `Stop`, `SubagentStop`, `TaskCompleted` and `TeammateIdle` hooks, nor on `async` hooks. | H |
| F8 | Default timeout of a `command` hook: 600 s; set per hook with `timeout` (seconds). A timed-out hook is cancelled and its output discarded; on `PreToolUse` it doesn't block unless `onFailure: "block"`. | H |
| F9 | Exec form: when `args` is set, `command` is spawned directly with `args` (no shell); path placeholders are substituted as plain strings. Shell form (no `args`) runs `sh -c` on macOS/Linux. The docs recommend `args` whenever a path placeholder is used. | H |
| F10 | `${CLAUDE_PROJECT_DIR}` = the directory the session started in (the worktree with `--worktree`). `${CLAUDE_PLUGIN_ROOT}` = a plugin's install directory, for hooks a plugin bundles in `hooks/hooks.json`; it changes on plugin updates. Neither is in the environment of commands Claude runs with the Bash tool. | H, M |
| F11 | A plugin's hook commands get `CLAUDE_PLUGIN_ROOT`, `CLAUDE_PLUGIN_DATA` and `CLAUDE_PROJECT_DIR` in their environment. (For project hooks the docs show only the `${CLAUDE_PROJECT_DIR}` placeholder, so the guard doesn't rely on the variable.) | M |
| F12 | Handlers run "in the current directory with Claude Code's environment"; the input's `cwd` is the worktree root after Claude enters a worktree, and the new directory after Claude runs `cd`. | H |
| F13 | Command hooks run with the user's full permissions and unsandboxed. In `-p` (headless) runs the folder is treated as trusted, so a repo's committed `.claude/settings.json` hooks run. | H |

### Where a repo's hooks run (checked 31 Dec 2026)

Pages: J = https://code.claude.com/docs/en/claude-projects.md, E = https://code.claude.com/docs/en/cloud-environments.md, T = https://code.claude.com/docs/en/settings.md

| # | Fact | Page |
|---|---|---|
| F55 | A cloud thread of a project loads each repository's `CLAUDE.md`, skills, agents and commands, and none of its `.claude/settings.json` hooks, permission rules or `env`, however many repositories there are. | J |
| F56 | A cloud session of one repository runs its hooks and its `deny` and `ask` rules. One with several repositories, or with one added later, doesn't. | T, E |
| F57 | A cloud session has Node 22 as its default and 24 in `/opt/node24/bin`, Docker installed and not running, and Chrome at `CHROME_PATH`; `CLAUDE_CODE_REMOTE` is `true`. Seen too: Playwright's own download address is refused by a session's network. | E |
| F58 | Seen on 2.1.358, against F13: `claude -p` in a folder nobody trusted ignores the hooks in its settings and says so. | — |
| F59 | Seen in a project's cloud thread: a subagent can't start another one, so a test agent there has no reviewer of its own. The thread itself can start one. | — |

## Hook input

| # | Fact | Page |
|---|---|---|
| F14 | Common input fields: `session_id`, `transcript_path`, `cwd`, `permission_mode`, `hook_event_name` (plus `prompt_id`, `effort`, `agent_id`, `agent_type` when relevant). `PreToolUse` adds `tool_name`, `tool_input`, `tool_use_id`. | H |
| F15 | `tool_input` fields: Bash `command`, `description`, `timeout`, `run_in_background`; Write `file_path`, `content`; Edit `file_path`, `old_string`, `new_string`, `replace_all`; Read `file_path`, `offset`, `limit`; Glob `pattern`, `path`; Grep `pattern`, `path`, `glob`, `output_mode`, `-i`, `multiline`. NotebookEdit's path field is `notebook_path` (P, "Match by input parameter"). | H, P |
| F16 | `PostToolUse` input carries `tool_input` and `tool_response`. | H |
| F17 | `Stop` input adds `stop_hook_active` ("true when Claude Code is already continuing as a result of a stop hook") and `last_assistant_message`. Measured on 2.1.337 with a hook that only logs its input: the field holds the text of the last message only, not the text said before a tool call; a subagent's end is a separate `SubagentStop` event, which a `Stop` hook doesn't get; and after a Stop hook's `additionalContext` the next `Stop` has `stop_hook_active` true. | H |

## Hook output and exit codes

| # | Fact | Page |
|---|---|---|
| F18 | Exit 0 = success (JSON on stdout is applied); exit 2 = blocking error; any other exit = non-blocking error (the action goes ahead) unless `onFailure: "block"`. | H |
| F19 | Exit 2 per event: `PreToolUse` blocks the tool call and Claude sees stderr as the reason; `PostToolUse` can't block (stderr shown to Claude, the tool already ran); `Stop` prevents stopping and Claude gets stderr as the reason to continue. | H |
| F20 | "Claude never sees stderr from a hook that exits 0." | H |
| F21 | JSON on stdout counts only when stdout is one JSON object and nothing else (whitespace aside). | H |
| F22 | `PreToolUse` JSON: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow\|deny\|ask\|defer", "permissionDecisionReason": "..."}}`; `ask` prompts the user (the reason is shown in the prompt); `deny` shows the reason to Claude. Across hooks: deny > defer > ask > allow. | H |
| F23 | A hook's decision doesn't bypass permission rules: deny and ask rules are still evaluated; an exit-2 block applies even when an allow rule matches. | P |
| F24 | `Stop` JSON: `{"decision": "block", "reason": "..."}` keeps Claude working; `hookSpecificOutput.additionalContext` also continues the conversation ("Claude keeps working and receives your text"). | H |
| F25 | Stop cap: "after stop hooks have continued the turn eight times in a row, Claude Code overrides the next block and ends the turn. The count of consecutive continuations resets each time Claude calls a tool." Raised with `CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`. | H |
| F26 | Common JSON fields: `continue` (false ends the turn), `stopReason`, `systemMessage` (a warning shown to the user). | H |

## Permission rules

| # | Fact | Page |
|---|---|---|
| F27 | Rules are evaluated deny, then ask, then allow; the first match wins; an allow can't carve an exception out of a deny. | P |
| F28 | Bash rules: `*` anywhere; `Bash(ls *)` also matches bare `ls`; `:*` at the end equals ` *`. Compound commands are split on `&&`, `\|\|`, `;`, `\|`, `\|&`, `&`, newlines; deny and ask rules apply to any subcommand, including subshells and `$()`. | P |
| F29 | Before matching, Claude Code strips `timeout`, `time`, `nice`, `nohup`, `stdbuf`, `command`, `builtin`, `noglob`, leading `VAR=value` (any, for deny/ask) and `xargs` with no flags. It doesn't strip runners such as `npx`, `docker exec`, `devbox run`. | P |
| F30 | Bash and PowerShell rules aren't a security boundary: `Bash(git push *)` doesn't stop `git -C . push` or `git -c x=y push`; `Bash(rm *)` doesn't stop `bash -c 'rm ...'`. | P |
| F31 | Read/Edit rules use gitignore patterns: `//abs`, `~/home`, `/path` relative to the settings source (for project and local settings, the primary working directory: F41), `path` or `./path` relative to the current directory; a bare name such as `Read(.env)` matches at any depth. | P |
| F32 | Read deny rules are applied best-effort to Grep and Glob (to the directory their `path` resolves to); a symlink to a denied file is denied. `Grep(...)`/`Glob(...)` path rules don't match: write `Read(...)`. | P |
| F33 | `permissions` keys used: `allow`, `ask`, `deny` (plus `additionalDirectories`, `defaultMode`). | P |

## Skills

| # | Fact | Page |
|---|---|---|
| F34 | `disable-model-invocation: true` stops Claude loading a skill by itself; it runs only by `/name`. | S |
| F35 | `${CLAUDE_PLUGIN_ROOT}` is substituted in plugin skill text and in `allowed-tools` Bash rules, not in the Bash tool's environment. | S, M |
| F36 | A `Read` deny rule also blocks Edit and Write on the path, but "NotebookEdit isn't covered, so add an `Edit` deny rule for paths no tool may change." `Edit(...)` rules also cover Write, NotebookEdit and MultiEdit. (Plan 04 T7: render `Edit(...)` deny rules for the secrets list, not only `Read(...)`.) | P |
| F37 | Re-checked 14 Dec 2026 (04 review): `permissionDecision` is `allow`, `deny`, `ask` or `defer` (`defer` needs `-p`); matcher syntax, `onFailure` (v2.1.295+), `${CLAUDE_PROJECT_DIR}`, `stop_hook_active`, Stop `decision: block` and the 8-continuation cap (`CLAUDE_CODE_STOP_HOOK_BLOCK_CAP`) all read as in F2, F5, F10, F17, F24 and F25. A hook's `allow` doesn't skip deny or ask rules. NotebookEdit's input field is `notebook_path` (P); H doesn't list its input table. | H, P |

## Tools and settings the adapter writes (plan 04 T7)

Checked 14 Dec 2026 against H, P, T = https://code.claude.com/docs/en/tools-reference.md and R = https://code.claude.com/docs/en/settings-reference.md.

| # | Fact | Page |
|---|---|---|
| F38 | Built-in tools that run a command or touch a file: `Bash`, `Monitor` ("runs a command in the background"; "it uses the same permission rules as Bash"), `PowerShell` (PreToolUse hooks get "the tool's command string in `tool_input.command`, with the same fields as the Bash tool"), `Read`, `Edit`, `Write`, `NotebookEdit`, `Grep`, `Glob` (T; Grep and Glob are "absent by default on macOS, Linux, and WSL"), and `MultiEdit`, which only P names ("legacy MultiEdit"). A hook with a `Bash` matcher also runs on Monitor's shell commands (v2.1.314 or later); the guard's matcher names `Monitor` too, for older versions, and checks its command as a Bash command. | T, P, H |
| F39 | Exec form: `"command": "${CLAUDE_PROJECT_DIR}/.claude/hooks/check-style.sh", "args": []` is H's own project-script example; "Prefer exec form for any hook that references a path placeholder. In shell form, wrap each placeholder in double quotes." An absolute path with spaces is one valid `command` in exec form. | H |
| F40 | `Stop` has no matcher support: "If you add a `matcher` field to an event without matcher support, it is silently ignored." | H |
| F41 | A `/path` rule in project settings anchors at the primary working directory, so `Edit(/**)` is the project folder. A bare `Read` or `Edit` allow rule approves the tool outside the working directories too; an `Edit(*)` allow rule isn't a reliable way to keep it inside them. A bare file name follows gitignore and matches at any depth (`Read(.env)` and `Read(**/.env)` are the same rule), but only under a folder the rule anchors at: the current folder and, from v2.1.325, the folder the session started in. `Read(//**/.env)` is "any `.env` anywhere on the filesystem". | P |
| F42 | `Write(path)`, `Grep(path)` and `Glob(path)` rules are accepted but never matched: write `Edit(path)` or `Read(path)`. `Edit` rules cover every built-in tool that edits files. | P |
| F43 | Read and Edit deny rules also reach Bash commands Claude Code can analyse (`cat`, `head`, `tail`, `sed`, `tee`, redirections), best-effort; a script that opens files itself isn't covered. | P |
| F44 | `Bash(ls *)` matches `ls` and `ls -la` but not `lsof`; `Bash(ls*)` matches `lsof` too. | P |
| F45 | A hook's `timeout` is in seconds (default 600 for `command` hooks). | H |
| F46 | `PreSkillShellCommand` fires before a skill's injected shell command runs (`!` lines in a skill or command file); `PreToolUse` doesn't fire for these. Matcher values `Bash` and `PowerShell`; input adds `tool_name`, `tool_input.command`, `tool_use_id`, `command_name`, `command_source`, `invoked_by`. Exit 2, `permissionDecision: "deny"` or `decision: "block"` stops the command; `ask` and `defer` also stop it (there is no prompt). | H |
| F47 | Settings precedence for single values: managed, command line, local (`.claude/settings.local.json`), project, user. `disableAllHooks: true` in any settings file that isn't managed (user, project, local, or `--settings`) turns off user, project, local and plugin hooks; the rendered project file doesn't set the key, so nothing in it outranks a `true` elsewhere. Permission rules merge across every level and a deny anywhere wins, so local settings can't remove a project deny. | P, H |
| F48 | Hooks and other `.claude/settings.json` keys load from the starting folder's `.claude/` with no parent-folder fallback; `.claude/settings.local.json` loads from the git repository root. A session started in `backend/` gets neither the project's hooks nor its deny rules. | P |
| F49 | Protected paths: Claude Code itself prompts before an Edit or Write under `.claude/` (except its worktrees, plans and memory folders), `.git`, `.vscode`, `.idea`, `.husky` and `.devcontainer`, in the default and acceptEdits modes; "`permissions.allow` rules in settings files do not pre-approve protected-path writes". In auto mode the classifier decides, in dontAsk they are denied, and in bypassPermissions they are allowed. For Bash, the targets of output redirects (`> file`) and of `tee` (v2.1.269 or later) are checked against protected paths too; a command that writes the file another way (`cp`, `sed -i`, a script) is not. | P |
| F50 | `permissions.disableBypassPermissionsMode: "disable"` works from any settings file (scope "Any file"; `"disable"` is its only value) and "takes precedence over `--dangerously-skip-permissions`". In bypassPermissions mode deny rules and explicit ask rules still apply. `defaultMode` `auto` and `bypassPermissions` take no effect from project or local settings. The adapter writes `disableBypassPermissionsMode` at High only (R035). | R, P |
| F51 | Sandbox keys exist (`sandbox.enabled`, `failIfUnavailable`, `allowUnsandboxedCommands`, `autoAllowBashIfSandboxed`, `excludedCommands`) and work from any settings file. Sandboxing "applies to Bash, PowerShell, and Monitor tool commands and their child processes" (so not to the file tools), "and it isn't a security boundary". Rechecked 15 Dec 2026: also `sandbox.network.allowedDomains`, `sandbox.network.deniedDomains`, `sandbox.filesystem.allowWrite`, `denyWrite`, `allowRead`, `denyRead` (any file) and `sandbox.network.strictAllowlist` (user or managed settings only); off by default and `failIfUnavailable` false by default; `/sandbox` saves its choice in `.claude/settings.local.json`; Linux and WSL2 need `bubblewrap` and `socat`. The adapter sets none of these, at any level (R036: the project turns it on; `tools/guard/README.md` says how). | R, P |
| F52 | Checked 16 Dec 2026 (plan 08 T11). `autoMemoryEnabled` (Boolean, default `true`, scope "Any file") turns auto memory off: "When `false`, Claude doesn't read from or write to the auto memory directory." M says to turn it off for one project, add `"autoMemoryEnabled": false` to the project settings file; the `/memory` toggle writes the key to the user's `~/.claude/settings.json`, which a project's value outranks (F47), and `.claude/settings.local.json` outranks the project's. `CLAUDE_CODE_DISABLE_AUTO_MEMORY` "takes precedence over this key for one session, in either direction". Auto memory "is machine-local", kept in `~/.claude/projects/<project>/memory/` and shared by every worktree of the repo; with it off, a subagent's `memory` field has no effect. The adapter writes `"autoMemoryEnabled": false` at every level (R045). | R, M = https://code.claude.com/docs/en/memory.md |

## What the guards do with these facts

- `hook.py pre-tool-use` blocks with exit 2 and the message on stderr (F19), asks with the `permissionDecision: "ask"` JSON and exit 0 (F22), and prints nothing to allow (F18). Its own crashes, bad input and a missing config also exit 2, so it fails closed even where `onFailure` is unset or Claude Code is older than v2.1.295 (F5).
- `hook.py stop` blocks with `{"decision": "block", "reason": ...}` on stdout and exit 0 (F24; exit 2 also works by F19, but a failing check's own stderr can look like a missing-script message, so the guard doesn't use it), never blocks because of its own failure (F7), and counts its own blocks per session (3), because Claude Code's cap of 8 resets whenever Claude calls a tool and so doesn't end a fix-and-retry loop (F25).
- A Stop hook can't allow and talk to Claude at once (F20). On a timeout it continues the turn once with `additionalContext` asking the agent to run `make verify-fast` itself (F24), then lets the agent stop.
- Hooks read the folder from the input's `cwd` (F12), not from their own working directory; the repo root comes from the script's own location.
- The shims (plan 04 T7) use exec form with `${CLAUDE_PROJECT_DIR}` (F9, F10), `onFailure: "block"` on `PreToolUse` and `PreSkillShellCommand` (F5), explicit timeouts (F8), and no `if` filter on guard hooks (F4). They run the guard with uv from `/`, with no project, no network and no Python download, and with the repo's folders taken off `PATH` and Python's environment variables cleared, so nothing in the repo (a `.venv`, a `.pth` file, a `python` shim) runs inside the hook. The `PreToolUse` shim turns any exit other than 0 or 2 into a block with a fix; the `PostToolUse` and `Stop` shims always exit 0, so a broken guard never traps the agent (F7, F19).
- `PreSkillShellCommand` (F46) runs the same pre-tool-use check, so a skill's injected command meets the same rules as a Bash call.
- `.claude/settings.json` (plan 04 T7): `PreToolUse` matches every tool in F38; a Monitor command is checked as Bash and a PowerShell command is blocked, since the guard reads only POSIX shell. `Stop` has no matcher (F40). The builder's allow list scopes edits with `Edit(/**)` and has no bare `Read` (F41). Secrets get `Read(...)` and `Edit(...)` deny rules (F36), and a bare name like `.env*` also as `//**/.env*`, so it holds outside the session's folder too (F41); no `Write`, `Grep` or `Glob` path rules (F42). Timeouts: PreToolUse 15 s (the guard's own deadline is 10 s), PostToolUse 5 s, Stop 90 s (the check's cap is 60 s) (F45).

## Differences from the spec (for the owner, SQ22)

1. **Stop's timeout note.** Section 05: "On timeout it tells the agent to run `make verify-fast`, instead of blocking forever." A Stop hook can't let the agent stop and tell it something in the same answer (F20). Built: the hook continues the turn once with the note (F24), then allows the stop. Recommendation: keep.
2. **The 8-block override** (section 05) is real but counts consecutive continuations and resets each time Claude calls a tool (F25), so it doesn't bound a loop where the agent edits between tries. The guard's own counter (3) is what bounds it. No spec change needed; worth a sentence in section 05.
3. **`onFailure: "block"`** needs Claude Code v2.1.295 or later (F5). Recommendation: the guard's own exit codes fail closed anyway; `health` should report an older Claude Code.
4. **The `if` filter** exists (F3) but runs the hook anyway when the command can't be split (F4); the guard hooks don't use it.
5. **`${CLAUDE_PLUGIN_ROOT}`** applies only to hooks a plugin ships (F10). The hooks Rekha writes into a repo are project hooks and use `${CLAUDE_PROJECT_DIR}`.
6. **Where a session starts matters** (F48): started in a subfolder, Claude Code loads none of the project's hooks or deny rules. Recommendation: `make agent` starts at the repo or worktree root (it does), and `health` (plan 06) warns about sessions in the hook log whose `cwd` was never the root.
7. **One line in a settings file turns every hook off** (F47): an agent that writes `.claude/settings.local.json` (git-ignored, so no PR or CI check ever sees it) can set `disableAllHooks`. From Medium up an edit under `.claude/` asks the owner (R-GUARDS). At Low the guard doesn't ask; Claude Code's own protected-path prompt (F49) covers an Edit or Write there (and a Bash redirect or `tee`) in the default and acceptEdits modes, but not a Bash command that writes the file another way (`cp`, `sed -i`, a script), and not bypass mode. Deny rules still hold at every level. Recommendation (04-final review): ask for `.claude/settings*.json` at every level. Decided (R034): edits to the guard's own files and the agent's permission settings are a click at every level (Low: `tools/guard/**`, `.claude/settings*.json`, `.claude/hooks/**`, `.rekha/**`), through both the settings' ask rules and the hook, which asks for a Bash command that writes one too.
8. **Bypass mode and the sandbox** (F50, F51): the adapter sets neither `disableBypassPermissionsMode` nor any sandbox key. Recommendation (04-final review): set `disableBypassPermissionsMode` at High; leave the sandbox keys to the box work in v0.1. Decided: bypass mode off at High only (R035); no sandbox key at any level, the project turns it on (R036).

## GitHub facts the wrappers use (plan 04 T6)

Checked 14 Dec 2026 against [the repository rules API](https://docs.github.com/en/rest/repos/rules) (R); 15 Dec 2026 against [branch protection](https://docs.github.com/en/rest/branches/branch-protection) (B), [the CODEOWNERS errors endpoint](https://docs.github.com/en/rest/repos/repos#list-codeowners-errors) (C) and the API itself (A).

| # | Fact | Source |
|---|---|---|
| G1 | A ruleset's `bypass_actors` items are `{actor_id, actor_type, bypass_mode}`; `actor_id` is required for `Integration`, `RepositoryRole`, `Team` and `User`. | R |
| G2 | Rule types include `update`, `non_fast_forward`, `pull_request` (`parameters.required_approving_review_count`) and `required_status_checks` (`parameters.required_status_checks[].context`); `update` needs `parameters.update_allows_fetch_and_merge`. | R |
| G3 | Not confirmed by the docs: that `actor_id` 5 is the repository admin role (and 4 the write role, which R055's ruleset lets through on pull requests when an agent merges), and that "Get rules for a branch" returns each rule's `ruleset_id`. `protect.py` uses 5 (widely used, unverified) and falls back to listing the rulesets when `ruleset_id` is absent. A `--check` that reads `off` for `owner-only-updates` on a correctly set repo points here first. | — |
| G4 | The GitHub Actions app's id is 15368 (`gh api apps/github-actions` answers `{"id": 15368, "slug": "github-actions"}`, 15 Dec 2026). `protect.py` pins each required check to it. | A |
| G5 | `GET /repos/{owner}/{repo}/codeowners/errors` lists the errors GitHub finds in CODEOWNERS (`errors[]`: `line`, `column`, `kind`, `message`, `path`, sometimes `source` and `suggestion`); it answers 404 when the repo has no CODEOWNERS file. `protect.py --check` reports them (`codeowners-valid`). | C |
| G6 | Branch protection's `required_status_checks` takes `checks: [{context, app_id}]` (`contexts`, names only, is closing down); a missing `app_id` means the most recent app to set the check. In a ruleset the same pin is `required_status_checks[].integration_id`. Rechecked 15 Dec 2026 (04b review): B marks `contexts` as required in the PUT body, while a widely used client library sends `checks` alone and notes that the API uses `checks` when both are sent; GET's schema lists `checks[].app_id` (integer or null). Still not tried on a live repo: that a PUT with `checks` and no `contexts` is accepted, and that GET returns the pinned `app_id`. If the PUT is refused, `protect.py --apply` reports that call as failed and exits 1. | B |
| G7 | A bypass actor's `bypass_mode` is `always` (the default), `pull_request` ("an actor can only bypass rules on pull requests"; branch rulesets only, not for `DeployKey`) or `exempt` (the rules don't run for that actor). "Get a repository ruleset" returns `bypass_actors` only to a caller with write access to the ruleset. Rechecked 15 Dec 2026 for R055: `protect.py` makes every bypass `pull_request`, and `--check` reads a missing list as `unknown`. What a `pull_request` bypass does on an `update` rule in practice is the live check's to record (`docs/research/admin-bypass-live-check.md`). | R |
