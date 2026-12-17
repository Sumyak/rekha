#!/usr/bin/env python3
"""The pr-shape check (section 08, R-PR): a pull request's body has every section the PR template asks
for, each with something written in it.

    tools/checks/pr_shape.py                  in the pull request workflow: the PR's own body
    tools/checks/pr_shape.py --body-file F    a body saved in a file, before `gh pr create --body-file F`
    tools/checks/run.py pr-shape F.pr.md      the same, as every other check runs

In the workflow the body is read from the event file ($GITHUB_EVENT_PATH), so text that anyone opening
a pull request writes never passes through a shell.

Each [[instance]] in tools/checks/pr_shape.toml has:
    sections     the headings the body must have (section 08's six)
    may_be_none  the sections where "None" is an answer (Defaulted, Picks made for you)
    nothing      words that say nothing (N/A, TBD, ...): a section holding only such words is empty
    template     the PR template (optional key, and the file may be missing): its placeholders, with the
                 comment marks taken off, are no answer either
    bodies       globs of bodies saved as files, which `run.py pr-shape` checks
    message      what was found; fix: what to do instead

A heading is a Markdown `#` heading of any level; its letter case, a trailing colon and closing `#`s
don't matter. Its section runs to the next heading of the same level or higher, or to the next required
heading of any level, so one text never counts for two sections. The body is read as GitHub shows it:
HTML comments (the template's placeholders) and link definitions are left out, and a heading inside a
code block or a comment isn't one. A section is empty when nothing GitHub would show is left in it
(sub-headings, empty tags and `&nbsp;` aside). It says nothing when every line of it is one of the
`nothing` words or has no letter or digit (`-`, `...`, an unticked box); list marks, quote marks and
emphasis aside. Only a section in `may_be_none` may say None.

    check_body(body, instance, where, root) -> list[Violation]

Exit 0: every section is filled in; 1: one is missing or empty, each printed as section 05 writes it;
2: there is no body to check, or the rule's data is broken (the message says the fix).
Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checklib  # noqa: E402
from report import Violation, format_violation  # noqa: E402

CAPABILITY = "pr-shape"
EVENT_BODY = "the pull request's body"
MAX_BYTES = 1024 * 1024  # GitHub keeps a body under 64 KiB; anything far larger isn't one
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CLOSE = re.compile(r" {0,3}(`{3,}|~{3,})[ \t]*")
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
LIST_MARK = re.compile(r"^(?:[-*+]|\d+[.)])\s+")
LINK_DEF = re.compile(r"^ {0,3}\[(?!\^)[^\]\n]+\]:")  # `[name]: url` shows nothing (a footnote's text does)
QUOTE = re.compile(r"^(?:>\s*)+")
BOX = re.compile(r"^\[[ xX]?\]\s*")
# What GitHub shows nothing for: entities, tags (but a picture or link, which has a src or href, and a
# link written as `<https://...>`), and zero-width characters.
UNSEEN = re.compile(
    r"&(?:[A-Za-z][A-Za-z0-9]*|#\d+|#[xX][0-9A-Fa-f]+);"
    r"|<(?![a-z][a-z0-9+.-]*:)(?![^>]*\b(?:src|href)\s*=)[^>\n]*>"
    r"|[\u00ad\u200b-\u200f\u2060\ufeff]"
)
SAME = 0.9  # how alike a section and the template's placeholder are when one was copied from the other


class NoBody(Exception):
    """There is no pull request body here to check. The message says what to pass instead."""


def validate(instance: dict[str, Any]) -> None:
    where = f"{instance['rule']} in {checklib.data_path(CAPABILITY)}"
    sections = checklib.strings(instance.get("sections"), f"{where}: sections")
    if not sections:
        raise checklib.DataError(
            f'{where}: no `sections`. Fix: sections = ["Decision", "What changed", "Tests", '
            '"Checked as a user", "Reviews", "Defaulted", "Picks made for you"].'
        )
    stray = [s for s in checklib.strings(instance.get("may_be_none"), f"{where}: may_be_none") if s not in sections]
    if stray:
        raise checklib.DataError(
            f"{where}: may_be_none names {', '.join(stray)}, which isn't in `sections`. Fix: correct it."
        )
    checklib.strings(instance.get("nothing"), f"{where}: nothing")
    if not isinstance(instance.get("template", ""), str):
        raise checklib.DataError(
            f'{where}: `template` isn\'t a path. Fix: template = ".github/pull_request_template.md".'
        )
    if not checklib.strings(instance.get("bodies"), f"{where}: bodies"):
        raise checklib.DataError(f'{where}: no `bodies`. Fix: bodies = ["**/*.pr.md"].')


def _key(title: str) -> str:
    """A heading as it is compared: closing `#`s, emphasis, a trailing colon, spacing and case aside."""
    title = re.sub(r"[ \t]+#+$", "", title.strip())
    title = title.strip("*_` \t").rstrip(":").strip("*_` \t")
    return " ".join(title.split()).casefold()


def _lines(body: str) -> list[tuple[int, str, bool]]:
    """(line number, the text GitHub shows, whether it is inside a code block) for each line.
    HTML comments are taken out, across lines too, and link definitions; a code block keeps its text,
    its fences none."""
    out: list[tuple[int, str, bool]] = []
    fence: str | None = None
    in_comment = False
    for n, raw in enumerate(body.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        if fence is not None:
            close = CLOSE.fullmatch(raw)
            if close and close.group(1)[0] == fence[0] and len(close.group(1)) >= len(fence):
                fence = None
                out.append((n, "", True))
            else:
                out.append((n, raw, True))
            continue
        opened = None if in_comment else FENCE.match(raw)
        if opened:
            fence = opened.group(1)
            out.append((n, "", True))
            continue
        shown, rest = "", raw
        while rest:
            if in_comment:
                end = rest.find("-->")
                if end < 0:
                    rest = ""
                else:
                    in_comment, rest = False, rest[end + 3 :]
            else:
                start = rest.find("<!--")
                if start < 0:
                    shown, rest = shown + rest, ""
                else:
                    shown, in_comment, rest = shown + rest[:start], True, rest[start + 4 :]
        out.append((n, "" if LINK_DEF.match(shown) else shown, False))
    return out


def _said(text: str) -> list[str]:
    """A section's lines as they are compared, the ones GitHub shows nothing for left out: list marks,
    quote marks, tick boxes, emphasis, brackets and closing punctuation aside, in lower case."""
    out: list[str] = []
    for raw in text.split("\n"):
        line = UNSEEN.sub(" ", raw).strip()
        if not line:
            continue
        line = BOX.sub("", LIST_MARK.sub("", QUOTE.sub("", line)))
        line = " ".join(re.sub(r"[*_`~]", " ", line).split()).casefold()
        out.append(line.strip("()[]{}\"' ").rstrip(".!:;,").strip() or line)
    return out


def _sections(body: str, names: list[str]) -> dict[str, list[tuple[int, str]]]:
    """For each required heading the body has: (its line, the text under it), once for every time the
    heading appears. Sub-headings themselves aren't text."""
    lines = _lines(body)
    headings = []  # (index into lines, level, key)
    for i, (_, text, code) in enumerate(lines):
        m = None if code else HEADING.match(text)
        if m:
            headings.append((i, len(m.group(1)), _key(m.group(2) or "")))
    required = {_key(name) for name in names}
    inner = {i for i, _, _ in headings}  # a sub-heading alone fills nothing
    found: dict[str, list[tuple[int, str]]] = {}
    for name in names:
        for start, level, key in headings:
            if key != _key(name):
                continue
            stop = next((i for i, lv, k in headings if i > start and (lv <= level or k in required)), len(lines))
            text = "\n".join(t for i, (_, t, _) in enumerate(lines[start + 1 : stop], start + 1) if i not in inner)
            found.setdefault(name, []).append((lines[start][0], text))
    return found


