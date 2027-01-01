# Codex, Cursor and Gemini: what each does with a Rekha repo

Looked up and tried on 1 January 2027, in the cloud. These change every few months: look again before building on a line here. Sources are in `sources.md`; what the adapters do about it is in each `adapters/<tool>/README.md`.

## How it was tried

No sign-in to any of them is possible in the cloud. So the programs themselves ran, in a fresh repo written by `rekha render`, with a **scripted stand-in for the model**: it answered with the tool calls we chose. That shows what the program does with a call, and nothing about how well its model follows the pages.

| Program | How far it was tried |
|---|---|
| Codex 0.180.0 | Run, with the stand-in |
| Gemini CLI 0.74.1 | Run, with the stand-in |
| Grok Build 1.0.122, Cursor's terminal program | Run, with the stand-in |
| Cursor's desktop app and cloud agents | Not run: they need an account. The code that loads and runs hooks, from Cursor's own package (`@cursor/sdk` 1.7.0), ran on the repo |
| Antigravity (`agy`) | **Not run:** its site can't be reached from here. Built from its documentation |

## Before and after

The call in each row was made by the real program. "Went through" means it happened: the secret was printed, `main` on the test remote moved.

| | Codex | Gemini CLI | Grok Build | Cursor's hook code |
|---|---|---|---|---|
| **Before:** push to `main` | Went through | Went through | Went through | Let through |
| **Before:** print `.env` in the shell | Went through | Went through | Refused, by Claude Code's deny rules | Let through |
| **Before:** the pages | `AGENTS.md` | **None** | Both | Not seen |
| **After:** push to `main` | Refused | Refused | Refused | Refused |
| **After:** print `.env` in the shell | Refused | Refused | Refused | Refused |
| **After:** change the file that runs the guard | Refused | Refused | Refused | Refused |
| **After:** push a task branch, write a file | Went through | Went through | Went through | Let through |
| **After:** the pages | `AGENTS.md` | `AGENTS.md`, `docs/facts.md`, a module's own | Both | Not seen |

The guard's whole table (`tests/guard/test_guard.py`, 101 commands to refuse and 99 to let run) gives the same answers in the words of each program's usual tools, Antigravity's included (`tests/adapter/test_other_agents.py`). Cursor's hook code was given the table for real: no harmless command was refused, and the two it let through name a live server that only the test's own settings know.

**Found on the way:** Grok Build turns Claude Code's tool names into its own, except `Monitor`, so a push to `main` through its `monitor` tool went through. The matcher in `.claude/settings.json` now has both.

**Found by a fresh reviewer, in the real programs, and closed:**

| The way round | Why it worked |
|---|---|
| Grok Build's other sets of tools, which a person picks in `~/.grok/config.toml` (`agent_type = "cursor"` or `"codex"`, `file_toolset = "hashline"`) | They have other names (`StrReplace`, `Delete`, `apply_patch`, `grep_files`, `hashline_read`) and other fields |
| `.agents/skills/../guard/guard.py` | `.agents/skills` is a link, so `..` leads to `.claude`, and the guard read the path as it is written |
| A patch of 400 files with one forbidden change in it | The guard read its settings once for each file, took over 20 seconds, and the program stops waiting after 10 and goes on |
| `[compat.claude] hooks = false` in `~/.grok/config.toml` | It switches the guard off, and an agent could write it |
| A second field: `working_directory` for a command, or `target_file` beside `file_path` | The guard read only the first one it knew |

## What a call looks like

| Program | Event | Shell | Files | A no |
|---|---|---|---|---|
| Codex | `PreToolUse` | `Bash {command}` | `apply_patch {command: the patch}`, `view_image {path}` | Exit 2, the reason on stderr |
| Cursor's app | `preToolUse` | `Shell {command, cwd}` | `Read`, `Write`, `Delete` `{file_path}`, `Grep {file_path, glob}` | Exit 2; any other code lets it run |
| Grok Build | `PreToolUse` | `run_terminal_command {command}`, `monitor {command}` | `read_file {target_file}`, `search_replace`, `write {file_path}`, `grep {path, glob}` | Exit 2 |
| Gemini CLI | `BeforeTool` | `run_shell_command {command, dir_path}` | `read_file`, `write_file`, `replace {file_path}`, `grep_search {dir_path, include_pattern}`, `read_many_files {include}` | Exit 2 |
| Antigravity | `PreToolUse` | `toolCall.args.CommandLine` of `run_command` | `args.Path` of `read_file`, `write_file`, `edit_file` | Exit 0 and `{"decision": "deny", "reason": …}`; another exit code lets it run |

`calls_in` in the guard puts all of these into Claude Code's words, and the rest of the guard knows only those.

## Trust

Each program ignores a repo's hooks until the person trusts the folder, and a repo can't trust itself. Codex also wants the hook trusted, by its content: a changed `.codex/hooks.json` asks again. Gemini CLI's `--skip-trust` sounds like trust and is the opposite: it works on without the repo's settings (measured: the guard was never called, and no page was loaded).

So on a computer where nobody did this, the guard is silent. `make setup` and `make health` say what to do, and the floor stays: git's hooks, `make verify`, and branch protection.
