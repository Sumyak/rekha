"""The night run on this computer (tools/health/schedule.py, R099), listed and never part of a level.

Where GitHub's checks don't run on this repository, or it isn't on GitHub, nothing else runs every check on main at
night: then health says when the night run is off here. When it is on, it says how the last run went, and that it
stopped running when the last one is more than two days old. It reads only the files the night run writes
(.rekha/nightly): it never asks the computer's scheduler (`make nightly-status` does).

Written by Rekha; standard library only.
"""

from __future__ import annotations

from health import schedule
from health.checks.guards import remote, unchecked
from health.model import Finding
from health.registry import check
from health.repo import Repo

ID = "jobs.night-run"


@check(ID, "jobs", None)
def night_run(repo: Repo) -> list[Finding]:
    needed = unchecked(repo) or remote(repo).kind == "none"
    said = schedule.finding(schedule.Place.of(repo.root), repo.today, needed)
    if said is None:
        return []
    what, fix = said
    return [Finding(ID, "jobs", None, "info", what, schedule.NIGHT, fix)]