def placeholders(instance: dict[str, Any], root: Path = checklib.ROOT) -> dict[str, str]:
    """What the PR template writes under each section, its comment marks taken off; {} without one."""
    rel = instance.get("template") or ""
    path = root / rel
    if not rel or not path.is_file():
        return {}
    text = path.read_bytes()[:MAX_BYTES].decode("utf-8", "replace").replace("<!--", " ").replace("-->", " ")
    names = checklib.strings(instance["sections"], "sections")
    return {
        name: " ".join(line for _, t in found for line in _said(t)) for name, found in _sections(text, names).items()
    }


def _verdict(text: str, placeholder: str, nothing: set[str], none_is_an_answer: bool) -> str | None:
    said = _said(text)
    if not said:
        return "is empty"
    if all(line in nothing or not any(c.isalnum() for c in line) for line in said):
        return None if none_is_an_answer and set(said) == {"none"} else "says nothing"
    if placeholder and difflib.SequenceMatcher(None, " ".join(said), placeholder, autojunk=False).ratio() >= SAME:
        return "still holds the template's placeholder"
    return None


def check_body(
    body: str, instance: dict[str, Any], where: str = EVENT_BODY, root: Path = checklib.ROOT
) -> list[Violation]:
    """One violation per required section that is missing, empty, says nothing or is the placeholder."""
    validate(instance)
    names = checklib.strings(instance["sections"], "sections")
    nothing = {w.casefold() for w in checklib.strings(instance.get("nothing"), "nothing")}
    may_be_none = set(checklib.strings(instance.get("may_be_none"), "may_be_none"))
    template = placeholders(instance, root)
    sections = _sections(body, names)
    found: list[Violation] = []

    def broken(line: int | None, what: str) -> None:
        found.append(Violation(instance["rule"], where, line, f"{instance['message']}: {what}", instance["fix"]))

    for name in names:
        mine = sections.get(name)
        if not mine:
            broken(None, f"the {name} section is missing")
            continue
        verdicts = [_verdict(text, template.get(name, ""), nothing, name in may_be_none) for _, text in mine]
        if None not in verdicts:
            broken(mine[0][0], f"the {name} section {verdicts[0]}")
    return found


