#!/usr/bin/env python3
"""The nightly run: the full set of checks, the dependency audit at the level's pace, and once a week `make health`.
What isn't right becomes a GitHub issue, one for each of the three; it closes when the same check passes again.

    uv run python tools/health/nightly.py [--weekly]
    python3 tools/health/nightly.py --not-started    the workflow's setup failed, so nothing was checked

    nightly-verify   `make verify-full`, every night
    nightly-audit    the audit (R-CVE): every night at High, weekly at Low, and at Medium on each pull request instead
    weekly-health    `make health MIN_LEVEL=3`, with --weekly
    nightly-setup    the run couldn't start

Exit 0 when everything passed; 1 when something failed, couldn't finish, or couldn't be told to GitHub. A repo that
isn't on GitHub gets the same run and the same exit code, and the result is only printed. .github/workflows/nightly.yml
runs it; docs/deploy.md says how to run it from a computer of your own. Nothing here fixes anything.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __package__ in (None, ""):
    # Run as a file: load `health` from this very folder, by location, as run.py does (it says why).
    import importlib.util

    _HERE = Path(__file__).resolve().parent
    sys.path[:] = [p for p in sys.path if Path(p or ".").resolve() not in (_HERE, _HERE.parent)]
    _SPEC = importlib.util.spec_from_file_location(
        "health", _HERE / "__init__.py", submodule_search_locations=[str(_HERE)]
    )
    if _SPEC is None or _SPEC.loader is None:
        raise SystemExit("nightly: can't load the health package beside nightly.py. Fix: re-render the repo.")
    _HEALTH = importlib.util.module_from_spec(_SPEC)
    sys.modules["health"] = _HEALTH
    _SPEC.loader.exec_module(_HEALTH)
    sys.path.append(str(_HERE.parent))

from health import gitread, report_issue  # noqa: E402
from health.checks import guards  # noqa: E402
from health.model import TOP_LEVEL, Finding  # noqa: E402
from health.output import line, plain  # noqa: E402
from health.repo import Completed, NotARepo, Repo, RepoFileError, find_root  # noqa: E402

VERIFY, AUDIT, HEALTH, SETUP = "nightly-verify", "nightly-audit", "weekly-health", "nightly-setup"
VERIFY_S, AUDIT_S, HEALTH_S = 3600, 900, 3600
TAIL_LINES, TAIL_CHARS = 60, 8000
PACE_FILE = "tools/checks/dep_audit.toml"
# The checks run the repo's own code, which has no business with a token that can write issues.
NO_TOKEN = {"GH_TOKEN": None, "GITHUB_TOKEN": None}
# GitHub shows these only to an admin, and the workflow's token isn't one: the owner's own `make health` checks them.
OWNER_SEES = ("guards.server-side", "guards.agent-not-admin")
OWNERS_PART = (
    "GitHub's protection of main can't be seen from a workflow, so this says nothing about it, and gives no level: "
    "`make health` on your own computer does both."
)


@dataclass(frozen=True)
class Outcome:
    key: str
    state: str  # passed | failed | unfinished (it couldn't be checked: neither a pass nor a failure)
    title: str
    said: str  # plain words: what is wrong and the one thing to do, or what passed
    log: str = ""


# --- the three checks ------------------------------------------------------------------------------------------------


def verify_full(repo: Repo) -> Outcome:
    done = repo.run(["make", "verify-full"], VERIFY_S, env=NO_TOKEN)
    print(done.stdout + done.stderr, flush=True)
    if done.returncode == 0:
        return Outcome(VERIFY, "passed", "", "Every check passed (`make verify-full`).")
    failed = re.search(r"^FAILED\s+(\S+)\s+[\d.]+s\s+\(exit ", done.stdout, re.MULTILINE)
    if failed and not done.timed_out:
        return Outcome(
            VERIFY,
            "failed",
            f"Nightly checks: `{failed[1]}` fails",
            f"The nightly run of every check (`make verify-full`) failed at the step `{failed[1]}`.\n\n"
            "**What to do:** ask your agent to fix it, starting from this issue. "
            "`make verify-full` runs the same checks on your computer.",
            _tail(done.stdout, done.stderr),
        )
    why = f"it was stopped after {VERIFY_S // 60} minutes" if done.timed_out else "it ended before all checks had run"
    return Outcome(
        VERIFY,
        "unfinished",
        "Nightly checks: the run couldn't finish",
        f"The nightly run of every check (`make verify-full`) couldn't finish: {why}. So it isn't known whether the "
        "code still passes.\n\n**What to do:** ask your agent to read the end of the log below and make the run "
        "finish again.",
        _tail(done.stdout, done.stderr),
    )


def audit_tonight(pace: str | None, weekly: bool) -> bool:
    """Whether this run does the audit. `pr` alone means each pull request's own checks do it. A pace that can't be
    read runs it: an audit too many costs a minute, one too few is never noticed."""
    parts = (pace or "nightly").split("+")
    return "nightly" in parts or (weekly and "weekly" in parts) or not {"weekly", "pr"} & set(parts)


def pace_of(repo: Repo) -> str | None:
    try:
        rows = tomllib.loads((repo.root / PACE_FILE).read_text(encoding="utf-8")).get("instance")
        return next((str(r["audit"]) for r in rows or [] if isinstance(r, dict) and r.get("audit")), None)
    except (OSError, ValueError, TypeError):
        return None


def audit(repo: Repo) -> Outcome:
    try:
        done = repo.script("tools/checks/dep_audit.py", timeout=AUDIT_S, env=NO_TOKEN)
    except RepoFileError as exc:
        done = Completed([], 2, "", f"{exc}", 0.0)
    print(done.stdout + done.stderr, flush=True)
    if done.returncode == 0:
        return Outcome(AUDIT, "passed", "", "No known security hole is left in the packages this app uses.")
    if done.returncode == 1 and "R-CVE broken in " in done.stdout:
        return Outcome(
            AUDIT,
            "failed",
            "Security: a package this app uses has a known hole",
            "The audit found a known security hole in a package this app uses. The list is below.\n\n**What to do:** "
            "ask your agent to move each package to a release that fixes it. If there is none yet, it can ask you "
            "for an exception that ends within 90 days.",
            _tail(done.stdout, done.stderr),
        )
    return Outcome(
        AUDIT,
        "unfinished",
        "Security: the packages couldn't be audited",
        "The audit for known security holes couldn't run, so it isn't known whether a package has one.\n\n"
        "**What to do:** nothing if the next run closes this issue (the advisory service may have been down). If it "
        "stays open for a few days, ask your agent to look into it.",
        _tail(done.stderr, done.stdout),
    )


def weekly_health(repo: Repo, *, workflow: bool) -> Outcome:
    # Without CI, `make verify` is the run a person makes, which is what level 2 times: in a CI job it runs the
    # guard's own tests too, and verify-full has just done that.
    env = {**NO_TOKEN, "CI": None}
    done = repo.script("tools/health/run.py", "--json", "--min-level", str(TOP_LEVEL), timeout=HEALTH_S, env=env)
    print(done.stderr, flush=True)
    try:
        report = json.loads(done.stdout)
        level = int(report["level"])
        held = [f for f in report["findings"] if f["status"] in ("fail", "unknown") and f["level"]]
        told = [(f["id"], f["status"], _said(f)) for f in held]
    except (ValueError, KeyError, TypeError, AttributeError):
        return _no_report(done)
    for _, _, said in told:
        print(said, flush=True)
    if done.returncode not in (0, 1) or (level < TOP_LEVEL and not told):
        return _no_report(done)
    unseen = workflow and any(status == "unknown" and id_ in OWNER_SEES for id_, status, _ in told)
    rest = [(st, said) for id_, st, said in told if not (workflow and st == "unknown" and id_ in OWNER_SEES)]
    if not rest:
        good = f"Every health check that can run here passed. {OWNERS_PART}" if unseen else f"Level {TOP_LEVEL} holds."
        return Outcome(HEALTH, "passed", "", good)
    failing = sum(status == "fail" for status, _ in rest)
    unknown = len(rest) - failing
    counts = [f"{failing} thing{'' if failing == 1 else 's'} to put right"] if failing else []
    counts += [f"{unknown} that couldn't be checked"] if unknown else []
    found = " and ".join(counts)
    lines = "\n".join(
        f"- {'' if status == 'fail' else '(could not be checked) '}{_in_an_issue(said)}" for status, said in rest
    )
    said = (
        f"The weekly `make health` found {found}, worst first:\n\n{lines}\n\n**What to do:** ask your agent to go "
        "through this list. `make health` shows it again on your computer."
    )
    title = f"Weekly health: {found}"
    return Outcome(HEALTH, "failed" if failing else "unfinished", title, f"{said} {OWNERS_PART}" if unseen else said)


def _said(f: dict[str, Any]) -> str:
    return plain(line(Finding(f["id"], f["area"], f["level"], f["status"], f["what"], f["where"], f["fix"])))


def _in_an_issue(text: str) -> str:
    """A finding quotes the repo's files: outside backticks, an @name there mentions nobody and a tag is text."""
    put = {"@": "&#64;", "<": "&lt;"}
    return re.sub(r"`[^`]*`|[@<]", lambda m: put.get(m.group(), m.group()), text)


