"""The secret-scan check in an app that already existed: no change writes down a key whose shape is known.

Each instance has `message` and `fix`. Only the lines a change adds are read, in
every file git would commit. What is found is named by its kind, and never printed. A made-up key that a test needs is
written in parts (`"AKIA" + "..."`), or named in a decision that quotes the owner.

It knows keys by their shape, a password inside an address, and a new `.env` that holds one. A password such as
`hunter2` in the code goes by. Written by Rekha; standard library only."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import added
import against_main
import checklib
from report import Violation

CAPABILITY = "secret-scan"
# The same list as the readiness score's (core/rekha/readiness/checks.py; a test compares them).
SECRETS = (
    ("a private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY(?: BLOCK)?-----")),
    ("a cloud access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("a cloud secret key", re.compile(r"(?i:secret_?access_?key)[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+]{40}"
                                      r"(?![A-Za-z0-9/+])")),
    ("a GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})")),
    ("a GitLab token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}")),
    ("a Slack token", re.compile(r"\b(?:xox[abposr]|xapp)-[A-Za-z0-9-]{10,}")),
    ("a Slack address that takes messages", re.compile(r"hooks\.slack\.com/services/T\w+/B\w+/\w{20,}")),
    ("a live payments key", re.compile(r"\b(?:[rs]k_live_[A-Za-z0-9]{20,}|whsec_[A-Za-z0-9+/]{24,})")),
    ("a Google API key", re.compile(r"\b(?:AIza[0-9A-Za-z_\-]{35}\b|GOCSPX-[A-Za-z0-9_\-]{20,})")),
    ("an AI provider key", re.compile(r"\b(?:sk-(?:ant-|proj-|svcacct-|admin-)[A-Za-z0-9_\-]{20,}"
                                      r"|sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20}|hf_[A-Za-z]{30,})")),
    ("a package registry token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b")),
    ("a mail service key", re.compile(r"\bSG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{32,}")),
    ("a shop or host token", re.compile(r"\b(?:shp(?:at|ca|pa|ss)_[a-f0-9]{32}|dop_v1_[a-f0-9]{64})\b")),
    # An address of another machine (its name has a dot) with a real password in it, not `${PASSWORD}` or `password`.
    ("an address with its password", re.compile(
        r"\b[a-z][a-z0-9+]*://[^\s:/@'\"]*:(?!(?i:pass|pw|secret|your|change|example|x{3}|\*))(?![^@\s]*[${<%{])[^\s@/'\"]{6,}"
        r"@(?!127\.|0\.0\.|10\.|192\.168\.|host\.docker|[^\s/:'\"]*\.(?:local|test|invalid|localhost|internal)\b|[^\s/:'\"]*example\.)"
        r"[\w-]+\.[\w.-]+")),
)  # fmt: skip


ENV_FILE = re.compile(r"(?:^|/)\.env(?:\.(?:local|prod|production|staging|live)|(?:\.\w+)*\.local)?$")
FILLED = re.compile(
    r"(?m)^\s*(?:export\s+)?\w*(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD|DATABASE_URL|DSN)\w*\s*=\s*[\"']?[^\s\"'#$<]{6,}"
)


def kind(line: str) -> str | None:
    found = [(name, m.group()) for name, pattern in SECRETS for m in pattern.finditer(line)]
    return next((name for name, value in found if "EXAMPLE" not in value.upper()), None)


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    change = against_main.of(root)
    new = [p for p, how in change.paths.items() if how == "A" and ENV_FILE.search(p) and not change.asked(p)]
    filled = [p for p in new if FILLED.search(added.text_of(change.now(p)) or "")]
    fix = "take it out of git (`git rm --cached`), list it in .gitignore, and replace the keys if they were pushed"
    return [
        Violation(i["rule"], path, None, "a file of settings with its keys filled in", fix)
        for i in instances
        for path in filled
    ] + [
        Violation(i["rule"], path, line, f"{i['message']}: what looks like {what}", i["fix"])
        for i in instances
        for path, how in change.paths.items()
        if how in "AM" and not change.asked(path)
        for line, text in added.lines(change, path)
        if (what := kind(text))
    ]


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, tuple[str | None, str | None]]:
    old, new = ("AKIA" + letter * 16 for letter in "QZ")
    return {f"{against_main.tag(instance, n)}.txt": (f"{old}\n", f"{old}\n{new}\n")}
