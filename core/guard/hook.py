#!/usr/bin/env python3
"""The hook entry the agent's shims call: `python tools/guard/hook.py <event>`, the tool call as JSON
on stdin. Events: pre-tool-use, post-tool-use, stop.

How it answers Claude Code (docs/research/claude-code-facts.md):
- pre-tool-use: exit 2 with the reason on stderr blocks the call; the `permissionDecision: "ask"`
  JSON on stdout with exit 0 asks the owner; exit 0 with nothing printed allows it. It fails closed:
  bad input, a missing or broken config, or a crashing rule all block.
- stop: exit 2 with the reason on stderr keeps the agent working; it never blocks because of its own
  failure (a broken Stop hook would trap the agent; pre-push and CI are the backstop).
- post-tool-use: never blocks.

Every run is logged to .rekha/logs/hooks.jsonl with its duration and decision, never the text.
"""

from __future__ import annotations

import json
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parent))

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

EVENTS = ("pre-tool-use", "post-tool-use", "stop")
MAX_INPUT = 2_000_000  # characters; a bigger tool call is refused, not parsed
FIX_REPORT = "Fix: tell the owner the guard failed (run make health); don't work around it"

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
    cwd = data.get("cwd")
    session = data.get("session_id")
    return ToolCall(
        tool=tool,
        input=tool_input,
        cwd=Path(cwd) if isinstance(cwd, str) and cwd else root,
        session=session if isinstance(session, str) and session else "unknown",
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
        cfg = load_config(root)
        return decide(call, cfg), tool, session
    except BadInput as e:
        fix = "Fix: retry the call; if it keeps failing, tell the owner (run make health)"
        return Decision("block", None, _blocked(str(e), fix)), tool, session
    except ConfigError as e:
        reason = f"{str(e).rstrip('.')}. Nothing runs until the guard can read its settings"
        return Decision("block", None, _blocked(reason)), tool, session
    except Exception as e:  # noqa: BLE001 - any crash fails closed
        return Decision("block", None, _blocked(f"the guard crashed ({type(e).__name__})", FIX_REPORT)), tool, session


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
        note = "R-DONE: the guard couldn't read its settings, so the Stop hook checked nothing (run make health)."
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
            print(decision.message, file=sys.stderr)
            return 2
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


def cli(argv: list[str]) -> int:
    event = argv[0] if argv else ""
    root = Path(__file__).resolve().parents[2]  # tools/guard/hook.py -> the repo
    try:
        raw = sys.stdin.buffer.read(MAX_INPUT * 4 + 1)
        text = raw.decode("utf-8", errors="replace")
    except (OSError, ValueError):
        text = ""
    return main(event, text, root)


if __name__ == "__main__":
    try:
        code = cli(sys.argv[1:])
    except BaseException:  # noqa: BLE001 - last line of defence: pre-tool-use fails closed
        code = 0 if sys.argv[1:2] in (["stop"], ["post-tool-use"]) else 2
        if code:
            print(
                "The guard crashed before it could decide, so the call is blocked. " + FIX_REPORT + ".", file=sys.stderr
            )
    sys.exit(code)
