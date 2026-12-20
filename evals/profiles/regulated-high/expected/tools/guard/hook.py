#!/usr/bin/env python3
"""The hook entry the agent's shims call: `python tools/guard/hook.py <event>`, the tool call as JSON
on stdin. Events: pre-tool-use, post-tool-use, stop.

How it answers Claude Code (docs/research/claude-code-facts.md):
- pre-tool-use: exit 2 with the reason on stderr blocks the call; the `permissionDecision: "ask"`
  JSON on stdout with exit 0 asks the owner; exit 0 with nothing printed allows it. It fails closed:
  bad input, a missing or broken config, a crashing rule, a guard file that won't import, and a
  check that runs past DEADLINE_S all block (a hook Claude Code has to cancel lets the call through).
- stop: `{"decision": "block", "reason": ...}` on stdout with exit 0 keeps the agent working. Not
  exit 2: Claude Code takes a Stop hook's exit 2 for a missing script, and lets the agent stop, when
  stderr holds "No such file" or "can't open", and a failing check's output often does. It never
  blocks because of its own failure (a broken Stop hook would trap the agent; pre-push and CI are
  the backstop).
- post-tool-use: never blocks.

A Monitor call with a command is checked as a Bash call (it runs a shell command under Bash's rules);
a PowerShell call is blocked, since the guard reads only POSIX shell (facts F38).

Every run is logged to .rekha/logs/hooks.jsonl with its duration and decision, never the text.
"""

from __future__ import annotations

import json
import signal
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import FrameType
from typing import Any

EVENTS = ("pre-tool-use", "post-tool-use", "stop")
MAX_INPUT = 2_000_000  # characters; a bigger tool call is refused, not parsed
# Seconds a pre-tool-use check may take before the guard blocks the call itself. The shim's `timeout`
# in .claude/settings.json must be longer than this, so Claude Code never cancels the hook first.
DEADLINE_S = 10.0
FIX_REPORT = "Fix: tell the owner the guard failed and paste them this message; don't work around it"
CRASHED = "The guard crashed before it could decide, so the call is blocked. " + FIX_REPORT + "."

try:
    if __name__ == "__main__" and not __package__:
        # Run as a file: load `guard` from this very folder, by location. Nothing is added to sys.path,
        # so no file next to the guard can stand in for a standard module, and no installed package
        # that happens to be called `guard` can stand in for this one.
        import importlib.util

        _HERE = Path(__file__).resolve().parent
        if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
            sys.path.pop(0)
        _SPEC = importlib.util.spec_from_file_location(
            "guard", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
        )
        if _SPEC is None or _SPEC.loader is None:
            raise ImportError("the guard package can't be loaded")
        _GUARD = importlib.util.module_from_spec(_SPEC)
        sys.modules["guard"] = _GUARD
        _SPEC.loader.exec_module(_GUARD)

    from guard import log, paths, post_tool  # noqa: E402
    from guard.config import Config, ConfigError, load_config  # noqa: E402
    from guard.model import ALLOW, Decision, ToolCall  # noqa: E402
    from guard.rules import (  # noqa: E402
        ask_gate,
        deny_read,
        dep_gate,
        git_guard,
        merge_guard,
        path_rules,
        stop_check,
        test_integrity,
    )
except BaseException:  # a guard file that won't import (half-written, damaged): fail closed
    if __name__ != "__main__":
        raise
    if sys.argv[1:2] in (["stop"], ["post-tool-use"]):
        sys.exit(0)
    print(CRASHED, file=sys.stderr)
    sys.exit(2)

Rule = Callable[[ToolCall, Config], Decision | None]

# The PreToolUse rules, in order. Each returns a Decision or None (nothing to say), and checks itself
# whether its rule is in force. The first block wins, then the first ask; otherwise the call is allowed.
RULES: list[Rule] = [
    deny_read.check,
    git_guard.check,
    merge_guard.check,
    path_rules.check,
    test_integrity.check,
    dep_gate.check,
    ask_gate.check,
]


class BadInput(Exception):
    pass


# Tools that run a POSIX shell command given in `tool_input.command`, checked as Bash calls.
SHELL_LIKE = frozenset({"Monitor"})
# Tools that run commands the guard can't read. They are blocked: a command nobody checked never runs.
UNREADABLE_SHELLS = {
    "PowerShell": "the guard reads only POSIX shell commands, so a PowerShell command can't be checked"
}
FIX_SHELL = "Fix: use the Bash tool for the same command"


def _blocked(reason: str, fix: str = "") -> str:
    text = f"The guard blocked this call: {reason.rstrip('.')}."
    return f"{text}\n{fix.rstrip('.')}." if fix else text


def text_field(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) and value else "unknown"


