"""What was merged since the owner last looked (R056, R068): the decisions, and the picks agents made where the spec
didn't say.

    since(repo) -> Since             the part of main's history to list, and why that part
    decisions(repo, part)            [Merged]: each decision file that part added, changed or took out, with the commit
    picks(repo, part)                [(file, label, text)]: the agent-default lines on the spec pages now and not before
    mark(repo) -> str | None         writes the owner's mark: the newest commit listed

The mark is a commit of main, not a decision's number: numbers aren't in merge order (two branches each take the next
free one, and the lower can merge later), so a number would hide a decision. It is kept outside the repo, in
~/.rekha/<this repo>/decisions-seen, and every working copy of the repo on this computer shares it. Only the owner
moves it: run.py, the agent's settings and the guard each refuse an agent. Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import hashlib
import os
import re
from dataclasses import dataclass, replace
from pathlib import Path

from health import gitread
from health.repo import CantCheck, Repo

FOLDER, SPEC = "docs/decisions", "docs/spec"
SEEN = "decisions-seen"
DAYS = 14
DECISIONS, PICKS = "decisions", "picks"  # what one run must have listed before the mark moves
# As plan.py writes it, and a little looser: a label typed another way is still listed. The template's own line,
# with YYYY-MM-DD in it, isn't a pick.
_PICK = re.compile(r"Current behaviour \(agent default\b([^)]*)\)\s*:?\s*(.*)", re.I)
_SHA = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


@dataclass(frozen=True)
class Since:
    ref: str  # "origin/main", or "main" in a repo that isn't pushed anywhere
    tip: str
    start: str | None  # listed after this commit; None: from the beginning
    said: str  # "since you marked them read, …" | "in the last 14 days"
    why: str = ""  # why the last 14 days stand in for the mark


@dataclass(frozen=True)
class Merged:
    file: str
    commit: str
    day: str
    how: str = ""  # "" for a new one | "changed" | "taken out"


def path(repo: Repo) -> Path:
    """The mark's file. The folder's name says which repo it is; the hash of its path keeps two repos apart."""
    common = (gitread.git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or "").strip()
    home = Path(common).resolve() if common else repo.root.resolve() / ".git"
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", home.parent.name if home.name == ".git" else home.name) or "repo"
    return Path.home() / ".rekha" / f"{name}-{hashlib.sha256(str(home).encode()).hexdigest()[:8]}" / SEEN


def since(repo: Repo) -> Since:
    return repo.once("since", lambda: _since(repo))


def main_branch(repo: Repo) -> str:
    branches = repo.guard_config.get("protected_branches")
    return str(branches[0]) if isinstance(branches, list) and branches else "main"


def _since(repo: Repo) -> Since:
    main = main_branch(repo)
    refs = {f"origin/{main}": f"refs/remotes/origin/{main}", main: f"refs/heads/{main}"}
    tips = {
        n: (gitread.git(repo, "rev-parse", "-q", "--verify", f"{r}^{{commit}}") or "").strip() for n, r in refs.items()
    }
    name = next((n for n, sha in tips.items() if sha), main)
    tip = tips[name]
    if not tip:
        raise CantCheck("git", f"there is no {main} branch here yet, so nothing is merged", "commit the setup first")
    line = [
        x.split(" ") for x in (gitread.git(repo, "log", "--first-parent", "--format=%H %ct", tip) or "").splitlines()
    ]
    days = {sha: datetime.datetime.fromtimestamp(int(at)).date() for sha, at in line}
    file = path(repo)
    try:
        said = file.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        why = "you haven't marked any as read yet"
    except (OSError, UnicodeDecodeError):
        why = f"your mark ({file}) can't be read"
    else:
        if _SHA.fullmatch(said) and said in days:
            return Since(name, tip, said, f"since you marked them read (up to {said[:10]}, {days[said].isoformat()})")
        why = f"the commit you marked as read isn't in {name}'s history any more, so older ones may be missing here"
    cut = repo.today - datetime.timedelta(days=DAYS)
    # From the oldest commit that is young enough: a merge with an old date (its maker's clock sets it) hides nothing
    # merged before it.
    shas = list(days)
    young = max((n for n, day in enumerate(days.values()) if day >= cut), default=-1)
    start = shas[young + 1] if young + 1 < len(shas) else None
    return Since(name, tip, start, f"in the last {DAYS} days", why)


def decisions(repo: Repo, part: Since) -> list[Merged]:
    span = f"{part.start}..{part.tip}" if part.start else part.tip
    text = gitread.git(
        repo,
        *("-c", "log.showRoot=true", "-c", "core.quotePath=true", "log", "--first-parent", "-m", "--no-renames"),
        *("--name-status", "--format=%x01%H %ct", span, "--", f"{FOLDER}/"),
    )
    if text is None:
        raise CantCheck("git", "git couldn't list what was merged", "run `git log` to read why")
    tool = repo.tool("tools/decision.py")
    newest: dict[str, tuple[str, Merged]] = {}
    added: dict[str, Merged] = {}
    for block in text.split("\x01")[1:]:  # newest first
        head, *lines = block.splitlines()
        sha, at = head.split(" ")
        for status, _, file in (line.partition("\t") for line in lines if line):
            if tool.decision_id(file) is None:
                continue
            one = Merged(file, sha, datetime.datetime.fromtimestamp(int(at)).date().isoformat())
            newest.setdefault(file, (status, one))
            if status == "A":
                added.setdefault(file, one)  # a file added twice keeps its last merge
    out = []
    for file, (status, last) in newest.items():
        if status == "D":
            out.append(replace(last, how="taken out"))
        else:
            out.append(added.get(file) or replace(last, how="changed"))
    return out


def picks(repo: Repo, part: Since) -> list[tuple[str, str, str]]:
    before = set(_labelled(repo, part.start)) if part.start else set()
    return [pick for pick in _labelled(repo, part.tip) if pick not in before]


def _labelled(repo: Repo, rev: str) -> list[tuple[str, str, str]]:
    listed = gitread.git(repo, "ls-tree", "-r", "--name-only", "-z", rev, "--", f"{SPEC}/")
    if listed is None:
        raise CantCheck("git", f"git couldn't read the spec pages at {rev[:10]}", "run `git log` to read why")
    files = [f for f in listed.split("\0") if f.endswith(".md") and "\n" not in f]
    out: list[tuple[str, str, str]] = []
    for file, data in zip(files, gitread.blobs(repo, [f"{rev}:{f}" for f in files]), strict=True):
        for line in (data or b"").decode("utf-8", "replace").splitlines():
            m = _PICK.search(line)
            if m and "YYYY" not in m.group(1):
                out.append((file, m.group(1).strip(" ,"), " ".join(m.group(2).split())))
    return out


def mark(repo: Repo) -> str | None:
    """The owner read what this run listed: the mark moves to the newest commit it listed up to. None when the run
    didn't list both the decisions and the picks to the end."""
    if not {DECISIONS, PICKS} <= repo.listed:
        return None
    part, file = since(repo), path(repo)
    file.parent.mkdir(parents=True, exist_ok=True)
    new = file.with_name(f"{SEEN}.new")
    new.write_text(part.tip + "\n", encoding="utf-8")
    os.replace(new, file)
    return part.tip
