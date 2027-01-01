"""The readiness score of a repo Rekha didn't set up: `rekha health --repo <path>` (docs/plans/v0.1/readiness.md).

    score(root) -> Report    the stack-neutral checks, plus the checks of every pack whose `detect` matches
    rekha_setup(path) -> Setup | None    the Rekha profile (or draft) this folder is under, up to its git root

Read only: nothing is written, no program is started (git included), nothing of the repo is imported, and no
network is used. The plugin's, never rendered into a repo.
"""

from __future__ import annotations

import fnmatch
import os
import re
import shlex
import time
from dataclasses import dataclass
from pathlib import Path

import rekha
from rekha.pack import Pack, load_pack
from rekha.readiness.checks import CHECKS, PACK_PART, manifests
from rekha.readiness.files import Folder, as_text, find_root
from rekha.readiness.report import Finding, Report, Result, Stack, outcome, worst_first

PROFILE, DRAFT = ".rekha/profile.json", ".rekha/profile.draft.json"
TIME_BUDGET_S = 60.0  # past this, the checks not yet done are "couldn't be checked", and the top lines say so


@dataclass(frozen=True)
class Setup:
    """A Rekha profile (`setup` "profile") or an unfinished interview ("draft") in `folder`."""

    setup: str
    folder: Path

    def message(self, mine: bool) -> str:
        if mine and self.setup == "profile":
            return (
                "this repo was set up by Rekha on this computer, so it has its own check: run `make health` in it "
                "(or /rekha:health, which runs that). The readiness score is for a repo Rekha didn't set up"
            )
        if mine:
            return "a Rekha interview was started here on this computer and not finished: /rekha:init carries it on"
        what = "a Rekha profile" if self.setup == "profile" else "an unfinished Rekha interview"
        shim = rekha.ROOT / "scripts" / "rekha"
        return (
            f"this folder has {what}, but this computer has no record that its owner set it up here: it may come "
            "from someone else, another computer or another folder, so nothing of it is run (its own checks run "
            "its own code). If you set it up with Rekha yourself, type this in your own terminal (a coding agent "
            f"is refused): {shlex.quote(str(shim))} health --mine {shlex.quote(str(self.folder))} "
            "and then ask for /rekha:health again"
        )


def rekha_setup(start: Path) -> Setup | None:
    """The Rekha profile (or unfinished interview) the folder is under, from `start` up to its git root, or None."""
    start = Path(os.path.abspath(start))
    root = find_root(start)
    for folder in (start, *start.parents):
        if os.path.lexists(folder / PROFILE):
            return Setup("profile", folder)
        if os.path.lexists(folder / DRAFT):
            return Setup("draft", folder)
        if folder == root:
            break
    return None


def _late(id_: str, area: str, level: int) -> Finding:
    return Finding(
        id_,
        area,
        level,
        "unknown",
        f"the score ran out of time ({TIME_BUDGET_S:.0f} s) before this check",
        "the whole repo",
        "score it again; if it runs out again, the repo is too big to score in one go",
    )


def _pack_findings(folder: Folder, packs: list[Pack]) -> tuple[list[Finding], list[Result]]:
    findings: list[Finding] = []
    results: list[Result] = []
    for pack in packs:
        for c in pack.readiness:
            id_ = f"{pack.name}.{c.id}"
            if folder.out_of_time():
                findings.append(_late(id_, "verify", c.level))
                results.append(Result(id_, "verify", c.level, "unknown"))
                continue
            held = False
            for pattern, text in c.any_of:
                held = _holds(folder, pattern, text)
                if held is not False:
                    break
            if held is None:
                findings.append(_late(id_, "verify", c.level))
                results.append(Result(id_, "verify", c.level, "unknown"))
                continue
            if held:
                results.append(Result(id_, "verify", c.level, "passed"))
                continue
            f = Finding(id_, "verify", c.level, "fail", c.what, c.where, c.fix)
            findings.append(f)
            results.append(Result(id_, "verify", c.level, "fail"))
    return findings, results


def _holds(folder: Folder, pattern: str, text: str | None) -> bool | None:
    """Whether a file the pattern names is in the repo (and holds `text`); None when time ran out first. Only the
    paths that start as the pattern does are looked at, and the time is asked at each; a file's text isn't kept."""
    if folder.out_of_time():
        return None
    if not any(c in pattern for c in "*?["):
        return folder.has(pattern) and (text is None or text in (as_text(folder.data(pattern)) or ""))
    for rel in folder.starting(re.split(r"[*?\[]", pattern, maxsplit=1)[0]):
        if folder.out_of_time():
            return None
        if fnmatch.fnmatchcase(rel, pattern) and (text is None or text in (as_text(folder.data(rel)) or "")):
            return True
    return False


def matching_packs(folder: Folder) -> list[Pack]:
    """Every pack in the plugin whose `detect` paths are all in the repo, by name."""
    import rekha

    packs = []
    for pack_toml in sorted((rekha.ROOT / "packs").glob("*/pack.toml")):
        pack = load_pack(rekha.ROOT, pack_toml.parent.name)
        if pack.detect and all(folder.has(p) for p in pack.detect):
            packs.append(pack)
    return packs


def score(root: Path) -> Report:
    folder = Folder(root)
    folder.deadline = time.monotonic() + TIME_BUDGET_S
    findings: list[Finding] = []
    results: list[Result] = []
    late = 0
    for c in CHECKS:
        if folder.out_of_time():
            got = [] if c.level is None else [_late(c.id, c.area, c.level)]
            late += bool(got)
        else:
            got = c.fn(folder)
        findings += got
        results.append(Result(c.id, c.area, c.level, outcome(got)))
    packs = matching_packs(folder)
    more, more_results = _pack_findings(folder, packs)
    findings += more
    results += more_results
    late += sum(r.outcome == "unknown" for r in more_results)
    if late:
        checks = f"{late} check{'' if late == 1 else 's'}"
        folder.notes.append(f"The score ran out of time ({TIME_BUDGET_S:.0f} s): {checks} couldn't be done.")
    stacks: dict[str, list[str]] = {}
    found, ran_out = manifests(folder)
    if ran_out:
        folder.notes.append("The score ran out of time before it found every stack, so some aren't named below.")
    for kind, rel in found:
        stacks.setdefault(kind.name, []).append(rel)
    covered = {name: pack.name for pack in packs for name in pack.readiness_stacks}
    return Report(
        folder=root.name or "/",
        findings=worst_first(findings),
        results=results,
        notes=list(folder.notes),
        stacks=[
            Stack(name, sorted(found), covered.get(name), [] if name in covered else list(PACK_PART))
            for name, found in sorted(stacks.items())
        ],
    )
