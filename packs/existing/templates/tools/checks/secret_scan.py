"""The secret-scan check in an app that already existed: no change writes down a key whose shape is known.

Each [[instance]] in tools/checks/secret_scan.toml has `message` and `fix`. Only the lines a change adds are read, in
every file git would commit. What is found is named by its kind, and never printed. A made-up key that a test needs is
written in parts (`"AKIA" + "..."`), or named in a decision that quotes the owner.

It knows keys by their shape, so a password such as `hunter2` goes by. Written by Rekha; standard library only."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import added
import against_main
import checklib
from report import Violation

CAPABILITY = "secret-scan"
AGAINST_MAIN = True
# The same list as the readiness score's (core/rekha/readiness/checks.py; a test compares them).
SECRETS = (
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----")),
    ("a cloud access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("a Slack token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("a live payments key", re.compile(r"\b[rs]k_live_[A-Za-z0-9]{20,}")),
    ("a Google API key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b")),
    ("an AI provider key", re.compile(r"\bsk-(?:ant-|proj-)[A-Za-z0-9_\-]{20,}")),
)


def kind(line: str) -> str | None:
    found = [(name, m.group()) for name, pattern in SECRETS for m in pattern.finditer(line)]
    return next((name for name, value in found if "EXAMPLE" not in value.upper()), None)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    return [
        Violation(i["rule"], path, line, f"{i['message']}: what looks like {what}", i["fix"])
        for i in instances
        for path, how in change.paths.items()
        if how in "AM" and not change.asked(path)
        for line, text in added.lines(change, path)
        if (what := kind(text))
    ]


def targets(instance: dict[str, Any]) -> list[str]:
    return []


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    old, new = ("AKIA" + letter * 16 for letter in "QZ")
    return {f"{against_main.tag(instance, n)}.txt": (f"{old}\n", f"{old}\n{new}\n")}