def _no_report(done: Completed) -> Outcome:
    return Outcome(
        HEALTH,
        "unfinished",
        "Weekly health: the report couldn't be made",
        "The weekly `make health` ended without a whole report, so it isn't known whether the setup still holds.\n\n"
        "**What to do:** ask your agent to run `make health` and read why.",
        _tail(done.stderr, done.stdout),
    )


def not_started() -> Outcome:
    return Outcome(
        SETUP,
        "unfinished",
        "Nightly run: it couldn't start",
        "The nightly run's setup failed, so nothing was checked.\n\n**What to do:** ask your agent to open the run's "
        "log and read the step that failed. If it is a download that didn't answer, the next run closes this issue.",
    )


def _broke(key: str, exc: Exception) -> Outcome:
    said = (
        f"The nightly run's part `{key}` broke off, so what it checks isn't known.\n\n"
        "**What to do:** ask your agent to run `uv run python tools/health/nightly.py` and read why."
    )
    return Outcome(key, "unfinished", f"Nightly run: `{key}` broke off", said, f"{type(exc).__name__}: {exc}")


def _tail(last: str, first: str = "") -> str:
    """The end of `first` and then `last`: the output that says what failed goes last."""
    text = f"{first.strip()}\n{last.rstrip()}".strip()
    return "\n".join(text.splitlines()[-TAIL_LINES:])[-TAIL_CHARS:]