def parse_payload(stdin_text: str) -> dict[str, Any]:
    if len(stdin_text) > MAX_INPUT:
        raise BadInput(f"the tool call is larger than {MAX_INPUT:,} characters, so it isn't read")
    if not stdin_text.strip():
        raise BadInput("the hook got no input")
    try:
        data = json.loads(stdin_text)
    except (json.JSONDecodeError, RecursionError):
        raise BadInput("the hook's input isn't valid JSON") from None
    if not isinstance(data, dict):
        raise BadInput("the hook's input isn't a JSON object")
    return data


def to_call(data: dict[str, Any], root: Path) -> ToolCall:
    tool = data.get("tool_name")
    tool_input = data.get("tool_input")
    if not isinstance(tool, str) or not tool:
        raise BadInput("the hook's input has no tool_name")
    if not isinstance(tool_input, dict):
        raise BadInput("the hook's input has no tool_input object")
    if tool in SHELL_LIKE and "command" in tool_input:
        # Monitor runs a shell command in the background, under Bash's permission rules: the same checks.
        if not isinstance(tool_input["command"], str):
            raise BadInput(f"the {tool} call's command isn't text")
        tool = "Bash"
    cwd = data.get("cwd")
    session = data.get("session_id")
    transcript = data.get("transcript_path")
    return ToolCall(
        tool=tool,
        input=tool_input,
        cwd=Path(cwd) if isinstance(cwd, str) and cwd else root,
        session=session if isinstance(session, str) and session else "unknown",
        transcript=transcript if isinstance(transcript, str) else "",
    )


def decide(call: ToolCall, cfg: Config) -> Decision:
    """Run every rule. The first block wins, then the first ask. A crashing rule blocks."""
    first_ask: Decision | None = None
    for rule in RULES:
        try:
            decision = rule(call, cfg)
        except Exception as e:  # noqa: BLE001 - any crash fails closed
            name = getattr(rule, "__module__", "?").rsplit(".", 1)[-1]
            return Decision(
                "block",
                None,
                _blocked(
                    f"the guard rule {name} crashed ({type(e).__name__}), so the call is blocked to be safe", FIX_REPORT
                ),
            )
        if decision is None or decision.action == "allow":
            continue
        if decision.action == "block":
            return decision
        if decision.action == "ask" and first_ask is None:
            first_ask = decision
    return first_ask or ALLOW


def _pre_tool_use(stdin_text: str, root: Path) -> tuple[Decision, str, str]:
    tool, session = "unknown", "unknown"
    try:
        data = parse_payload(stdin_text)
        tool = text_field(data, "tool_name")
        call = to_call(data, root)
        session = call.session
        if call.tool in UNREADABLE_SHELLS:
            return Decision("block", None, _blocked(UNREADABLE_SHELLS[call.tool], FIX_SHELL)), tool, session
        cfg = load_config(root)
        return decide(call, cfg), tool, session
    except BadInput as e:
        fix = "Fix: retry the call; if it keeps failing, tell the owner and paste them this message"
        return Decision("block", None, _blocked(str(e), fix)), tool, session
    except ConfigError as e:
        reason = f"{str(e).rstrip('.')}. Nothing runs until the guard can read its settings"
        return Decision("block", None, _blocked(reason)), tool, session
    except Exception as e:  # noqa: BLE001 - any crash fails closed
        return Decision("block", None, _blocked(f"the guard crashed ({type(e).__name__})", FIX_REPORT)), tool, session


SKILL_ASK = (  # only the guard's own files ask (R034); everything else blocks with its own fix
    "A skill's own command can't wait for the owner's click, so it is stopped. Fix: tell the owner what it "
    "changes and why, then run the command yourself, where the owner can approve it with a click."
)


def _event_name(stdin_text: str) -> str:
    try:
        data = json.loads(stdin_text)
    except ValueError:
        return ""
    name = data.get("hook_event_name") if isinstance(data, dict) else None
    return name if isinstance(name, str) else ""


def _ask_json(message: str) -> str:
    return json.dumps(
        {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": message,
            }
        }
    )


def _stop(stdin_text: str, root: Path) -> tuple[Decision, str]:
    """The Stop hook (R-DONE). Any failure here lets the agent stop."""
    try:
        data = parse_payload(stdin_text)
    except BadInput:
        return ALLOW, "unknown"
    session = text_field(data, "session_id")
    try:
        cfg = load_config(root)
    except ConfigError:
        note = "R-DONE: the guard couldn't read its settings, so the Stop hook checked nothing."
        return Decision("allow", None, note), session
    return stop_check.run(data, cfg, root), session


