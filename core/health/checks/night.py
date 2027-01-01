"""The night run on this computer (tools/health/schedule.py, R099), listed and never part of a level.

Where GitHub's checks don't run on this repository, or it isn't on GitHub, nothing else runs every check on main at
night: then health says when the night run is off here. When it is on, it says how the last run went, and that it
stopped running when the last one is more than two days old. It reads only the files the night run writes
(.rekha/nightly): it never asks the computer's scheduler (`make nightly-status` does).

Where GitHub runs it, GitHub is asked when it last started one: a schedule stops there without a word.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from health import schedule
from health.checks.guards import remote, unchecked
from health.model import Finding
from health.registry import check
from health.repo import Repo

ID = "jobs.night-run"
WORKFLOW = ".github/workflows/nightly.yml"
START = "gh workflow run nightly.yml"


@check(ID, "jobs", None)
def night_run(repo: Repo) -> list[Finding]:
    needed = unchecked(repo) or remote(repo).kind == "none"
    said = schedule.finding(schedule.Place.of(repo.root), repo.today, needed)
    where = schedule.NIGHT
    if said is None and not needed:
        said, where = on_github(repo), WORKFLOW
    if said is None:
        return []
    what, fix = said
    return [Finding(ID, "jobs", None, "info", what, where, fix)]


def on_github(repo: Repo) -> tuple[str, str] | None:
    """That GitHub doesn't run the night run any more (what, fix). None also when GitHub doesn't say: then
    `guards.server-side` says why it can't be asked."""
    at = remote(repo)
    if at.kind != "github":
        return None
    known = _ask(repo, f"repos/{at.name}/actions/workflows/nightly.yml")
    if not known.get("state"):
        return None  # no answer, or not on main yet
    if known["state"] != "active":
        why = "after 60 days without a commit" if known["state"] == "disabled_inactivity" else "by hand, or by a rule"
        return f"GitHub has switched the night run off ({why}), so nothing checks main at night", _on()
    asked = _ask(repo, f"repos/{at.name}/actions/workflows/nightly.yml/runs?branch=main&per_page=30")
    runs = asked.get("workflow_runs")
    if not isinstance(runs, list):
        return None
    runs = [r for r in runs if isinstance(r, dict) and _day(r.get("created_at"))]
    done = [r for r in runs if r.get("conclusion") != "startup_failure"]
    newest = max(done, key=lambda r: str(r["created_at"]), default=None)
    look = "look at the repo's Actions page: Actions may be off, or the plan's minutes used up. Then start one with "
    if newest and newest.get("conclusion") == "failure" and _never_began(repo, at.name, newest.get("id")):
        what = f"GitHub starts the night run and stops it before its first step (last on {_day(newest['created_at'])})"
        return f"{what}, so nothing checks main at night", f"{look}`{START}`"
    alone = [r for r in done if r.get("event", "schedule") == "schedule"]
    last = max(alone, key=lambda r: str(r["created_at"]), default=None)
    by_hand = _day(newest["created_at"]) if newest and newest is not last else None
    if by_hand and (repo.today - by_hand).days <= 1:
        return None  # somebody has just switched it on again, or looked: the next night tells
    since = _day(last["created_at"]) if last else _day(known.get("created_at"))
    if since is None or (repo.today - since).days <= schedule.STALE_DAYS:
        return None
    if last:
        said = f"the last one it started by itself was on {since}"
    else:
        said = "it couldn't start any more" if runs else f"it hasn't run since it was added on {since}"
    return f"the night run has stopped on GitHub: {said}, so nothing checks main at night", f"{look}`{START}`"


def _never_began(repo: Repo, name: str, run: object) -> bool:
    """A run that ended before any step: no minutes left, or a bill to pay. No issue tells of it."""
    jobs = _ask(repo, f"repos/{name}/actions/runs/{run}/jobs").get("jobs")
    return isinstance(jobs, list) and bool(jobs) and not any(j.get("steps") for j in jobs if isinstance(j, dict))


def _on() -> str:
    return f"the owner switches it on again with `gh workflow enable nightly.yml`, then starts one with `{START}`"


def _ask(repo: Repo, path: str) -> dict[str, Any]:
    done = repo.run(["gh", "api", path], 60, env={"GH_REPO": None, "GH_HOST": None})
    try:
        said = json.loads(done.stdout) if done.returncode == 0 else {}
    except ValueError:
        return {}
    return said if isinstance(said, dict) else {}


def _day(text: object) -> date | None:
    try:
        return date.fromisoformat(str(text)[:10])
    except ValueError:
        return None