# --- as a rule check (tools/checks/run.py pr-shape) -----------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    """Bodies saved as files (`bodies`), all of them or the given ones."""
    found: list[Violation] = []
    pool = checklib.all_files(root) if files is None else files
    for instance in instances:
        validate(instance)
        bodies = checklib.strings(instance["bodies"], "bodies")
        for rel in pool:
            if checklib.matches(rel, bodies) and (root / rel).is_file():
                text = (root / rel).read_bytes()[:MAX_BYTES].decode("utf-8", "replace")
                found += check_body(text, instance, rel, root)
    return found


def targets(instance: dict[str, Any]) -> list[str]:
    """None: a saved body comes and goes, so no glob of this rule must always name a file."""
    validate(instance)
    return []


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A saved body with every section filled in but Tests (or the third), which keeps the placeholder."""
    validate(instance)
    rel = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}/body.pr.md"
    if not checklib.matches(rel, checklib.strings(instance["bodies"], "bodies")):
        raise checklib.DataError(f'{instance["rule"]}: {rel} isn\'t a body `bodies` names. Fix: add "**/*.pr.md".')
    sections = checklib.strings(instance["sections"], "sections")
    empty = "Tests" if "Tests" in sections else sections[min(2, len(sections) - 1)]
    parts = []
    for name in sections:
        text = "<!-- The placeholder, left as the template wrote it. -->" if name == empty else "Planted: made up."
        parts.append(f"## {name}\n\n{text}\n")
    return {rel: "\n".join(parts)}


# --- the command ------------------------------------------------------------------------------------------


def event_body(environ: Mapping[str, str]) -> str:
    """The body of the pull request the workflow runs for, from GitHub's event file."""
    path = environ.get("GITHUB_EVENT_PATH")
    if not path:
        raise NoBody("there's no pull request here: no --body-file, and no GitHub event file")
    try:
        event = json.loads(Path(path).read_bytes()[:MAX_BYTES].decode("utf-8", "replace"))
    except (OSError, ValueError) as e:
        raise NoBody(f"GitHub's event file can't be read ({type(e).__name__})") from None
    pr = event.get("pull_request") if isinstance(event, dict) else None
    if not isinstance(pr, dict):
        raise NoBody("this workflow run isn't for a pull request")
    body = pr.get("body")
    return body if isinstance(body, str) else ""  # GitHub sends null for an empty body


def main(argv: list[str] | None = None, root: Path = checklib.ROOT, environ: Mapping[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Check that a pull request's required sections are filled in (R-PR).")
    parser.add_argument("--body-file", help="a body saved in a file (default: the pull request event's body)")
    args = parser.parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        inactive = checklib.inactive_rules(root)
        instances = [i for i in checklib.load_instances(CAPABILITY, root) if i["rule"] not in inactive]
        if not instances:
            print(f"No pr-shape rules at this repo's level ({checklib.data_path(CAPABILITY)} has none).")
            return 0
        if args.body_file is not None:
            try:
                text = Path(args.body_file).read_bytes()[:MAX_BYTES].decode("utf-8", "replace")
            except OSError as e:
                raise NoBody(f"{args.body_file} can't be read ({type(e).__name__})") from None
            where = args.body_file
        else:
            text, where = event_body(environ), EVENT_BODY
        found = sorted({v for i in instances for v in check_body(text, i, where, root)}, key=Violation.sort_key)
    except checklib.DataError as e:
        print(str(e), file=sys.stderr)
        return 2
    except NoBody as e:
        print(
            f"pr_shape.py has no body to check: {e}. Fix: pass --body-file FILE (the text you give "
            "`gh pr create --body-file`), or run it in the pull request workflow.",
            file=sys.stderr,
        )
        return 2
    if found:
        print("\n\n".join(format_violation(v) for v in found))
        return 1
    print("Every section of the pull request is filled in.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