def _post_tool_use(stdin_text: str, root: Path) -> tuple[str, str]:
    """The format hook. Never blocks; any failure is ignored."""
    try:
        data = parse_payload(stdin_text)
    except BadInput:
        return "unknown", "unknown"
    tool = text_field(data, "tool_name")
    session = text_field(data, "session_id")
    tool_input = data.get("tool_input")
    cwd = data.get("cwd")
    if tool in paths.WRITE_TOOLS and isinstance(tool_input, dict):
        raw = tool_input.get("file_path") or tool_input.get("notebook_path")
        if isinstance(raw, str) and raw:
            base = Path(cwd) if isinstance(cwd, str) and cwd else root
            post_tool.format_file(paths.lexical(raw, base), root)
    return tool, session


def main(event: str, stdin_text: str, root: Path) -> int:
    root = Path(root)
    started = time.monotonic()

    def ms() -> int:
        return int((time.monotonic() - started) * 1000)

    if event == "pre-tool-use":
        decision, tool, session = _pre_tool_use(stdin_text, root)
        log.record(root, hook=event, tool=tool, rule=decision.rule, decision=decision.action, ms=ms(), session=session)
        if decision.action == "block":
            print(decision.message, file=sys.stderr)
            return 2
        if decision.action == "ask":
            if _event_name(stdin_text) == "PreSkillShellCommand":  # no prompt there: say why it stopped
                print(f"{decision.message}\n{SKILL_ASK}", file=sys.stderr)
                return 2
            print(_ask_json(decision.message))
        return 0

    if event == "stop":
        try:
            decision, session = _stop(stdin_text, root)
        except Exception:  # noqa: BLE001 - a broken Stop hook must not trap the agent
            decision, session = ALLOW, "unknown"
        log.record(
            root, hook=event, tool="Stop", rule=decision.rule, decision=decision.action, ms=ms(), session=session
        )
        if decision.action == "block":
            print(json.dumps({"decision": "block", "reason": decision.message}))
            return 0
        out: dict[str, Any] = {}
        if decision.context:
            out["hookSpecificOutput"] = {"hookEventName": "Stop", "additionalContext": decision.context}
        if decision.message:
            out["systemMessage"] = decision.message
        if out:
            print(json.dumps(out))
        return 0

    if event == "post-tool-use":
        try:
            tool, session = _post_tool_use(stdin_text, root)
        except Exception:  # noqa: BLE001 - formatting never blocks
            tool, session = "unknown", "unknown"
        log.record(root, hook=event, tool=tool, rule=None, decision="allow", ms=ms(), session=session)
        return 0

    print(
        _blocked(
            f"unknown event {event!r} (one of {', '.join(EVENTS)})", "Fix: check the hook shims in .claude/hooks/"
        ),
        file=sys.stderr,
    )
    return 2


class _Deadline(BaseException):
    """The guard's own deadline passed. Not an Exception, so no rule's `except` swallows it."""


def _read_stdin() -> str:
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT * 4 + 1)
        return raw.decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


def run(event: str, stdin: str | Callable[[], str], root: Path, *, deadline_s: float = DEADLINE_S) -> int:
    """main(), with the guard's own deadline on pre-tool-use: reading the input and checking the call
    must finish within `deadline_s`, or the call is blocked."""

    def text() -> str:
        return stdin if isinstance(stdin, str) else stdin()

    if event != "pre-tool-use" or not hasattr(signal, "setitimer"):
        return main(event, text(), root)

    def stop(signum: int, frame: FrameType | None) -> None:
        raise _Deadline

    try:
        previous = signal.signal(signal.SIGALRM, stop)
    except ValueError:  # not the main thread: no alarm to set
        return main(event, text(), root)
    signal.setitimer(signal.ITIMER_REAL, deadline_s)
    try:
        return main(event, text(), root)
    except _Deadline:
        signal.setitimer(signal.ITIMER_REAL, 0)
        log.record(
            root, hook=event, tool="unknown", rule=None, decision="block", ms=int(deadline_s * 1000), session="unknown"
        )
        reason = f"the guard took longer than {deadline_s:g} s to check this call, so it is blocked to be safe"
        fix = "Fix: retry the call once; if it keeps happening, tell the owner and paste them this message"
        print(_blocked(reason, fix), file=sys.stderr)
        return 2
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def cli(argv: list[str]) -> int:
    event = argv[0] if argv else ""
    root = Path(__file__).resolve().parents[2]  # tools/guard/hook.py -> the repo
    return run(event, _read_stdin, root)


if __name__ == "__main__":
    try:
        code = cli(sys.argv[1:])
    except BaseException:  # noqa: BLE001 - last line of defence: pre-tool-use fails closed
        code = 0 if sys.argv[1:2] in (["stop"], ["post-tool-use"]) else 2
        if code:
            print(CRASHED, file=sys.stderr)
    sys.exit(code)