# --- telling it ------------------------------------------------------------------------------------------------------


def body_of(outcome: Outcome, at: str, run_url: str) -> str:
    parts = [outcome.said, *(f"- {s}" for s in (at, run_url) if s)]
    text = "\n\n".join([parts[0], "\n".join(parts[1:])]).rstrip()
    if outcome.log:
        longest = max((len(m) for m in re.findall(r"`{3,}", outcome.log)), default=2)
        fence = "`" * (longest + 1)
        text += (
            f"\n\n<details><summary>The end of the log</summary>\n\n{fence}text\n{outcome.log}\n{fence}\n\n</details>"
        )
    return text + "\n\nThis issue closes by itself when the same check passes again."


def tell(outcome: Outcome, gh: report_issue.Gh, repo: Repo, at: str, run_url: str) -> str:
    if outcome.state == "passed":
        closed = report_issue.resolve(outcome.key, f"{outcome.said} {at}".strip(), gh=gh, day=repo.today)
        return "passed" + (f", and closed {', '.join(closed)}" if closed else "")
    url = report_issue.file(outcome.key, outcome.title, body_of(outcome, at, run_url), gh=gh, day=repo.today)
    return f"{outcome.title}. It stands in {url}"


def _run_url() -> str:
    server, repo, run = (os.environ.get(f"GITHUB_{n}", "") for n in ("SERVER_URL", "REPOSITORY", "RUN_ID"))
    return f"The run: {server}/{repo}/actions/runs/{run}" if server and repo and run else ""


def _commit(repo: Repo) -> str:
    said = (gitread.git(repo, "log", "-1", "--format=%h %cs") or "").split()
    branch = (gitread.git(repo, "branch", "--show-current") or "").strip()
    return f"Commit {said[0]} of {said[1]}{f' on `{branch}`' if branch else ''}." if len(said) == 2 else ""


def _gh(repo: Repo, workflow: bool) -> tuple[report_issue.Gh | None, str, bool]:
    """How to reach this repo's issues, or (None, why not, whether that is something to put right)."""
    at = guards.remote(repo)
    if at.kind == "none":
        return None, "this repo isn't on GitHub, so no issue was opened: the lines above are the whole result", False
    if at.kind != "github":
        return None, f"no issue was opened: {at.what}. Fix: {at.fix}", True
    if not workflow and repo.by_agent():
        return None, "a coding agent started this run, so nothing was written on GitHub", False
    return report_issue.gh_for(at.name), "", False


def main(argv: list[str] | None = None, *, cwd: Path | None = None, gh: report_issue.Gh | None = None) -> int:
    p = argparse.ArgumentParser(prog="nightly", description="The nightly run.", allow_abbrev=False)
    p.add_argument("--weekly", action="store_true", help="also `make health`, and the audit at Low")
    p.add_argument("--not-started", action="store_true", help="say that the run's setup failed")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        repo = Repo(find_root(cwd or Path.cwd()))
    except NotARepo as exc:
        print(f"nightly: {exc}.", file=sys.stderr)
        return 2
    workflow = os.environ.get("GITHUB_ACTIONS") == "true"
    todo: list[tuple[str, Callable[[], Outcome]]] = [(SETUP, not_started)]
    if not args.not_started:
        todo = [(VERIFY, lambda: verify_full(repo))]
        if audit_tonight(pace_of(repo), args.weekly):
            todo.append((AUDIT, lambda: audit(repo)))
        if args.weekly:
            todo.append((HEALTH, lambda: weekly_health(repo, workflow=workflow)))
        todo.append((SETUP, lambda: Outcome(SETUP, "passed", "", "The run started.")))
    why, broken = "", False
    if gh is None:
        gh, why, broken = _gh(repo, workflow)
    ok = not broken
    at, url = _commit(repo), _run_url()
    for key, work in todo:
        try:
            outcome = work()
        except Exception as exc:  # one check that breaks never stops the others, or keeps itself quiet
            outcome = _broke(key, exc)
        ok = ok and outcome.state == "passed"
        name = outcome.title or "passed"
        if gh is None:
            print(f"nightly: {key}: {name}", flush=True)
            continue
        try:
            print(f"nightly: {key}: {tell(outcome, gh, repo, at, url)}", flush=True)
        except report_issue.FilingError as exc:
            ok = False
            print(f"nightly: {key}: {name}. GitHub couldn't be told: {exc}", file=sys.stderr, flush=True)
    if why:
        print(f"nightly: {why}", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
