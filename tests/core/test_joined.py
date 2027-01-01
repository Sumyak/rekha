"""Rekha's part in the app's own files: added once, kept apart, taken out as it went in."""

from __future__ import annotations

import json

import pytest

from rekha.joined import JoinError, holds, join, leave

PART = b"Read `docs/facts.md` first.\n"
SETTINGS = {
    "permissions": {"deny": ["Read(.env)"]},
    "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "guard"}]}]},
}


@pytest.mark.parametrize(
    "theirs", ["# Shop\n\nUse tabs.\n", "# Shop\n\nNo end of line", "a:\n\tb\n", "# Shop\r\n\r\nWindows.\r\n"]
)
@pytest.mark.parametrize("rel", ["AGENTS.md", "Makefile", ".husky/pre-push"])
def test_a_block_goes_in_once_and_comes_out(rel, theirs):
    once = join(rel, theirs.encode(), PART)
    assert once.startswith(theirs.rstrip("\r\n").encode())
    assert join(rel, once, PART) == once
    assert holds(rel, once, PART)
    assert leave(rel, once, PART) == (theirs.rstrip("\r\n") + ("\r\n" if "\r\n" in theirs else "\n")).encode()


def test_a_newer_part_takes_the_older_ones_place():
    once = join("AGENTS.md", b"# Shop\n", PART) + b"\nMore of theirs.\n"
    twice = join("AGENTS.md", once, b"Something else.\n").decode()
    assert "facts.md" not in twice and "Something else." in twice
    assert twice.endswith("\nMore of theirs.\n") and twice.startswith("# Shop\n")
    assert not holds("AGENTS.md", once, b"Something else.\n")


def test_half_a_block_is_refused():
    with pytest.raises(JoinError, match="Fix:"):
        join("AGENTS.md", b"<!-- rekha:start -->\nhalf\n", PART)


def test_a_file_that_was_not_there_goes_away_again():
    made = join(".husky/pre-push", None, b"ask\n")
    assert made.startswith(b"#!/bin/sh\n")
    assert leave(".husky/pre-push", made, b"ask\n") is None


def test_json_gets_what_it_lacks_and_keeps_what_it_has():
    theirs = {
        "model": "opus",
        "permissions": {"allow": ["Bash(ls)"], "deny": ["Read(.env)", "WebFetch"]},
        "hooks": {"PreToolUse": [{"matcher": "Write", "hooks": []}], "Stop": []},
    }
    part = json.dumps(SETTINGS).encode()
    text = json.dumps(theirs, indent=4).encode() + b"\n"
    once = join(".claude/settings.json", text, part)
    got = json.loads(once)
    assert got["permissions"] == theirs["permissions"]
    assert got["hooks"]["PreToolUse"] == theirs["hooks"]["PreToolUse"] + SETTINGS["hooks"]["PreToolUse"]
    assert list(got) == list(theirs) and b'\n    "model"' in once
    assert join(".claude/settings.json", once, part) == once
    assert json.loads(leave(".claude/settings.json", once, part) or b"")["hooks"]["Stop"] == []


def test_an_older_hook_of_rekhas_makes_way_and_the_apps_stays():
    def hooks(matcher, *commands):
        return {"hooks": {"PreToolUse": [{"matcher": matcher, "hooks": [{"command": c} for c in commands]}]}}

    guard = 'python3 "x/.claude/guard/guard"'
    part = json.dumps(hooks("Bash|Read", guard)).encode()
    old = join("s.json", json.dumps(hooks("Bash", guard, "ours")).encode(), part)
    assert json.loads(old)["hooks"]["PreToolUse"] == [
        *hooks("Bash", "ours")["hooks"]["PreToolUse"],
        *hooks("Bash|Read", guard)["hooks"]["PreToolUse"],
    ]
    assert join("s.json", old, part) == old


def test_each_line_keeps_its_own_end_and_a_doubled_key_is_refused():
    out = join("AGENTS.md", b"one\r\ntwo\nthree\n", PART)
    assert out.startswith(b"one\r\ntwo\nthree\n\n<!--") and out.count(b"\r\n") == 1
    assert b"\n" not in join("a.json", b'{\r\n  "a": 1\r\n}\r\n', b'{"b": 2}').replace(b"\r\n", b"")
    with pytest.raises(JoinError, match="has `a` twice"):
        join("a.json", b'{"a": {"x": 1}, "a": {}}', b'{"b": 2}')


def test_json_that_holds_all_of_it_is_not_touched():
    text = json.dumps(SETTINGS).encode()  # on one line: not written in another shape either
    assert join(".claude/settings.json", text, text) == text


def test_json_that_is_only_rekhas_goes_away():
    made = join(".claude/settings.json", None, json.dumps(SETTINGS).encode())
    assert leave(".claude/settings.json", made, json.dumps(SETTINGS).encode()) is None


@pytest.mark.parametrize("text", [b"// a comment\n{}", b"[]", b'{"hooks": []}', b"\xff{}"])
def test_json_it_cannot_add_to_is_refused(text):
    with pytest.raises(JoinError, match="Fix:"):
        join(".claude/settings.json", text, json.dumps(SETTINGS).encode())
