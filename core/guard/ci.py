#!/usr/bin/env python3
"""CI's half of the guards (section 05, moment 6): checks on a pull request's whole diff that a hook,
seeing one tool call at a time, can't make.

    uv run python tools/guard/ci.py [--base REF] [--pr-body FILE]

In GitHub Actions (plan 03's verify.yml), check out with `fetch-depth: 0` and run it with no
arguments on a `pull_request` event: the base commit and the PR's body come from the event file
($GITHUB_EVENT_PATH), so the body, which anyone opening a PR writes, never passes through a shell.
Elsewhere pass `--base origin/main` and `--pr-body` with a file holding the body.

Run the base's copy, not the PR's: a PR that edits this file or the guard would otherwise judge its
own R-GUARDS. In the workflow (plan 03's verify.yml), a second, sparse checkout of the base commit
puts the base's tools/guard in .rekha/base, and the base's ci.py runs from the repo's folder:

    - uses: actions/checkout@<pinned sha>
      with:
        ref: ${{ github.event.pull_request.base.sha }}
        path: .rekha/base
        sparse-checkout: tools/guard
        persist-credentials: false
    - run: python3 -I .rekha/base/tools/guard/ci.py

(the PR's own copy only when the base has none yet). The workflow file itself is CODEOWNERS' to guard.

The diff runs from the merge base of REF and HEAD to HEAD, with renames found. Per rule in force:

- R-TESTS: a test file deleted, moved out of the test folders or turned into a link; a skip, xfail,
  only or todo marker added; an existing test file, or a setting that decides which tests run (stack.toml
  `[tests] config` and `config_keys`: conftest.py, pytest's and vitest's settings), changed but not named
  in the PR's Tests section.
- R-GEN (and the owner's generated "never" rules): a generated file changed while nothing it is made
  from did (`sources`); one with no listed sources changes only with a decision for it (below). The
  regenerate-and-compare half is `make verify` (tools/api.py --check, tools/routes.py --check).
- R-MIGR, R-MAP's decisions (config.toml [immutable] decisions) and the owner's immutable "never"
  rules: a file that exists at the base changed, deleted or renamed.
- R-LOCK (R086): uv.lock or pnpm-lock.yaml takes a package from a place the base's doesn't use
  (guard/lock_places.py), and no decision this PR adds names that place.
- R-ASK (and the owner's ask-gate "never" rules), the hook's backstop (R052): a file on the ask-first
  list changed (a listed path added, changed, deleted or renamed; a new file where new ones are listed,
  like a migration from Medium up) while no decision this PR adds quotes the owner and names that file
  on its `- What changed:` item, as the hook reads decisions (guard/decisions.py). So a decision written,
  used and then deleted on the branch, one already on the base branch, or one for another file doesn't
  count. Commands on the list leave nothing in a diff to check; the guard's click list is R-GUARDS'.
  A new migration that only adds tables or columns needs no decision (R071.2): guard/migrations.py reads
  the file at HEAD, by the settings of both ends, and that reading is the gate. The PR's Reviews section
  must also say `migration-reviewer: PASS` (the last verdict line there counts), which an agent could write
  itself, so it stands in for nothing. The stack's list holds every file a migrations folder can run; one that
  isn't Python text asks, and so does a link where such a folder would be. The folder's own empty __init__.py
  asks nothing.
- R-GUARDS (Medium and up): an owned file whose hash or mode in .rekha/manifest.json wasn't updated
  (accept_edit.py), or whose recorded decision the PR doesn't name; an owned file the manifest no longer
  lists as owned; any other guard file (a vendored entry, or a file the stack lists as the guard's,
  stack.toml [guard] files, or the hook's click list, config.toml [ask] paths, in any letter case)
  changed without a decision for it. A stack that lists no guard files is a finding: R-GUARDS can't
  say what it covers. Decisions
  are read from the PR's Decision section only; one counts when docs/decisions/<id>-*.md at HEAD quotes
  the owner's words and this PR adds it. One already on the base branch was the yes for an earlier change,
  whatever it names (0001 names .rekha/profile.json, which says who the owner is). What a file is (owned,
  seeded) comes from the base's manifest, so a PR can't relabel one.
  One change needs no new decision (R071.1): `make rule-activate` switching on a "never" the owner gave in
  the interview, unchanged since. The profile may gain `activated` rows citing 0001 and nothing else, each
  for a never that the base's profile and the base's 0001 (guard/interview.py), and the base branch's tip,
  say the owner gave; the rule list, the never's planted test and the manifest may then change exactly as the
  tool writes them. A new row that cites 0001 for anything else is a finding, whatever else the PR names.
  Standing grants (stack.toml), one kind of a bot's change each, never a yes for anything else:
  - the action pins (R052, [action_pins]), as before: in Renovate's own pull request (its login, a branch
    with its prefix, from this repo), a listed workflow file that only moves action pins (guard/pins.py)
    passes when a decision on the base branch, unchanged and cited, names the grant on its `- What
    changed:` and the manifest records the move under it (accept_edit.py); the manifest may change for that
    and nothing else. The owner merges each one (R063);
  - versions of Python and npm packages already listed ([dependency_pins.python], [dependency_pins.node])
    and the Postgres image's digest ([image_digest]) (R058, R060, R063): the manifest's hash of these files
    leaves the versions and digests out (pins.digest), so nothing is recorded. Renovate's pull request
    merges unattended when it changes nothing but that kind in the grant's files and lockfiles, cites the
    base's standing decision for it, and every commit from the merge base is Renovate's, signed as GitHub
    verifies (read from GitHub's API; unreadable means not unattended).
  A bot pull request that touches the files of two grants is refused whole (split it). The grants are read
  from the base, never from HEAD.

A replaced decision grants nothing (R041, plan 08 T1): one that another decision's `- Supersedes:` line
names, at the merge base, the base branch's tip or HEAD, is no cited decision, no decision the PR adds
for R-ASK, no standing grant and no decision the manifest may record an edit under; the finding names the
decision that replaced it.

Rules and paths come from tools/guard/config.toml and stack.toml at both ends, joined, so a PR that
drops a rule or narrows a glob is still checked by the old ones (and editing them is itself R-GUARDS).

The PR's body is read as GitHub shows it: HTML comments, fenced code blocks and link reference
definitions are left out.

Exit 0: nothing found. Exit 1: one `broken(...)` block per finding, on stdout. Exit 2: it can't
check (no base, a shallow clone, an unreadable config), with the fix on stderr. Standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:
    # Run as a file: load `guard` from this very folder, by location, as hook.py does. Nothing is added
    # to sys.path, so no installed package called `guard` and no file next to this one stands in.
    import importlib.util

    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    _SPEC = importlib.util.spec_from_file_location(
        "guard", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
    )
    if _SPEC is None or _SPEC.loader is None:
        raise SystemExit("ci.py can't load the guard package next to it. Fix: re-render the repo.")
    _GUARD = importlib.util.module_from_spec(_SPEC)
    sys.modules["guard"] = _GUARD
    _SPEC.loader.exec_module(_GUARD)

from guard import interview, lock_places, migrations, paths, pins  # noqa: E402
from guard.config import (  # noqa: E402
    CONFIG,
    STACK,
    AskItem,
    Config,
    ConfigError,
    PathRule,
    PlantedNever,
    StandingGrant,
    load_config,
)
from guard.decisions import (  # noqa: E402
    DECISION_FILE,
    DECISIONS,
    OWNER_WORDS,
    names,
    read_grant,
    replaced_in,
    was_replaced,
    what_changed,
)
from guard.github import Api, gh_api, pull_request  # noqa: E402
from guard.github import field as api_field  # noqa: E402
from guard.github import text as api_text  # noqa: E402
from guard.message import broken  # noqa: E402
from guard.rules import test_integrity  # noqa: E402
from guard.wrappers._common import MANIFEST, PROFILE  # noqa: E402

# R-GUARDS' files come from the stack's settings (stack.toml [guard] files): the pack writes them from the
# same list as its CODEOWNERS (the checks' _guard_paths.j2), so CODEOWNERS and CI can't drift apart, and
# this file names no stack's files (R052). The list is wider than the hook's click list (config.toml
# [ask] paths): decisions and checks change in a PR with a decision; CI and the code owners see them.
RULES_JSON = "tools/checks/rules.json"  # the rule list tools/rules.py rebuilds from the profile
MAX_BODY = 1_000_000
TIMEOUT_S = 60
FIX_FETCH = (
    "fetch the whole history before this runs (actions/checkout with fetch-depth: 0), or pass --base "
    "with a branch or commit this clone has"
)
FIX_BASE = "pass --base with the branch the PR goes into (like origin/main), or run it on a pull_request event"
FIX_DECISION = (
    "record the owner's yes (make decision NAME=<short-name> MODULES=repo, quoting their words), then name "
    "its id in the PR's Decision section"
)
FIX_DECISION_FOR = (
    "record the owner's yes for it (make decision NAME=<short-name> MODULES=repo, quoting their words and "
    "naming {path}), then name its id in the PR's Decision section"
)
FIX_ACTIVATE = (
    "ask the owner in chat (the rule, what it now applies to, and why); if they say yes, record it with make "
    "decision, naming the rule, the target and .rekha/profile.json on its `- What changed:` line, take the row out, "
    "and run make rule-activate again with DECISION=<id>"
)
FIX_TESTS_SECTION = "say why under the PR's Tests section, naming {path}"
FIX_ASK = (
    "ask the owner in chat (what and why, with your recommendation); if they say yes, record it with make "
    "decision NAME=<short-name> MODULES=repo, quoting their words and naming {path} on its `- What changed:` "
    "line, and commit the decision in this PR. A decision already on the base branch was the yes for an "
    "earlier change"
)
FIX_REVIEWED = (
    "run the migration-reviewer on it and fix what it finds, then write its verdict on a line of its own in the "
    "PR's Reviews section: `migration-reviewer: PASS`"
)
FIX_PLACE = (
    "take it out again: make add-dep locks a package from the places the project already uses. If it must come from "
    "there, ask the owner in chat; if they say yes, record it with make decision NAME=<short-name> MODULES=repo, "
    "quoting their words and naming {place} on its `- What changed:` line, and commit the decision in this PR"
)
FIX_SOURCES = (
    "regenerate it with its tool and name the decision that allowed it in the PR's Decision section, or "
    "list what it is made from (`sources` on its [[generated.never]] item) with a decision"
)
COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.DOTALL)  # an unclosed one hides the rest, as on GitHub
FENCE = re.compile(
    r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[`~]*[ \t]*$|\Z)",
    re.DOTALL | re.MULTILINE,
)
LINK_DEF = re.compile(r"^ {0,3}\[[^\]\n]+\]:[^\n]*$", re.MULTILINE)
HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$", re.MULTILINE)
DECISION_REF = re.compile(r"(?<![0-9])[0-9]{4,}(?![0-9])")
# A reviewer's verdict on a line of its own: a list item, ticked or not a box, plain or emphasised. "PASS or
# FAIL" and "PASS/FAIL" are a form nobody filled in.
VERDICT = re.compile(
    r"^[ \t]*(?:(?:[-*+]|[0-9]+[.)])[ \t]+)?(?:\[[xX]\][ \t]+)?[*_`]*migration-reviewer[*_`]*[ \t]*:[*_`]*[ \t]*[*_`]*"
    r"(PASS|FAIL|NEEDS-OWNER)(?![\w?-])(?![*_`]*[ \t]*(?:[/|?]|or\b))",
    re.MULTILINE,
)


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
        self.env = {
            **os.environ,
            "LC_ALL": "C",
            "GIT_OPTIONAL_LOCKS": "0",
            "GIT_TERMINAL_PROMPT": "0",
        }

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
                f"git {args[0]} failed ({err or done.returncode})",
                "rerun the job; if it fails again, tell the owner and paste them this message",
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
        raise CantCheck(
            f"`{base}` and HEAD share no history here{why}, so the change can't be found",
            FIX_FETCH,
        )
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
            found.append(
                Change(
                    status,
                    None if status == "A" else path,
                    None if status == "D" else path,
                )
            )
            i += 2
    return found


# --- the rules in force, at both ends -----------------------------------------------------------------


@dataclass(frozen=True)
class Rules:
    on: frozenset[str]
    tests: tuple[str, ...]
    test_config: tuple[str, ...]  # files that decide which tests run
    test_config_keys: tuple[tuple[str, tuple[str, ...]], ...]  # (file, dotted keys) inside shared files
    generated: tuple[PathRule, ...]
    immutable: tuple[PathRule, ...]
    guard_paths: tuple[str, ...]  # the hook's click list (config.toml [ask] paths, R-GUARDS)
    guard_files: tuple[str, ...]  # the stack's guard files (stack.toml [guard] files)
    ask: tuple[AskItem, ...] = ()  # what waits for the owner's spoken yes (not the guard's click list)
    standing_grants: tuple[str, ...] = ()  # every standing grant's name, at either end (never a general yes)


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
            raise CantCheck(
                f"at {where}, {e}",
                "fix the guard's config in this PR (with a decision)",
            ) from None


def _unique(items: Sequence[Any]) -> tuple[Any, ...]:
    return tuple(dict.fromkeys(items))


def joined(configs: Sequence[Config]) -> Rules:
    return Rules(
        on=frozenset().union(*(c.rules for c in configs)),
        tests=_unique([g for c in configs if c.tests.enabled for g in c.tests.globs]),
        test_config=_unique([g for c in configs if c.tests.enabled for g in c.tests.config]),
        test_config_keys=_unique(
            [(f, keys) for c in configs if c.tests.enabled for f, keys in sorted(c.tests.config_keys.items())]
        ),
        generated=_unique([r for c in configs for r in c.generated]),
        immutable=_unique([r for c in configs for r in c.immutable]),
        guard_paths=_unique([p for c in configs for item in c.ask if item.rule == "R-GUARDS" for p in item.paths]),
        guard_files=_unique([g for c in configs for g in c.guard_files]),
        ask=_unique([item for c in configs for item in c.ask if not item.click]),
        standing_grants=_unique([g.grant for c in configs for g in c.standing]),
    )


# --- the PR's words ---------------------------------------------------------------------------------


def visible(body: str) -> str:
    """The body as GitHub shows it, for reading: no HTML comments, fenced code or link definitions."""
    return LINK_DEF.sub("", FENCE.sub("", COMMENT.sub("", body)))


def section(body: str, name: str) -> str:
    """The text under every heading called `name` (any level), up to the next heading as high."""
    heads = list(HEADING.finditer(body))
    parts: list[str] = []
    for i, head in enumerate(heads):
        if head.group(2).strip().casefold() == name.casefold():
            level = len(head.group(1))
            end = next(
                (h.start() for h in heads[i + 1 :] if len(h.group(1)) <= level),
                len(body),
            )
            parts.append(body[head.end() : end])
    return "\n".join(parts)


# --- one run -----------------------------------------------------------------------------------------


@dataclass
class Diff:
    """What each check reads. Plan 03's diff checks can take the same object (see CHECKS)."""

    git: Git
    base: str  # the merge base's commit
    changes: list[Change]
    rules: Rules
    body: str  # the PR's body as GitHub shows it (visible())
    tip: str = ""  # the base branch's commit (what is merged), when it isn't the merge base
    grants: tuple[StandingGrant, ...] = ()  # the base's standing grants for a bot (R052, R058), never HEAD's
    planted_never: PlantedNever | None = None  # the base's (R071.1), never HEAD's
    pr: dict[str, Any] = field(default_factory=dict)  # the pull_request event, when there is one
    api: Api | None = None  # GitHub's API (github.py), read only when a check needs it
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
    def cited(self) -> list[str]:
        """Decision ids in the PR's Decision section."""
        return list(dict.fromkeys(DECISION_REF.findall(section(self.body, "Decision"))))

    @cached_property
    def replaced(self) -> dict[str, str]:
        """{id: the ids that replace it} from every decision file's `- Supersedes:` lines at the merge base,
        the base branch's tip and HEAD (guard/decisions.py reads them): a yes taken back on the base branch
        after this branch started is taken back here too (R041)."""
        files: list[tuple[str, bytes]] = []
        for rev in dict.fromkeys(r for r in (self.base, self.tip, "HEAD") if r):
            for name, mode in sorted(self.git.names(rev, DECISIONS).items()):
                data = self.blob(rev, f"{DECISIONS}/{name}") if mode.startswith("100") else None
                if data is not None and DECISION_FILE.fullmatch(name):
                    files.append((name, data))
        return replaced_in(files)

    @cached_property
    def cited_files(self) -> dict[str, str]:
        """{id: its file} for the cited decisions that exist at HEAD and quote the owner's words."""
        files = self.git.names("HEAD", DECISIONS)
        good: dict[str, str] = {}
        for number in self.cited:
            matches = [n for n, mode in files.items() if (m := DECISION_FILE.fullmatch(n)) and m.group(1) == number]
            if len(matches) != 1 or not files[matches[0]].startswith("100"):
                continue
            rel = f"{DECISIONS}/{matches[0]}"
            if OWNER_WORDS.search(self.text("HEAD", rel)):
                good[number] = rel
        return good

    @property
    def decision_files(self) -> dict[str, str]:
        """cited_files() but those another decision replaces: those grant nothing."""
        return {n: f for n, f in self.cited_files.items() if n not in self.replaced}

    @property
    def decisions(self) -> set[str]:
        return set(self.decision_files)

    @cached_property
    def standing(self) -> set[str]:
        """Cited decisions that are a standing grant for a bot (R052, R058): their `- What changed:` names a
        grant from stack.toml, at either end. They are never a yes for anything else."""
        return {
            number
            for number, f in self.decision_files.items()
            if any(names(what_changed(self.text("HEAD", f)), grant) for grant in self.rules.standing_grants)
        }

    def merged(self, rel: str) -> bool:
        """The decision file is on the base branch, at the merge base or at its tip: the yes for an earlier
        change."""
        return any(self.git.mode(rev, rel) is not None for rev in {self.base, self.tip} if rev)

    @property
    def decided(self) -> bool:
        """The PR cites a decision it adds: the yes for the guard files it changes. A standing grant isn't, nor a
        replaced decision, nor one already merged, whatever it names."""
        return any(number not in self.standing and not self.merged(f) for number, f in self.decision_files.items())

    def named_before(self, rel: str) -> str | None:
        """The id of a cited, merged decision that names this file, for the refusal to say why it isn't the yes."""
        return next(
            (n for n, f in self.decision_files.items() if self.merged(f) and names(self.text("HEAD", f), rel)), None
        )

    def replaced_for(self, rel: str) -> str | None:
        """The id of a cited decision that would have been the yes for this file but that another decision
        replaces, for the refusal to name."""
        for number, f in self.cited_files.items():
            if number in self.replaced and (not self.merged(f) or names(self.text("HEAD", f), rel)):
                return number
        return None

    @cached_property
    def migration_reviewed(self) -> bool:
        """The last migration-reviewer verdict in the PR's Reviews section is PASS."""
        verdicts = VERDICT.findall(section(self.body, "Reviews"))
        return bool(verdicts) and verdicts[-1] == "PASS"

    def _pr(self, *keys: str) -> str:
        value: Any = self.pr
        for key in keys:
            value = value.get(key) if isinstance(value, dict) else None
        return value if isinstance(value, str) else ""

    @cached_property
    def pr_commits(self) -> list[Any] | None:
        """The pull request's commits as GitHub's API lists them (R060), or None when they can't be read."""
        where = pull_request(self.pr)
        if where is None or self.api is None:
            return None
        repo, number = where
        return self.api(f"repos/{repo}/pulls/{number}/commits?per_page=100")

    def bots(self, grant: StandingGrant) -> bool:
        """The pull request is the bot's own: its login, a branch with its prefix, from this repo."""
        same = self._pr("head", "repo", "full_name")
        return (
            self._pr("user", "login") == grant.author
            and self._pr("head", "ref").startswith(grant.branch_prefix)
            and bool(same)
            and same == self._pr("base", "repo", "full_name")
        )

    @cached_property
    def added_grants(self) -> list[tuple[str, str]]:
        """(id, `- What changed:` text) of each decision at HEAD that can grant an ask-first file, as the
        hook reads them (decisions.read_grant): a plain file in docs/decisions/ that quotes the owner's
        words and isn't merged, at neither the merge base nor the base branch's tip. Cited or not; replaced
        or not (new_grants leaves the replaced ones out)."""
        found: list[tuple[str, str]] = []
        for name, mode in sorted(self.git.names("HEAD", DECISIONS).items()):
            rel = f"{DECISIONS}/{name}"
            if not mode.startswith("100") or self.merged(rel):
                continue
            grant = read_grant(name, self.blob("HEAD", rel) or b"")
            if grant is not None:
                found.append(grant)
        return found

    @property
    def new_grants(self) -> list[tuple[str, str]]:
        """added_grants that no decision replaces."""
        return [(number, changed) for number, changed in self.added_grants if number not in self.replaced]

    def granted(self, rel: str) -> bool:
        """A decision this PR adds, and no decision replaces, names `rel` on its `- What changed:` item. One
        that names a bot's standing grant isn't such a decision: a standing grant is never a yes for anything
        else (as in decided())."""
        return any(
            names(changed, rel)
            for _, changed in self.new_grants
            if not any(names(changed, grant) for grant in self.rules.standing_grants)
        )

    def took_back(self, rel: str) -> str | None:
        """The id of a decision this PR adds that names `rel` but another decision replaces."""
        return next((n for n, changed in self.added_grants if n in self.replaced and names(changed, rel)), None)


