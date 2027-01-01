"""What waits for the owner, listed and never part of a level: notes and questions nobody has sorted, things made
outside the repo and still there, plans that need a
recheck, later actions that need a person, and what was merged since the owner last looked.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import re

from health import gitread, proof, since
from health.model import Finding, Status
from health.registry import check
from health.repo import CantCheck, Repo

LEARNED, PARKED, PLANS = "docs/handoffs/learned.md", "docs/parked.md", "docs/plans/active"
CLEANUP = "docs/cleanup.md"
LATER_S, UNKNOWN = 60, "outcome_unknown"
TEXT = 300  # characters of a pick or an action shown
READ = "read it; if you don't agree, tell your agent what to change"
SEEN = (
    "read the ones below. When you have read everything listed here, run `make health SEEN=1` yourself in a terminal: "
    "from then on only newer ones are listed"
)


def _line(id_: str, what: str, where: str, fix: str, status: Status = "info") -> Finding:
    return Finding(id_, id_.split(".")[0], None, status, what, where, fix)


def _text(repo: Repo, rel: str) -> str:
    try:
        return (repo.root / rel).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _number(n: int, one: str, many: str = "") -> str:
    return f"{n} {one if n == 1 else many or one + 's'}"


# --- notes and questions ---------------------------------------------------------------------------------------------


@check("knowledge.learned", "knowledge", None)
def learned(repo: Repo) -> list[Finding]:
    n = sum(1 for line in _text(repo, LEARNED).splitlines() if re.match(r"[-*+] \s*\S", line))
    if not n:
        return []
    what = (
        f"{_number(n, 'lesson')} from earlier work {'waits' if n == 1 else 'wait'} to become a check, a trap or nothing"
    )
    return [_line("knowledge.learned", what, LEARNED, "ask your agent to sort the list with you")]


@check("knowledge.parked", "knowledge", None)
def parked(repo: Repo) -> list[Finding]:
    rows = [s for line in _text(repo, PARKED).splitlines() if (s := line.strip()).startswith("|")][2:]
    if not rows:
        return []
    days = sorted(re.findall(r"\b\d{4}-\d{2}-\d{2}\b", "\n".join(r.rstrip("| ").rsplit("|", 1)[-1] for r in rows)))
    oldest = f", the oldest since {days[0]}" if days else ""
    what = f"{_number(len(rows), 'question')} you put off {'is' if len(rows) == 1 else 'are'} still open{oldest}"
    return [_line("knowledge.parked", what, PARKED, "answer the ones you can, and tell your agent")]


@check("knowledge.cleanup", "knowledge", None)
def cleanup(repo: Repo) -> list[Finding]:
    """What was made outside the repo for a while, and is past the day it was to be gone by, or has no such day."""
    out = []
    for line in _text(repo, CLEANUP).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|") or len(cells) < 4 or cells[0] == "What it is" or not cells[0].strip("-: "):
            continue
        name, place = cells[0][:TEXT], cells[1][:TEXT] or "it doesn't say where"
        day = re.search(r"\b\d{4}-\d{2}-\d{2}\b", cells[-1])
        if day and day.group() >= repo.today.isoformat():
            continue
        late = f"was to be gone by {day.group()}" if day else "has no day it is to be gone by"
        fix = "remove it, or have your agent do it with your yes, then take its row out; or write a later day"
        out.append(_line("knowledge.cleanup", f"“{name}” ({place}) {late}", CLEANUP, fix))
    return out


# --- the feature plans -----------------------------------------------------------------------------------------------


@check("knowledge.plans", "knowledge", None)
def plans(repo: Repo) -> list[Finding]:
    """Open feature plans whose "passing" items may not hold any more: the code of their modules changed since the
    commit they were last verified at, that commit is gone, or an item is only ever rechecked by hand."""
    id_, tool = "knowledge.plans", repo.tool("tools/plan.py")
    out: list[Finding] = []
    for path in tool.active_plans(repo.root):
        plan = tool.read(path, repo.root)
        passing = [r.cells[0] for r in plan.table("Acceptance") if len(r.cells) > 2 and r.cells[2] == "passing"]
        value = plan.value("Last verified commit")
        fix = f"tell your agent to run `make plan-resume NAME={path.stem}` before it goes on"
        if not passing:
            continue
        title = f"the plan “{path.stem}” counts {_number(len(passing), 'item')} as done"
        sha = value.split(" ", 1)[0]
        if not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            out.append(_line(id_, f"{title}, and says no commit they were checked at", plan.rel, fix))
            continue
        folders = [f"{repo.stack.MODULES}/{m}" for m in plan.items("Modules") if re.fullmatch(r"[a-z][a-z0-9_]*", m)]
        log = gitread.git(repo, "log", "--format=%H", f"{sha}..HEAD", "--", *folders, *_screens(repo))
        if log is None:
            out.append(_line(id_, f"{title}, checked at a commit ({sha}) that isn't here any more", plan.rel, fix))
        elif n := len(log.split()):
            what = f"{title}, and {_number(n, 'change')} came after they were last checked ({sha})"
            out.append(_line(id_, what, plan.rel, fix))
        by_hand = re.search(r"to recheck by hand: ([^;()]+)\)", value)
        if by_hand and by_hand.group(1).strip() != "none":
            what = f"{title}; no test proves {by_hand.group(1).strip()}, so a person rechecks it by hand"
            out.append(_line(id_, what, plan.rel, "ask your agent to show you these in the app"))
    return out


def _screens(repo: Repo) -> list[str]:
    """The sides of the app that aren't the modules': their code belongs to every plan."""
    folders = [s["folder"] for s in repo.stack.SIDES.values()]
    return [f"{f}/src" for f in folders if not f"{repo.stack.MODULES}/".startswith(f"{f}/")]


# --- later actions ---------------------------------------------------------------------------------------------------


@check("jobs.later-actions", "jobs", None)
def later_actions(repo: Repo) -> list[Finding]:
    """The later actions in this computer's own database that need a person, or have waited for over a day."""
    id_ = "jobs.later-actions"
    command = repo.stack.STACK["run"].get("later")
    if not command:
        return [_line(id_, "this repo has no later actions", "tools/stack.toml", "nothing to do", "na")]
    where = "this computer's own database"
    try:
        python = proof.python_of(repo)
    except CantCheck as exc:
        return [_line(id_, f"the later actions couldn't be listed: {exc.what}", exc.where, exc.fix, "na")]
    argv = [python, *command[3:]] if command[:3] == ["uv", "run", "python"] else command
    done = repo.run(argv, LATER_S, env=proof.test_env(repo))
    try:
        said = json.loads(done.stdout)
        person, late = [dict(r) for r in said["person"]], int(said["waiting_over_a_day"])
    except (ValueError, KeyError, TypeError):
        what = "the later actions couldn't be listed: this computer's database isn't running, or has no tables yet"
        return [_line(id_, what, where, "run `make dev` once, then `make health ONLY=later-actions`", "na")]
    out: list[Finding] = []
    for r in sorted(person, key=lambda r: r.get("last_error") != UNKNOWN):
        unknown, number = r.get("last_error") == UNKNOWN, r.get("id")
        ended = "may or may not have happened" if unknown else f"didn't work ({r.get('last_error') or 'no reason'})"
        what = f"later action {number} ({r.get('name')}, {str(r.get('key'))[:60]}) {ended}, and waits for a person"
        fix = (
            f"look at the other service first; then `make later DONE={number}` if it happened, or "
            f"`make later RETRY={number}{' CHECKED=1' if unknown else ''}` if it didn't"
        )
        out.append(_line(id_, what, where, fix))
    if late:
        what = f"{_number(late, 'later action')} {'has' if late == 1 else 'have'} waited for more than a day"
        out.append(_line(id_, what, where, "start the background worker (`make worker`)"))
    return out


