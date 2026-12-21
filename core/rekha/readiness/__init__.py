"""The readiness score of a repo Rekha didn't set up: `rekha health --repo <path>` (docs/plans/v0.1/readiness.md).

    score(root) -> Report    the stack-neutral checks, plus the checks of every pack whose `detect` matches
    rekha_setup(path) -> str | None    why this folder takes Rekha's own health path instead, or None

Read only: nothing is written, no program is started (git included), nothing of the repo is imported, and no
network is used. The plugin's, never rendered into a repo.
"""

from __future__ import annotations

import fnmatch
import os
import re
import time
from pathlib import Path

from rekha.pack import Pack, load_pack
from rekha.readiness.checks import CHECKS, PACK_PART, manifests
from rekha.readiness.files import Folder, as_text, find_root
from rekha.readiness.report import Finding, Report, Result, Stack, outcome, worst_first

PROFILE, DRAFT = ".rekha/profile.json", ".rekha/profile.draft.json"
TIME_BUDGET_S = 60.0  # past this, the checks not yet done are "couldn't be checked", and the top lines say so


def rekha_setup(start: Path) -> str | None:
    """Why the folder isn't for the readiness score: Rekha set it up (or began to), from `start` up to its git root."""
    start = Path(os.path.abspath(start))
    root = find_root(start)
    for folder in (start, *start.parents):
        if os.path.lexists(folder / PROFILE):
            return (
                "this repo was set up by Rekha, so it has its own check: run `make health` in it "
                "(or /rekha:health, which runs that)"
            )
        if os.path.lexists(folder / DRAFT):
            return "a Rekha interview was started here and not finished: /rekha:init carries it on"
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
    for kind, rel in manifests(folder):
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