def _match(rel: str, globs: Sequence[str], *, exact: bool = False) -> bool:
    """Protected paths match in any letter case: on a Mac `.CLAUDE/x` lands in `.claude/`, and make
    reads `GNUMAKEFILE`. `exact` for sources, where a looser match would let a change through."""
    return paths.matching_rel(rel, tuple(globs), ignore_case=not exact) is not None


def _at_top(rel: str, globs: Sequence[str]) -> bool:
    return any(re.fullmatch(paths.glob_regex(g), rel, re.IGNORECASE) for g in globs)


def _first_new_marker(before: str, after: str) -> int | None:
    seen = Counter(line.strip() for line in before.splitlines() if test_integrity.count(line))
    for number, line in enumerate(after.splitlines(), start=1):
        if test_integrity.count(line):
            if seen[line.strip()] > 0:
                seen[line.strip()] -= 1
            else:
                return number
    return None


def _value(data: bytes | None, rel: str, dotted: str) -> object:
    """The value at `dotted` (like tool.pytest) in a TOML or JSON file; a file that can't be read gives
    a value no other read gives, so it counts as changed."""
    if data is None:
        return None
    try:
        tree: Any = tomllib.loads(data.decode()) if rel.endswith(".toml") else json.loads(data)
    except (ValueError, UnicodeDecodeError):
        return object()
    for key in dotted.split("."):
        tree = tree.get(key) if isinstance(tree, dict) else None
    return tree