# --- what was merged since the owner last looked ---------------------------------------------------------------------


@check("knowledge.decisions-merged", "knowledge", None)
def decisions_merged(repo: Repo) -> list[Finding]:
    """Each decision merged since the owner's mark: its number, title, modules and the commit that merged it. One the
    owner may have read before is listed again when it was changed or taken out."""
    id_ = "knowledge.decisions-merged"
    try:
        part = since.since(repo)
        merged = since.decisions(repo, part)
    except CantCheck as exc:
        return [_line(id_, exc.what, exc.where, exc.fix, "na")]
    tool = repo.tool("tools/decision.py")
    out: list[Finding] = []
    count = {0: "no decision was", 1: "a decision was"}.get(len(merged), f"{len(merged)} decisions were")
    if part.why:
        what = f"{count} merged into {part.ref}; decisions and agents' picks are listed for the last {since.DAYS} days"
        fix = SEEN if merged else "nothing to do"
        out.append(_line(id_, f"{what}: {part.why}", part.ref, fix))
    elif merged:
        out.append(_line(id_, f"{count} merged into {part.ref} {part.said.split(' (')[0]}", part.ref, SEEN))
    for m in merged:
        data = gitread.blob(repo, part.tip, m.file) or gitread.blob(repo, f"{m.commit}^", m.file) or b""
        d = tool.parse(m.file.rsplit("/", 1)[-1], data, part.ref)
        about = f" (about {', '.join(d.modules)})" if d.modules else ""
        what = f"decision {d.id}, “{d.title or m.file}”{about}{f', was {m.how}' if m.how else ''}"
        out.append(_line(id_, what, f"{m.file}, {m.how or 'merged'} on {m.day} by {m.commit[:10]}", READ))
    repo.listed.add(since.DECISIONS)
    return out


@check("knowledge.agents-picks", "knowledge", None)
def agents_picks(repo: Repo) -> list[Finding]:
    """What agents chose where the spec didn't say (R068), on the spec pages since the owner's mark."""
    id_ = "knowledge.agents-picks"
    try:
        part = since.since(repo)
        found = since.picks(repo, part)
    except CantCheck as exc:
        return [_line(id_, exc.what, exc.where, exc.fix, "na")]
    repo.listed.add(since.PICKS)
    if not found:
        return []
    times = "once" if len(found) == 1 else f"{len(found)} times"
    what = f"an agent chose for you {times} where the spec didn't say, {part.said.split(' (')[0]}"
    return [_line(id_, what, part.ref, SEEN)] + [
        _line(id_, f"an agent chose this where the spec didn't say ({label or 'undated'}): {_short(text)}", file, READ)
        for file, label, text in found
    ]


def _short(text: str) -> str:
    return (text if len(text) <= TEXT else text[: TEXT - 1].rstrip() + "…") or "it doesn't say what"
