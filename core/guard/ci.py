#!/usr/bin/env python3
"""CI's half of the guards (section 05, moment 6): checks on a pull request's whole diff that a hook,
seeing one tool call at a time, can't make.

    uv run python tools/guard/ci.py [--base REF] [--pr-body FILE]

In GitHub Actions (plan 03's verify.yml), check out with `fetch-depth: 0` and run it with no
arguments on a `pull_request` event: the base commit and the PR's body come from the event file
($GITHUB_EVENT_PATH), so the body, which anyone opening a PR writes, never passes through a shell.
Elsewhere pass `--base origin/main` and `--pr-body` with a file holding the body.

The diff runs from the merge base of REF and HEAD to HEAD, with renames found. Per rule in force:

- R-TESTS: a test file deleted or moved out of the test folders; a skip, xfail, only or todo marker
  added; an existing test file edited or renamed but not named in the PR's Tests section.
- R-GEN (and the owner's generated "never" rules): a generated file changed while nothing it is made
  from did (`sources`); one with no listed sources changes only with a decision named in the PR. The
  regenerate-and-compare half is `make verify` (tools/api.py --check, tools/routes.py --check).
- R-MIGR (and the owner's immutable "never" rules): a file that exists at the base changed, deleted
  or renamed.
- R-GUARDS (Medium and up): a guard file changed (an owned or vendored manifest entry, or a file under
  the guard's folders, the Makefile or the pre-commit config) and the PR names no decision; an owned
  file whose hash or mode in .rekha/manifest.json wasn't updated (accept_edit.py), or whose recorded
  decision the PR doesn't name. A named decision counts when docs/decisions/<id>-*.md at HEAD quotes
  the owner's words.

Rules and paths come from tools/guard/config.toml and stack.toml at both ends, joined, so a PR that
drops a rule or narrows a glob is still checked by the old ones (and editing them is itself R-GUARDS).

Exit 0: nothing found. Exit 1: one `broken(...)` block per finding, on stdout. Exit 2: it can't
check (no base, a shallow clone, an unreadable config), with the fix on stderr. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parent))

from guard import paths  # noqa: E402
from guard.config import CONFIG, STACK, Config, ConfigError, PathRule, load_config  # noqa: E402
from guard.message import broken  # noqa: E402
from guard.rules import test_integrity  # noqa: E402
from guard.wrappers._common import DECISION_FILE, DECISIONS, MANIFEST, OWNER_WORDS  # noqa: E402

# Section 05's guard files (R-GUARDS), at the repo's top. `make` also reads GNUmakefile and makefile
# before Makefile, so a new one would quietly replace every target.
GUARD_FILES = (
    ".claude/**",
    ".rekha/**",
    "tools/guard/**",
    ".github/**",
    ".githooks/**",
    "Makefile",
    "GNUmakefile",
    "makefile",
    ".pre-commit-config.yaml",
)
MAX_BODY = 1_000_000
TIMEOUT_S = 60
FIX_FETCH = (
    "fetch the whole history before this runs (actions/checkout with fetch-depth: 0), or pass --base "
    "with a branch or commit this clone has"
)
FIX_BASE = "pass --base with the branch the PR goes into (like origin/main), or run it on a pull_request event"
FIX_DECISION = (
    "record the owner's yes (make decision NAME=<short-name>, quoting their words), then name its id "
    "in the PR's Decision section"
)
FIX_TESTS_SECTION = "say why under the PR's Tests section, naming {path}"
FIX_SOURCES = (
    "regenerate it with its tool and name the decision that allowed it in the PR's Decision section, or "
    "list what it is made from (`sources` on its [[generated.never]] item) with a decision"
)
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)  # an unclosed one hides the rest, as on GitHub
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$", re.MULTILINE)
DECISION_REF = re.compile(r"(?<![0-9])[0-9]{4,}(?![0-9])")


class CantCheck(Exception):
    def __init__(self, what: str, fix: str):
        super().__init__(what)
        self.what = what
        self.fix = fix


# --- git ---------------------------------------------------------------------------------------------


class Git:
    """Read-only git in one repo. Paths are text relative to the top; contents are bytes."""

    def __init__(self, top: Path):
        self.top = top
        self.env = {**os.environ, "LC_ALL": "C", "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"}

    def run(self, *args: str) -> subprocess.CompletedProcess[bytes]:
        try:
            return subprocess.run(
                ["git", "-C", str(self.top), "-c", "core.quotePath=false", *args],
                capture_output=True,
                timeout=TIMEOUT_S,
                env=self.env,
                stdin=subprocess.DEVNULL,
                check=False,
            )
        except FileNotFoundError:
            raise CantCheck("git isn't on PATH", "install git in the CI image") from None
        except subprocess.TimeoutExpired:
            raise CantCheck(f"git {args[0]} took over {TIMEOUT_S} s", "rerun the job") from None

    def text(self, *args: str) -> str:
        done = self.run(*args)
        if done.returncode != 0:
            err = done.stderr.decode(errors="replace").strip()
            raise CantCheck(
                f"git {args[0]} failed ({err or done.returncode})", "rerun the job; if it fails again, run make health"
            )
        return done.stdout.decode("utf-8", errors="surrogateescape")

    def blob(self, rev: str, rel: str) -> bytes | None:
        """The file's bytes at `rev`, or None when it isn't a file there."""
        mode = self.mode(rev, rel)
        if mode is None or not mode.startswith("100"):
            return None
        done = self.run("cat-file", "blob", f"{rev}:{rel}")
        return done.stdout if done.returncode == 0 else None

    def mode(self, rev: str, rel: str) -> str | None:
        """git's mode for the path at `rev` (100644, 100755, 120000 for a link), or None."""
        out = self.run("ls-tree", "-z", rev, "--", rel).stdout.decode("utf-8", errors="surrogateescape")
        for entry in out.split("\0"):
            meta, _, name = entry.partition("\t")
            if name == rel and meta:
                return meta.split(" ")[0]
        return None

    def names(self, rev: str, folder: str) -> dict[str, str]:
        """{file name: mode} directly inside `folder` at `rev`."""
        out = self.run("ls-tree", "-z", rev, "--", f"{folder}/").stdout.decode("utf-8", errors="surrogateescape")
        found: dict[str, str] = {}
        for entry in out.split("\0"):
            meta, _, name = entry.partition("\t")
            if meta and name.startswith(f"{folder}/"):
                found[name[len(folder) + 1 :]] = meta.split(" ")[0]
        return found