def _test_settings(d: Diff, c: Change) -> str | None:
    """Why the change touches what decides which tests run, if it does."""
    for p in (c.old, c.new):
        if p and _match(p, d.rules.test_config):
            return "a file that decides which tests run changed"
    for glob, keys in d.rules.test_config_keys:  # pytest and vitest take the nearest file, at any depth
        if any(p and _match(p, (glob,)) for p in (c.old, c.new)):
            before = d.blob(d.base, c.old) if c.old else None
            after = d.blob("HEAD", c.new) if c.new else None
            changed = [k for k in keys if _value(before, c.old or "", k) != _value(after, c.new or "", k)]
            if changed:
                return f"its {', '.join(changed)} settings, which decide which tests run, changed"
    return None


def check_tests(d: Diff) -> list[str]:
    rule = test_integrity.RULE
    if not d.rules.tests:
        return []
    tests_section = section(d.body, "Tests")
    out: list[str] = []
    for c in d.changes:
        settings = _test_settings(d, c)
        if settings and not any(names(tests_section, p) for p in {c.old, c.new} if p):
            shown = c.new or c.old or ""
            what = f"{settings}, and the PR's Tests section doesn't name it"
            out.append(broken(rule, shown, None, what, FIX_TESTS_SECTION.format(path=shown)))
        was = c.old is not None and _match(c.old, d.rules.tests)
        now = c.new is not None and _match(c.new, d.rules.tests)
        if now and c.new and not (d.git.mode("HEAD", c.new) or "").startswith("100"):
            what = "a test file is now a link (or not a plain file), so what it runs isn't checked here"
            out.append(broken(rule, c.new, None, what, test_integrity.FIX_DELETE))
            continue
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
                if not d.decided:
                    what = "a generated file changed, and the guard doesn't know what it is made from"
                    out.append(_undecided(d, r.rule, rel, what, FIX_SOURCES))
            elif not any(_match(p, r.sources, exact=True) and not _match(p, generated) for p in d.paths):
                what = "a generated file changed, but nothing it is made from did"
                out.append(
                    broken(
                        r.rule,
                        rel,
                        None,
                        what,
                        f"{r.fix}; regenerate it in the same change as its source",
                    )
                )
    return out


