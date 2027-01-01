"""`make health`: is the setup still true? A level (1-3 in v0), a score by area, and a worst-first list where
every finding says what's wrong, where, and the fix. No AI, standard library only.

    run.py       the command: `make health [ONLY=<check>] [MIN_LEVEL=<n>] [SEEN=1]`
    model.py     a finding, a check's result, the report; the level and the area scores
    registry.py  @check(id, area, level) and the runner
    repo.py      the repo being checked: its root, its files, and commands run in it
    since.py     what was merged into main since the owner last looked, and the owner's mark
    output.py    the text and JSON reports
    nightly.py   the nightly run: every check, the audit, and once a week health itself
    report_issue.py  the GitHub issue each of the three gets while it isn't right
    cleanup.py   the command: `make cleanup`, what is left over; it removes nothing
    leftovers.py what it lists: code, packages, routes, old notes, branches, databases
    reach.py     which code the app can get at, from what it runs by itself
    checks/      the checks, one file per area; each file registers its own

Written by Rekha; this folder is Rekha's (owned): change it with a decision, or re-render.
"""