def merge_base(git: Git, base: str) -> str:
    if not base or base.startswith("-") or any(c.isspace() or c == "\0" for c in base):
        raise CantCheck(f"`{base}` isn't a branch or commit name", FIX_BASE)
    if git.run("rev-parse", "-q", "--verify", f"{base}^{{commit}}").returncode != 0:
        raise CantCheck(f"the base `{base}` isn't in this clone", FIX_FETCH)
    done = git.run("merge-base", f"{base}^{{commit}}", "HEAD")
    if done.returncode != 0:
        shallow = git.run("rev-parse", "--is-shallow-repository").stdout.strip() == b"true"
        why = " (this clone is shallow)" if shallow else ""
        raise CantCheck(f"`{base}` and HEAD share no history here{why}, so the change can't be found", FIX_FETCH)
    return done.stdout.decode().strip()


@dataclass(frozen=True)
class Change:
    status: str  # A added, M modified, D deleted, R renamed, C copied, T type changed
    old: str | None  # the path at the base (None when added)
    new: str | None  # the path at HEAD (None when deleted)


def changes(git: Git, base: str) -> list[Change]:
    out = git.text(
        "diff",
        "--name-status",
        "-z",
        "-M",
        "--no-color",
        "--no-ext-diff",
        "--no-textconv",
        "--no-relative",
        base,
        "HEAD",
        "--",
    )
    words = out.split("\0")
    found: list[Change] = []
    i = 0
    while i < len(words) and words[i]:
        status = words[i][0]
        if status in "RC":
            found.append(Change(status, words[i + 1] if status == "R" else None, words[i + 2]))
            if status == "C":  # a copy leaves the original as it was: only the new file is a change
                found[-1] = Change("A", None, words[i + 2])
            i += 3
        else:
            path = words[i + 1]
            found.append(Change(status, None if status == "A" else path, None if status == "D" else path))
            i += 2
    return found


# --- the rules in force, at both ends -----------------------------------------------------------------


@dataclass(frozen=True)
class Rules:
    on: frozenset[str]
    tests: tuple[str, ...]
    generated: tuple[PathRule, ...]
    immutable: tuple[PathRule, ...]
    guard_paths: tuple[str, ...]