def check_immutable(d: Diff) -> list[str]:
    out: list[str] = []
    for c in d.changes:
        if c.old is None:
            continue
        for r in d.rules.immutable:
            if not _match(c.old, r.globs):
                continue
            thing = {"R-MIGR": "a migration", "R-MAP": "a decision"}.get(r.rule, "a file this rule keeps as it is")
            if c.new is None:
                what = f"{thing} already on the base branch is deleted"
            elif c.new != c.old:
                what = f"{thing} already on the base branch is renamed to {c.new}"
            else:
                what = f"{thing} already on the base branch changed"
            out.append(broken(r.rule, c.old, None, what, r.fix))
    return out


def check_locks(d: Diff) -> list[str]:
    """R-LOCK's other half (R086): a lockfile takes packages from no place the base branch's doesn't, unless a
    decision this PR adds names it. Its hashes prove nothing there: the PR wrote them too."""
    out: list[str] = []
    for rel in sorted({c.new for c in d.changes if c.new}):
        name = rel.rsplit("/", 1)[-1].casefold()
        if name not in (lock_places.UV, lock_places.PNPM):
            continue
        for place in sorted(lock_places.added(name, d.blob(d.base, name), d.blob("HEAD", rel))):
            if not d.granted(place):
                shown = place[:200] if place.isprintable() else ascii(place)[:200]
                what = f"packages would come from {shown}, which the base branch's {name} doesn't use"
                out.append(broken("R-LOCK", rel, None, what, FIX_PLACE.format(place=shown)))
    return out


def check_ask(d: Diff) -> list[str]:
    """R-ASK's backstop: each ask-first file the PR changes is named by a decision it adds (R052), but a new
    migration that only adds tables or columns, once its reviewer passed it (R071.2)."""
    out: list[str] = []
    for c in d.changes:
        for item in d.rules.ask:
            hits: dict[str, str] = {}
            more = ""
            add_only: str | None = None  # the new migration that needs no yes
            for rel in (c.old, c.new):
                if rel and item.paths and _match(rel, item.paths):
                    hits.setdefault(rel, f"a change to {rel}")
            if c.new and item.new_paths and c.new not in hits:  # a never's own paths come first
                # A file new in this PR (a change to an old one is R-MIGR's), in a folder's place included.
                new = not (d.git.mode(d.base, c.new) or "").startswith("1")
                if new and _match(c.new, item.new_paths):
                    if item.add_only and migrations.needs_nothing(c.new, d.blob("HEAD", c.new)):
                        continue
                    why = _not_add_only(d, item, c.new)
                    add_only, more = (c.new, "") if why is None else (None, why)
                    hits[c.new] = f"a new file at {c.new}"
                elif _link_above(d, c.new, item.new_paths):
                    hits[c.new] = f"a link at {c.new}, behind which migrations would be loaded,"
            for rel, what in hits.items():
                if d.granted(rel):
                    continue
                if rel == add_only:
                    if not d.migration_reviewed:
                        what += " only adds tables or columns, so it needs no yes, but the PR's Reviews section has no"
                        what += " `migration-reviewer: PASS` line"
                        out.append(broken(item.rule, rel, None, what, FIX_REVIEWED))
                    continue
                took_back = d.took_back(rel)
                if took_back is not None:  # the owner took that yes back (R041)
                    replaced, fix = was_replaced(took_back, d.replaced)
                    out.append(broken(item.rule, rel, None, f"{what} is on the ask-first list, and {replaced}", fix))
                    continue
                what += " is on the ask-first list, and no decision this PR adds quotes the owner and names it" + more
                out.append(broken(item.rule, rel, None, what, FIX_ASK.format(path=rel)))
    return list(dict.fromkeys(out))


def _link_above(d: Diff, rel: str, globs: Sequence[str]) -> bool:
    """`rel` is a link (or a submodule) where a folder above the listed files would be: what it leads to would be
    loaded from there, under names this check doesn't see. A link that isn't a folder's name (`x.md`) isn't one."""
    if (d.git.mode("HEAD", rel) or "").startswith("100") or "." in rel.rsplit("/", 1)[-1]:
        return False
    above = {"/".join(glob.split("/")[:n]) for glob in globs for n in range(1, glob.count("/") + 1)}
    return _at_top(rel, sorted(above))


# What makes git write a file to disk with other bytes than the commit's (gitattributes), so that what CI reads
# isn't what a deploy runs. Line endings aren't: Python reads them alike.
REWRITES = re.compile(r"(?<![\w-])(working-tree-encoding|filter|ident|export-subst)(?![\w-])")
OTHER_KIND = re.compile(r"\*\.(?!py)[A-Za-z0-9]+")  # a pattern for files of another kind: `*.psd`


def _rewritten(d: Diff, rel: str) -> str | None:
    """Why git may write the file at `rel` out differently, from the .gitattributes files that reach it."""
    parts = rel.split("/")[:-1]
    for n in range(len(parts) + 1):
        where = "/".join([*parts[:n], ".gitattributes"])
        for line in d.text("HEAD", where).splitlines():
            pattern = line.split()[0] if line.split() else "#"
            if not pattern.startswith("#") and not OTHER_KIND.fullmatch(pattern) and (m := REWRITES.search(line)):
                return f"{where} has `{m.group(1)}`, so the file git writes to disk may not be the one read here"
    return None


def _not_add_only(d: Diff, item: AskItem, rel: str) -> str | None:
    """Why the new file at `rel`, in a migrations folder, needs the owner's yes, for the message; None when it
    only adds tables or columns, as guard/migrations.py reads the file at HEAD. "" when the stack knows no
    add-only migrations."""
    if not item.add_only:
        return ""
    data = d.blob("HEAD", rel)
    if data is None:
        return "; it does more than add tables or columns: it isn't a plain file"
    if not rel.endswith(".py"):
        return "; it is compiled code, which nothing here can read"
    why = _rewritten(d, rel)
    if why is None:
        folder, _, name = rel.rpartition("/")
        others = sorted(n for n in d.git.names("HEAD", folder) if n.endswith(".py") and n != name)
        beside = [d.blob("HEAD", f"{folder}/{n}") or b"" for n in others]
        why = migrations.why_not_add_only(item.add_only, data, item.new_table_defaults, beside)
    return None if why is None else f"; it does more than add tables or columns: {why}"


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


def _standing_grant(d: Diff, grant: StandingGrant) -> str | None:
    """The cited decision that is the base's standing grant: it names the grant on its `- What changed:`, and
    it is on the base and unchanged, so the pull request can't add or widen it."""
    for number, f in sorted(d.decision_files.items()):
        before = d.blob(d.base, f)
        if before is not None and before == d.blob("HEAD", f) and names(what_changed(d.text("HEAD", f)), grant.grant):
            return number
    return None


def _taken_back(d: Diff, grant: StandingGrant) -> str | None:
    """The cited decision that would have been the standing grant (_standing_grant) but another decision
    replaces, for the finding to name (R041)."""
    for number, f in sorted(d.cited_files.items()):
        before = d.blob(d.base, f)
        if (
            number in d.replaced
            and before is not None
            and before == d.blob("HEAD", f)
            and names(what_changed(d.text("HEAD", f)), grant.grant)
        ):
            return number
    return None


def _touches(d: Diff, grant: StandingGrant) -> list[str]:
    """The files of `grant` this pull request changes, at either end."""
    return [rel for rel in d.paths if rel in grant.files]


# GitHub commits on a bot's behalf as this account when the bot works through the API (and signs them).
WEB_FLOW = "web-flow"


def _not_the_bots(d: Diff, grant: StandingGrant) -> str | None:
    """None when every commit of the pull request is the bot's (R060, R063): GitHub's API lists exactly the
    commits from the merge base to the pull request's head, each with the bot's login as the author, the bot
    or GitHub's web-flow as the committer, and a signature GitHub verified (so the names can't be borrowed).
    Otherwise what isn't, for the message. Unreadable or unverifiable counts as not the bot's."""
    commits = d.pr_commits
    head = api_text(d.pr, "head", "sha")
    if not commits or not head:
        return "CI couldn't read the pull request's commits from GitHub, so it can't tell whose they are"
    ours = set(d.git.text("rev-list", f"{d.base}..{head}").split())
    listed = {api_text(c, "sha") for c in commits}
    if not ours or listed != ours:
        return (
            f"GitHub lists {len(listed)} commit(s) and the branch has {len(ours)} since the merge base, so CI "
            "can't tell they are all the bot's"
        )
    for c in commits:
        author, committer = api_text(c, "author", "login"), api_text(c, "committer", "login")
        verified = api_field(c, "commit", "verification", "verified") is True
        if author != grant.author or committer not in (grant.author, WEB_FLOW) or not verified:
            sha = api_text(c, "sha")[:12] or "?"
            unsigned = "" if verified else ", not signed as GitHub verifies it"
            return (
                f"commit {sha} isn't {grant.author}'s alone (author {author or 'unknown'}, "
                f"committer {committer or 'unknown'}{unsigned})"
            )
    return None