def _config_at(git: Git, rev: str, *, required: bool) -> Config | None:
    texts = {rel: git.blob(rev, rel) for rel in (CONFIG, STACK)}
    if not required and all(v is None for v in texts.values()):
        return None  # the base predates the guard
    with tempfile.TemporaryDirectory() as tmp:
        for rel, data in texts.items():
            if data is not None:
                (Path(tmp) / rel).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / rel).write_bytes(data)
        try:
            return load_config(Path(tmp))
        except ConfigError as e:
            where = "HEAD" if rev == "HEAD" else "the base"
            raise CantCheck(f"at {where}, {e}", "fix the guard's config in this PR (with a decision)") from None


def _unique(items: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(dict.fromkeys(items))


def joined(configs: Sequence[Config]) -> Rules:
    return Rules(
        on=frozenset().union(*(c.rules for c in configs)),
        tests=_unique([g for c in configs if c.tests.enabled for g in c.tests.globs]),
        generated=_unique([r for c in configs for r in c.generated]),
        immutable=_unique([r for c in configs for r in c.immutable]),
        guard_paths=_unique([p for c in configs for item in c.ask if item.rule == "R-GUARDS" for p in item.paths]),
    )


# --- the PR's words ---------------------------------------------------------------------------------


def section(body: str, name: str) -> str:
    """The text under every heading called `name` (any level), up to the next heading as high."""
    heads = list(HEADING.finditer(body))
    parts: list[str] = []
    for i, head in enumerate(heads):
        if head.group(2).strip().casefold() == name.casefold():
            level = len(head.group(1))
            end = next((h.start() for h in heads[i + 1 :] if len(h.group(1)) <= level), len(body))
            parts.append(body[head.end() : end])
    return "\n".join(parts)


def names(text: str, rel: str) -> bool:
    return re.search(rf"(?<![\w./-]){re.escape(rel)}(?![\w/-]|\.\w)", text) is not None


# --- one run -----------------------------------------------------------------------------------------


@dataclass
class Diff:
    """What each check reads. Plan 03's diff checks can take the same object (see CHECKS)."""

    git: Git
    base: str  # the merge base's commit
    changes: list[Change]
    rules: Rules
    body: str  # the PR's body with HTML comments taken out
    _blobs: dict[tuple[str, str], bytes | None] = field(default_factory=dict)

    def blob(self, rev: str, rel: str) -> bytes | None:
        if (rev, rel) not in self._blobs:
            self._blobs[(rev, rel)] = self.git.blob(rev, rel)
        return self._blobs[(rev, rel)]

    def text(self, rev: str, rel: str | None) -> str:
        data = self.blob(rev, rel) if rel else None
        return data.decode("utf-8", errors="replace") if data is not None else ""

    @cached_property
    def paths(self) -> list[str]:
        """Every changed path, at either end."""
        return sorted({p for c in self.changes for p in (c.old, c.new) if p})

    @cached_property
    def decisions(self) -> set[str]:
        """Decision ids the PR names that exist at HEAD and quote the owner's words."""
        files = self.git.names("HEAD", DECISIONS)
        good: set[str] = set()
        for number in set(DECISION_REF.findall(self.body)):
            matches = [n for n, mode in files.items() if (m := DECISION_FILE.fullmatch(n)) and m.group(1) == number]
            if len(matches) != 1 or not files[matches[0]].startswith("100"):
                continue
            if OWNER_WORDS.search(self.text("HEAD", f"{DECISIONS}/{matches[0]}")):
                good.add(number)
        return good


def _match(rel: str, globs: Sequence[str]) -> bool:
    return paths.matching_rel(rel, tuple(globs), ignore_case=False) is not None


def _at_top(rel: str, globs: Sequence[str]) -> bool:
    return any(re.fullmatch(paths.glob_regex(g), rel) for g in globs)


def _first_new_marker(before: str, after: str) -> int | None:
    seen = Counter(line.strip() for line in before.splitlines() if test_integrity.count(line))
    for number, line in enumerate(after.splitlines(), start=1):
        if test_integrity.count(line):
            if seen[line.strip()] > 0:
                seen[line.strip()] -= 1
            else:
                return number
    return None


def check_tests(d: Diff) -> list[str]:
    rule = test_integrity.RULE
    if not d.rules.tests:
        return []
    tests_section = section(d.body, "Tests")
    out: list[str] = []
    for c in d.changes:
        was = c.old is not None and _match(c.old, d.rules.tests)
        now = c.new is not None and _match(c.new, d.rules.tests)
        if was and c.old and not now:
            what = (
                "a test file is deleted" if c.new is None else f"a test file is moved to {c.new}, where it isn't a test"
            )
            out.append(broken(rule, c.old, None, what, test_integrity.FIX_DELETE))
            continue
        if not now or c.new is None:
            continue
        before, after = d.text(d.base, c.old), d.text("HEAD", c.new)
        added = test_integrity.count(after) - test_integrity.count(before)
        if added > 0:
            line = _first_new_marker(before, after)
            what = f"the change adds {added} skip, xfail, only or todo marker{'s' if added > 1 else ''} to a test"
            out.append(broken(rule, c.new, line, what, test_integrity.FIX_MARKER))
        if was and not any(names(tests_section, p) for p in {c.old, c.new} if p):
            what = "an existing test file changed" + (f" (it was {c.old})" if c.old != c.new else "")
            what += " and the PR's Tests section doesn't name it"
            out.append(broken(rule, c.new, None, what, FIX_TESTS_SECTION.format(path=c.new)))
    return out


def check_generated(d: Diff) -> list[str]:
    out: list[str] = []
    generated = [g for r in d.rules.generated for g in r.globs]
    for rel in d.paths:
        for r in d.rules.generated:
            if not _match(rel, r.globs):
                continue
            if not r.sources:
                if not d.decisions:
                    what = "a generated file changed, and the guard doesn't know what it is made from"
                    out.append(broken(r.rule, rel, None, what, FIX_SOURCES))
            elif not any(_match(p, r.sources) and not _match(p, generated) for p in d.paths):
                what = "a generated file changed, but nothing it is made from did"
                out.append(broken(r.rule, rel, None, what, f"{r.fix}; regenerate it in the same change as its source"))
    return out


def check_immutable(d: Diff) -> list[str]:
    out: list[str] = []
    for c in d.changes:
        if c.old is None:
            continue
        for r in d.rules.immutable:
            if not _match(c.old, r.globs):
                continue
            thing = "a migration" if r.rule == "R-MIGR" else "a file this rule keeps as it is"
            if c.new is None:
                what = f"{thing} already on the base branch is deleted"
            elif c.new != c.old:
                what = f"{thing} already on the base branch is renamed to {c.new}"
            else:
                what = f"{thing} already on the base branch changed"
            out.append(broken(r.rule, c.old, None, what, r.fix))
    return out


def _manifest(d: Diff, rev: str) -> tuple[dict[str, Any] | None, str]:
    data = d.blob(rev, MANIFEST)
    if data is None:
        return None, "is missing"
    try:
        loaded = json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return None, "isn't valid JSON"
    files = loaded.get("files") if isinstance(loaded, dict) else None
    if not isinstance(loaded, dict) or loaded.get("schema_version") != 1 or not isinstance(files, dict):
        return None, "isn't a manifest this check reads (schema_version 1 with `files`)"
    return {k: v for k, v in files.items() if isinstance(v, dict)}, ""


def _git_mode(mode: str | None) -> str | None:
    return {"100755": "755", "100644": "644"}.get(mode or "")


def check_guards(d: Diff) -> list[str]:
    rule = "R-GUARDS"
    if rule not in d.rules.on:
        return []
    head, why = _manifest(d, "HEAD")
    if head is None:
        fix = f"restore it from the base branch (git checkout <base> -- {MANIFEST}) or re-render the repo"
        return [broken(rule, MANIFEST, None, f"{MANIFEST} {why}, so guard files can't be checked", fix)]
    base = _manifest(d, d.base)[0] or {}
    out: list[str] = []
    for rel in d.paths:
        now, was = head.get(rel), base.get(rel)
        kinds = {e.get("kind") for e in (now, was) if e}
        if not kinds & {"owned", "vendored"}:
            if "seeded" in kinds:
                continue  # the team's file since init
            if not (_at_top(rel, GUARD_FILES) or _match(rel, d.rules.guard_paths)):
                continue
        if now and now.get("kind") == "owned":
            data = d.blob("HEAD", rel)
            if data is None:
                what = f"an owned file is deleted (or isn't a plain file), but {MANIFEST} still lists it"
                fix = "restore it from the base branch; to drop it, ask the owner and re-render with their decision"
                out.append(broken(rule, rel, None, what, fix))
                continue
            mode = _git_mode(d.git.mode("HEAD", rel))
            if hashlib.sha256(data).hexdigest() != now.get("sha256") or ("mode" in now and mode != now.get("mode")):
                what = f"an owned file changed, but its hash in {MANIFEST} didn't"
                fix = (
                    f"record the owner's yes: python tools/guard/wrappers/accept_edit.py {rel} --decision NNNN, "
                    f"commit {MANIFEST} too, and name NNNN in the PR's Decision section"
                )
                out.append(broken(rule, rel, None, what, fix))
                continue
            needed = now.get("decision")
            if isinstance(needed, str):
                if needed not in d.decisions:
                    what = f"{MANIFEST} records this edit under decision {needed}, which the PR doesn't name"
                    if needed in DECISION_REF.findall(d.body):
                        what = f"decision {needed} isn't in {DECISIONS}/ with the owner's words"
                    out.append(broken(rule, rel, None, what, f"name decision {needed} in the PR's Decision section"))
                continue
        if not d.decisions:
            out.append(broken(rule, rel, None, "a guard file changed and the PR names no decision", FIX_DECISION))
    return out


# The diff checks, in order. Each takes the Diff and returns broken(...) blocks.
CHECKS: tuple[Callable[[Diff], list[str]], ...] = (check_tests, check_generated, check_immutable, check_guards)


def run(top: Path, base: str, body: str) -> tuple[list[str], int]:
    git = Git(top)
    start = merge_base(git, base)
    head = _config_at(git, "HEAD", required=True)
    try:
        configs = [c for c in (_config_at(git, start, required=False), head) if c]
    except CantCheck as e:  # a base that can't be read: the PR fixing it is checked by its own rules
        print(f"ci.py: {e.what}; checking with HEAD's rules only.", file=sys.stderr)
        configs = [head] if head else []
    d = Diff(git, start, changes(git, start), joined(configs), COMMENT.sub("", body))
    return [finding for check in CHECKS for finding in check(d)], len(d.changes)


# --- the command -------------------------------------------------------------------------------------


PARSER = argparse.ArgumentParser(
    prog="ci.py", description="Check a pull request's whole diff for R-TESTS, R-GEN, R-MIGR and R-GUARDS."
)
PARSER.add_argument("--base", help="the branch or commit the PR goes into (default: the pull_request event's base)")
PARSER.add_argument("--pr-body", help="a file holding the PR's body (default: the pull_request event's body)")


def _event(environ: Mapping[str, str]) -> dict[str, Any]:
    path = environ.get("GITHUB_EVENT_PATH")
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise CantCheck(f"the event file can't be read ({type(e).__name__})", "rerun the job") from None
    pr = data.get("pull_request") if isinstance(data, dict) else None
    return pr if isinstance(pr, dict) else {}


def _read_body(raw: str) -> str:
    try:
        with open(raw, encoding="utf-8", errors="replace") as f:
            return f.read(MAX_BODY)
    except OSError as e:
        raise CantCheck(
            f"the PR body file {raw} can't be read ({type(e).__name__})", "pass a file that exists"
        ) from None


def main(
    argv: Sequence[str] | None = None, *, root: Path | None = None, environ: Mapping[str, str] | None = None
) -> int:
    args = PARSER.parse_args(argv)
    environ = os.environ if environ is None else environ
    try:
        top = paths.repo_top((root or Path.cwd()).resolve())
        if top is None:
            raise CantCheck("this isn't inside a git repo", "run it from the repo's folder")
        pr = _event(environ)
        base = args.base if args.base is not None else (pr.get("base") or {}).get("sha")
        if not isinstance(base, str):
            raise CantCheck("there's no base to compare with: no --base and no pull_request event", FIX_BASE)
        if args.pr_body is not None:
            body = _read_body(args.pr_body)
        else:
            body = pr.get("body") if isinstance(pr.get("body"), str) else ""
        findings, count = run(top, base, body or "")
    except CantCheck as e:
        print(f"ci.py can't check this change: {e.what}.\nFix: {e.fix}.", file=sys.stderr)
        return 2
    if findings:
        print("\n\n".join(findings))
        print(f"\nci.py: {len(findings)} finding(s) in {count} changed file(s).", file=sys.stderr)
        return 1
    print(f"ci.py: nothing found in {count} changed file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