def _check_pins(d: Diff, grant: StandingGrant) -> tuple[set[str], set[str], list[str]]:
    """R052, unchanged: the action pins pass once the manifest records the move under the standing decision
    (accept_edit.py on Renovate's branch); the owner merges each one (R063)."""
    number = _standing_grant(d, grant)
    if number is None:
        return set(), set(), []
    head = _manifest(d, "HEAD")[0] or {}
    handled: set[str] = set()
    recorded: set[str] = set()
    out: list[str] = []
    own = "ask the owner for a decision that names {rel}, or leave {rel} as it was but for the pins"
    for c in d.changes:
        rel = c.new
        if c.status != "M" or rel is None or rel != c.old or rel not in grant.files:
            continue  # added, deleted, renamed or not listed: the usual rules
        if d.git.mode(d.base, rel) != d.git.mode("HEAD", rel):
            continue
        handled.add(rel)
        why = pins.other_change(d.text(d.base, rel), d.text("HEAD", rel))
        if why is not None:
            what = f"the change does more than move action pins ({why}), so standing decision {number} doesn't cover it"
            out.append(broken("R-GUARDS", rel, None, what, own.format(rel=rel)))
            continue
        entry = head.get(rel) or {}
        data = d.blob("HEAD", rel) or b""
        if entry.get("sha256") != pins.digest(data, entry.get("hash")) or entry.get("decision") != number:
            what = f"the action pins moved, and {MANIFEST} doesn't record it under the standing decision {number}"
            fix = (
                f"on this branch run python3 tools/guard/wrappers/accept_edit.py {rel} --decision {number}, "
                f"then commit {MANIFEST} and push"
            )
            out.append(broken("R-GUARDS", rel, None, what, fix))
            continue
        recorded.add(rel)
    return handled, recorded, out


def _check_unattended(d: Diff, grant: StandingGrant) -> tuple[set[str], list[str]]:
    """R058, R060, R063: a bot's version or digest bump, which merges with nobody there. The manifest's hash
    of these files leaves the versions and digests out, so nothing is recorded; instead this pull request
    must change nothing but that kind in the grant's files and its lockfiles (the diff check), cite the base's
    standing decision for it, and every commit in it must be the bot's (the author check, independent)."""
    rule = "R-GUARDS"
    number = _standing_grant(d, grant)
    noun = pins.noun(grant.kind, grant.image)
    moved = pins.moved(grant.kind, grant.image)
    own = f"ask the owner for a decision that names {{rel}}, or leave {{rel}} as it was but for the {noun}"
    handled: set[str] = set()
    out: list[str] = []
    allowed = {*grant.files, *grant.lockfiles}
    listed = ", ".join([*grant.files, *grant.lockfiles])
    for rel in d.paths:
        if rel not in allowed:
            handled.add(rel)
            what = f"a bot pull request with {moved} may change only {listed}, and this one changes {rel} too"
            fix = f"leave {rel} out of this pull request; change it in one of its own, with its own decision"
            out.append(broken(rule, rel, None, what, fix))
    foreign: str | None = None
    for c in d.changes:
        rel = c.new
        if rel is None or rel not in grant.files:
            continue
        handled.add(rel)
        if c.status != "M" or rel != c.old or d.git.mode(d.base, rel) != d.git.mode("HEAD", rel):
            what = f"the pull request adds, removes, renames or changes the mode of {rel}, which is more than {moved}"
            out.append(broken(rule, rel, None, what, own.format(rel=rel)))
            continue
        why = pins.other_for(grant.kind, d.text(d.base, rel), d.text("HEAD", rel), grant.image)
        if why is not None:
            what = f"the change does more than move {moved} ({why}), so no standing decision covers it"
            route = pins.fix_for(grant.kind)
            out.append(
                broken(rule, rel, None, what, f"{route}; or {own.format(rel=rel)}" if route else own.format(rel=rel))
            )
            continue
        if number is None:
            what = f"the {noun} moved, and the pull request names no standing decision for them on the base branch"
            fix = f"name the standing decision whose `- What changed:` names `{grant.grant}` in the Decision section"
            took_back = _taken_back(d, grant)
            if took_back is not None:  # the owner took the standing grant back (R041)
                replaced, fix = was_replaced(took_back, d.replaced)
                what = f"the {noun} moved, and {replaced}, so it doesn't merge unattended"
            out.append(broken(rule, rel, None, what, fix))
            continue
        if foreign is None:
            foreign = _not_the_bots(d, grant) or ""
        if foreign:
            what = f"the {noun} moved, but {foreign}, so it can't merge unattended under standing decision {number}"
            fix = (
                "leave Renovate's branch to Renovate (its rebase box drops other commits), or ask the owner for a "
                f"decision that names {rel}"
            )
            out.append(broken(rule, rel, None, what, fix))
    return handled, out


def check_standing(d: Diff) -> tuple[set[str], set[str], list[str]]:
    """R052, R058, R060, R063: (files the standing grants answer for, files recorded under one, findings)."""
    touched = [g for g in d.grants if d.bots(g) and _touches(d, g)]
    if len(touched) > 1:  # one bot pull request, two kinds: refused whole
        kinds = " and ".join(pins.covers(g.kind, g.image) for g in touched)
        what = f"this bot pull request changes {kinds}; each standing grant covers a pull request of its own kind only"
        fix = (
            "split it: one pull request per kind (the bot's settings keep the kinds apart), each under its own "
            "standing decision"
        )
        found = [(rel, broken("R-GUARDS", rel, None, what, fix)) for g in touched for rel in _touches(d, g)]
        return {rel for rel, _ in found}, set(), [finding for _, finding in found]
    if not touched:
        return set(), set(), []
    grant = touched[0]
    if grant.kind == "action_pins":
        return _check_pins(d, grant)
    handled, out = _check_unattended(d, grant)
    return handled, set(), out


def _manifest_records_only(d: Diff, recorded: set[str]) -> bool:
    """The manifest's change is only the new hash and decision of the files in `recorded`."""
    try:
        before = json.loads(d.blob(d.base, MANIFEST) or b"")
        after = json.loads(d.blob("HEAD", MANIFEST) or b"")
    except (ValueError, UnicodeDecodeError):
        return False
    if not recorded or not isinstance(before, dict) or not isinstance(after, dict):
        return False
    files_before, files_after = before.get("files"), after.get("files")
    if not isinstance(files_before, dict) or not isinstance(files_after, dict):
        return False
    if {k: v for k, v in before.items() if k != "files"} != {k: v for k, v in after.items() if k != "files"}:
        return False
    if set(files_before) != set(files_after):
        return False
    for rel, entry in files_after.items():
        was = files_before[rel]
        if rel in recorded and isinstance(entry, dict) and isinstance(was, dict):
            entry = {k: v for k, v in entry.items() if k not in ("sha256", "decision")}
            was = {k: v for k, v in was.items() if k not in ("sha256", "decision")}
        if entry != was:
            return False
    return True


# --- switching on a never the owner gave (R071.1) ------------------------------------------------------


def _setup(d: Diff, rev: str) -> str | None:
    """The text of decision 0001 at `rev`; None when there isn't exactly one, or another decision replaces it."""
    files = d.git.names(rev, DECISIONS)
    ours = [n for n in files if (m := DECISION_FILE.fullmatch(n)) and m.group(1) == interview.SETUP]
    if len(ours) != 1 or interview.SETUP in d.replaced:
        return None
    data = d.blob(rev, f"{DECISIONS}/{ours[0]}")
    return data.decode("utf-8", errors="replace") if data is not None else None


def _json_at(d: Diff, rev: str, rel: str) -> Any:
    """The JSON file at `rev`, None when it can't be taken at its word (interview.strict_json)."""
    try:
        return interview.strict_json(d.blob(rev, rel))
    except interview.Unreadable:
        return None


def _same_mode(d: Diff, rel: str) -> bool:
    return d.git.mode(d.base, rel) == d.git.mode("HEAD", rel)


def _not_given(d: Diff, row: dict[str, Any]) -> str | None:
    """Why 0001 isn't the yes for this new `activated` row, read from the merge base and from the base branch
    as it is now; None when it is."""
    if set(row) != interview.ROW_KEYS or not all(isinstance(v, str) for v in row.values()):
        return "isn't the row make rule-activate writes (a rule, a target and the decision)"
    for rev in dict.fromkeys(r for r in (d.base, d.tip) if r):
        why = interview.why_not_covered(_json_at(d, rev, PROFILE), _setup(d, rev), row["rule"], row["target"])
        if why is not None:
            return f"isn't covered by it: {why}"
    return None


def _listed_after(before: Any, profile: dict[str, Any], rules: set[str]) -> Any:
    """The rule list tools/rules.py writes once `rules` have the targets `profile` activates."""
    if not isinstance(before, list):
        return None
    nevers = {n["id"]: n for n in profile["nevers"] if isinstance(n, dict) and n.get("id") in rules}
    out: list[Any] = []
    for entry in before:
        rule = entry.get("id") if isinstance(entry, dict) else None
        if isinstance(rule, str) and rule in nevers:
            done = {r["target"] for r in profile["activated"] if r["rule"] == rule}
            waiting = [t for t in interview.targets(nevers[rule]) if t not in done]
            entry = {**entry, "state": "active", "waiting": waiting}
        out.append(entry)
    return out


def check_activation(d: Diff) -> tuple[set[str], list[str]]:
    """R071.1: (the files an activation under 0001 answers for, findings). The profile only gains rows for
    nevers the owner gave; the files `make rule-activate` derives from them hold exactly what it writes."""
    if PROFILE not in d.paths:
        return set(), []
    before, after = _json_at(d, d.base, PROFILE), _json_at(d, "HEAD", PROFILE)
    out: list[str] = []
    for row in interview.claims(before, after):
        why = _not_given(d, row)
        if why is not None:
            what = f"the new `activated` row for {row.get('rule')} cites decision {interview.SETUP}, but it {why}"
            out.append(broken("R-GUARDS", PROFILE, None, what, FIX_ACTIVATE))
    if out:
        return {PROFILE}, out  # a finding already: the usual one would say less
    rows = interview.added_rows(before, after)
    if rows is None or not _same_mode(d, PROFILE):
        return set(), []
    handled = {PROFILE}
    expected = _json_at(d, d.base, MANIFEST)
    files = expected.get("files") if isinstance(expected, dict) else None
    if not isinstance(files, dict):
        return handled, []
    wanted = _listed_after(_json_at(d, d.base, RULES_JSON), after, {r["rule"] for r in rows})
    listed = _json_at(d, "HEAD", RULES_JSON)
    if listed is not None and interview.canonical(listed) == interview.canonical(wanted) and _same_mode(d, RULES_JSON):
        handled.add(RULES_JSON)
        if isinstance(files.get(RULES_JSON), dict):
            entry = {k: v for k, v in files[RULES_JSON].items() if k != "decision"}
            files[RULES_JSON] = {**entry, "sha256": pins.digest(d.blob("HEAD", RULES_JSON) or b"", None)}
    for rule in sorted({r["rule"] for r in rows}) if d.planted_never else ():
        assert d.planted_never is not None
        capability = next(n["capability"] for n in after["nevers"] if isinstance(n, dict) and n.get("id") == rule)
        rel, text = d.planted_never.file(rule, capability)
        if d.blob("HEAD", rel) == text.encode() and d.git.mode("HEAD", rel) == "100644":
            handled.add(rel)
            files[rel] = {"kind": "owned", "mode": "644", "sha256": pins.digest(text.encode(), None)}
    now = _json_at(d, "HEAD", MANIFEST)
    if now is not None and interview.canonical(now) == interview.canonical(expected) and _same_mode(d, MANIFEST):
        handled.add(MANIFEST)
    return handled, []


def check_guards(d: Diff) -> list[str]:
    rule = "R-GUARDS"
    if rule not in d.rules.on:
        return []
    head, why = _manifest(d, "HEAD")
    if head is None:
        fix = f"restore it from the base branch (git checkout <base> -- {MANIFEST}) or re-render the repo"
        return [
            broken(
                rule,
                MANIFEST,
                None,
                f"{MANIFEST} {why}, so guard files can't be checked",
                fix,
            )
        ]
    base = _manifest(d, d.base)[0] or {}
    handled, recorded, out = check_standing(d)
    if recorded and _manifest_records_only(d, recorded):
        handled.add(MANIFEST)
    switched, found = check_activation(d)
    handled |= switched
    out += found
    if not d.rules.guard_files:
        what = "the stack lists no guard files ([guard] files), so R-GUARDS can't tell which files are the guard's"
        fix = f"restore it from the base branch (git checkout <base> -- {STACK}) or re-render the repo"
        out.append(broken(rule, STACK, None, what, fix))
    for rel in d.paths:
        if rel in handled:
            continue
        now, was = head.get(rel), base.get(rel)
        kind_was, kind_now = (was or {}).get("kind"), (now or {}).get("kind")
        guarded = _at_top(rel, d.rules.guard_files) or _match(rel, d.rules.guard_paths)
        if kind_was == "owned" and kind_now != "owned":  # the base's manifest says what a file is
            if not d.decided:
                what = f"{MANIFEST} no longer lists this owned file as owned"
                fix = f"restore its entry in {MANIFEST}; to give the file up, ask the owner and name their decision"
                out.append(_undecided(d, rule, rel, what, fix))
            continue
        if kind_was == "seeded" and kind_now == "seeded":
            continue  # the team's file since init
        if kind_now != "owned" and not ({kind_was, kind_now} & {"vendored"}) and not guarded:
            continue
        if kind_now == "owned" and now is not None:
            data = d.blob("HEAD", rel)
            if data is None:
                what = f"an owned file is deleted (or isn't a plain file), but {MANIFEST} still lists it"
                fix = "restore it from the base branch; to drop it, ask the owner and re-render with their decision"
                out.append(broken(rule, rel, None, what, fix))
                continue
            mode = _git_mode(d.git.mode("HEAD", rel))
            form = (was or now).get("hash")  # R063: the base's form, so a pull request can't loosen its own hash
            if pins.digest(data, form) != now.get("sha256") or ("mode" in now and mode != now.get("mode")):
                what = f"an owned file changed, but its hash in {MANIFEST} didn't"
                fix = (
                    f"record the owner's yes: python3 tools/guard/wrappers/accept_edit.py {rel} --decision NNNN, "
                    f"commit {MANIFEST} too, and name NNNN in the PR's Decision section"
                )
                out.append(broken(rule, rel, None, what, fix))
                continue
            needed = now.get("decision")
            if form and was is not None and now == was and not guarded:
                # R063: only what the hash leaves out moved (versions, digests); R-COOLDOWN judges those. The
                # entry is as the base has it, so a decision it names was for an earlier, merged edit.
                continue
            if isinstance(needed, str):
                if needed in d.replaced:  # the owner took that yes back (R041)
                    replaced, fix = was_replaced(needed, d.replaced)
                    what = f"{replaced}, and {MANIFEST} records this edit under {needed}"
                    fix += f"; record the edit under the one you cite (accept_edit.py {rel} --decision NNNN)"
                    out.append(broken(rule, rel, None, what, fix))
                elif needed in d.standing:
                    what = (
                        f"{MANIFEST} records this edit under decision {needed}, a standing grant for a bot, "
                        "which covers only that bot's own pull requests that change nothing but its one kind"
                    )
                    out.append(broken(rule, rel, None, what, FIX_DECISION_FOR.format(path=rel)))
                elif needed not in d.decisions:
                    what = f"{MANIFEST} records this edit under decision {needed}, which the PR doesn't name"
                    if needed in d.cited:
                        what = f"decision {needed} isn't in {DECISIONS}/ with the owner's words"
                    out.append(
                        broken(
                            rule,
                            rel,
                            None,
                            what,
                            f"name decision {needed} in the PR's Decision section",
                        )
                    )
                elif d.merged(d.decision_files[needed]):
                    what = f"decision {needed} is already on the base branch, so it was the yes for an earlier change"
                    out.append(broken(rule, rel, None, what, FIX_DECISION_FOR.format(path=rel)))
                continue
        if not d.decided:
            what = "a guard file changed and the PR's Decision section names no decision for it"
            out.append(_undecided(d, rule, rel, what, FIX_DECISION_FOR.format(path=rel)))
    return out


def _undecided(d: Diff, rule: str, rel: str, what: str, fix: str) -> str:
    """The finding for a file no cited decision is for: when a cited one would have been but another
    decision replaces it, say so and name that one (R041)."""
    took_back = d.replaced_for(rel)
    if took_back is None:
        earlier = d.named_before(rel)
        if earlier is not None:
            what += f": decision {earlier} is already on the base branch, so it was the yes for an earlier change"
        return broken(rule, rel, None, what, fix)
    replaced, cite = was_replaced(took_back, d.replaced)
    return broken(rule, rel, None, f"{what}: {replaced}", cite)


# The diff checks, in order. Each takes the Diff and returns broken(...) blocks.
CHECKS: tuple[Callable[[Diff], list[str]], ...] = (
    check_tests,
    check_generated,
    check_immutable,
    check_locks,
    check_ask,
    check_guards,
)


def run(
    top: Path, base: str, body: str, pr: Mapping[str, Any] | None = None, api: Api | None = None
) -> tuple[list[str], int]:
    git = Git(top)
    start = merge_base(git, base)
    head = _config_at(git, "HEAD", required=True)
    at_base: Config | None = None
    try:
        at_base = _config_at(git, start, required=False)
        configs = [c for c in (at_base, head) if c]
    except CantCheck as e:  # a base that can't be read: the PR fixing it is checked by its own rules
        print(f"ci.py: {e.what}; checking with HEAD's rules only.", file=sys.stderr)
        configs = [head] if head else []
    tip = git.text("rev-parse", "-q", "--verify", f"{base}^{{commit}}").strip()
    d = Diff(
        git,
        start,
        changes(git, start),
        joined(configs),
        visible(body),
        tip=tip,
        grants=at_base.standing if at_base else (),  # a grant only as the base has it
        planted_never=at_base.planted_never if at_base else None,
        pr=dict(pr or {}),
        api=api,
    )
    return [finding for check in CHECKS for finding in check(d)], len(d.changes)


# --- the command -------------------------------------------------------------------------------------


PARSER = argparse.ArgumentParser(
    prog="ci.py",
    description="Check a pull request's whole diff for R-TESTS, R-GEN, R-MIGR, R-LOCK, R-ASK and R-GUARDS.",
)
PARSER.add_argument(
    "--base",
    help="the branch or commit the PR goes into (default: the pull_request event's base)",
)
PARSER.add_argument(
    "--pr-body",
    help="a file holding the PR's body (default: the pull_request event's body)",
)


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
            f"the PR body file {raw} can't be read ({type(e).__name__})",
            "pass a file that exists",
        ) from None


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    environ: Mapping[str, str] | None = None,
    api: Api | None = None,
) -> int:
    args = PARSER.parse_args(argv)
    environ = os.environ if environ is None else environ
    api = gh_api(environ) if api is None else api
    try:
        top = paths.repo_top((root or Path.cwd()).resolve())
        if top is None:
            raise CantCheck("this isn't inside a git repo", "run it from the repo's folder")
        pr = _event(environ)
        base = args.base if args.base is not None else (pr.get("base") or {}).get("sha")
        if not isinstance(base, str):
            raise CantCheck(
                "there's no base to compare with: no --base and no pull_request event",
                FIX_BASE,
            )
        if args.pr_body is not None:
            body = _read_body(args.pr_body)
        else:
            body = pr.get("body") if isinstance(pr.get("body"), str) else ""
        findings, count = run(top, base, body or "", pr, api)
    except CantCheck as e:
        print(f"ci.py can't check this change: {e.what}.\nFix: {e.fix}.", file=sys.stderr)
        return 2
    if findings:
        print("\n\n".join(findings))
        print(
            f"\nci.py: {len(findings)} finding(s) in {count} changed file(s).",
            file=sys.stderr,
        )
        return 1
    print(f"ci.py: nothing found in {count} changed file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
