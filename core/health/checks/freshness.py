"""Level 3, freshness: the docs were checked against the code lately, the API client is the backend's, the installed
tools are the pinned ones, and the repo is the one its profile describes. Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import re
import tomllib
from typing import Any

from health import proof
from health.model import Finding, Status
from health.registry import check
from health.repo import RERENDER, CantCheck, Completed, Repo, RepoFileError

AREA = "freshness"
DOC_FRESH, API = "tools/checks/doc_fresh.py", "tools/api.py"
DOC_DAYS = 90  # when the profile's limits don't say
API_S, VERSION_S = 300, 60
# The docs that say how the product is now, each rendered with the date it was last checked. One that lost the date
# can't be called fresh. (A Rekha test keeps the list true.)
DATED = ("docs/product.md", "docs/glossary.md", "docs/deploy.md", "docs/rules.md")
SPEC = "docs/spec/"
DATE_LINE = re.compile(r"^last_verified:(.*)$", re.M)
EXACT = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*==\s*([^;,\s]+)\s*(;.*)?$")
NPM_EXACT = re.compile(r"^\d[0-9A-Za-z.+-]*$")
# Run by the repo's own Python: its version, and what is installed beside it.
INSTALLED = (
    "import importlib.metadata as m, json, platform; "
    "print(json.dumps({'python': platform.python_version(), "
    "'packages': {d.metadata['Name']: d.version for d in m.distributions() if d.metadata['Name']}}))"
)


def _finding(id_: str, status: Status, what: str, where: str, fix: str) -> Finding:
    return Finding(id_, AREA, 3, status, what, where, fix)


# --- the docs --------------------------------------------------------------------------------------------------------


@check("freshness.docs", AREA, 3)
def docs(repo: Repo) -> list[Finding]:
    """Every doc that carries a date was checked against the code within the limit, and those that must carry one do."""
    id_ = "freshness.docs"
    limits = repo.profile.get("limits")
    days = limits.get("doc_fresh_days") if isinstance(limits, dict) else None
    days = days if isinstance(days, int) and not isinstance(days, bool) and days > 0 else DOC_DAYS
    tool = repo.tool(DOC_FRESH)
    two = "check it against the code and set its `last_verified` date to today, or delete it if nothing needs it"
    out: list[Finding] = []
    for rel in tool.checklib.all_files(repo.root):
        if not rel.endswith(".md"):
            continue
        front = tool.FRONT.match((repo.root / rel).read_text(encoding="utf-8", errors="replace"))
        said = DATE_LINE.search(front.group(1)) if front else None
        when = tool.last_verified(repo.root / rel)
        if when is None:
            if said is not None:
                what = (
                    f"its `last_verified` is `{said.group(1).strip()[:40]}`, which isn't a date, so its age is unknown"
                )
                out.append(_finding(id_, "fail", what, rel, two))
            elif rel in DATED or rel.startswith(SPEC):
                what = "it doesn't say when it was last checked against the code"
                out.append(_finding(id_, "fail", what, rel, _with_a_date(two)))
        elif when > repo.today:
            what = f"it says it was last checked on {when.isoformat()}, a day still to come"
            out.append(_finding(id_, "fail", what, rel, two))
        elif (age := (repo.today - when).days) > days:
            what = f"it was last checked against the code on {when.isoformat()}, {age} days ago (the limit is {days})"
            out.append(_finding(id_, "fail", what, rel, two))
    return out


def _with_a_date(fix: str) -> str:
    return fix.replace(
        "set its `last_verified` date to today",
        "put `last_verified: <today's date>` at its top, between two `---` lines",
    )


# --- the API client --------------------------------------------------------------------------------------------------


@check("freshness.api-client", AREA, 3)
def api_client(repo: Repo) -> list[Finding]:
    """The frontend's copy of the API, and the files written from the screen map, are what the code says now."""
    id_ = "freshness.api-client"
    if not (repo.root / "frontend/package.json").is_file():
        what = "there is no frontend here, so there is no API client to keep in step"
        return [_finding(id_, "na", what, "frontend/", "nothing to do")]
    proof.python_of(repo)
    done = repo.script(API, "--check", timeout=API_S, env=proof.test_env(repo))
    if done.returncode == 0:
        return []
    stale = [
        s for s in (line.strip() for line in done.stderr.splitlines()) if "doesn't match" in s or "is missing." in s
    ]
    if done.returncode == 1 and stale and not done.timed_out:
        return [_stale(id_, line) for line in stale]
    raise CantCheck(API, f"the API client couldn't be compared with the API ({_why(done)})", _api_fix(done))


def _stale(id_: str, line: str) -> Finding:
    what, _, fix = line.partition(" Fix: ")
    where = what.split(" ", 1)[0]
    return _finding(
        id_, "fail", what.rstrip("."), where, fix.rstrip(".") or "run `make api` and commit what it changes"
    )


def _why(done: Completed) -> str:
    if done.timed_out:
        return "it took too long"
    said = [s.strip() for s in (done.stderr or done.stdout).splitlines() if s.strip()]
    first = next((s for s in said if not s.startswith("Traceback")), "it printed nothing")
    return first.split(" Fix: ")[0].rstrip(".")[:300]


def _api_fix(done: Completed) -> str:
    fixes = re.findall(r"Fix: (.+)", done.stderr)
    return (
        fixes[-1].rstrip(".") if fixes else "run `make verify` to read why, put it right, then run `make health` again"
    )


# --- the tools' versions ---------------------------------------------------------------------------------------------


@check("freshness.tool-versions", AREA, 3)
def tool_versions(repo: Repo) -> list[Finding]:
    """Python and Node are the profile's, and each package is installed at the version the repo pins. The pins are read
    from pyproject.toml and package.json, where an update moves them; the profile has the ones the repo started with."""
    id_ = "freshness.tool-versions"
    wanted = repo.profile.get("versions")
    if not isinstance(wanted, dict) or not wanted.get("python"):
        raise RepoFileError(
            ".rekha/profile.json", "it doesn't say which versions to use", RERENDER.format(path=".rekha/profile.json")
        )
    python = proof.python_of(repo)
    done = repo.run([python, "-I", "-c", INSTALLED], VERSION_S)
    try:
        said = json.loads(done.stdout)
        version, packages = str(said["python"]), dict(said["packages"])
    except (ValueError, KeyError, TypeError):
        raise CantCheck(".venv", "the repo's own Python couldn't say what is installed", proof.SETUP) from None
    out: list[Finding] = []
    if not _same_line(version, str(wanted["python"])):
        what = f"Python {version} is installed, and the repo uses {wanted['python']}"
        out.append(_finding(id_, "fail", what, ".venv", "delete the `.venv` folder and run `make setup`"))
    off = _python_packages(repo, packages)
    if folders := repo.node_folders():
        if wanted.get("node"):
            out += _node(repo, id_, str(wanted["node"]))
        for folder in folders:
            off += _npm_packages(repo, folder)
    if off:
        shown = "; ".join(off[:5]) + (f"; and {len(off) - 5} more" if len(off) > 5 else "")
        what = f"{len(off)} installed package{'' if len(off) == 1 else 's'} not at the pinned version: {shown}"
        out.append(
            _finding(id_, "fail", what, "the installed packages", "run `make setup`, which installs the pinned ones")
        )
    return out


def _same_line(version: str, wanted: str) -> bool:
    """3.13.4 is 3.13, and 3.1 isn't 3.13."""
    want = wanted.split(".")
    return version.lstrip("v").split(".")[: len(want)] == want


def _node(repo: Repo, id_: str, wanted: str) -> list[Finding]:
    done = repo.run(["node", "--version"], VERSION_S)
    if done.returncode != 0:
        what, fix = (
            "Node didn't answer in this terminal, so its version is unknown",
            f"install Node {wanted}, then run `make health` again",
        )
        return [_finding(id_, "unknown", what, "Node on this computer", fix)]
    version = done.stdout.strip()
    if _same_line(version, wanted):
        return []
    what = f"Node {version.lstrip('v')} is installed, and the repo uses {wanted}"
    return [_finding(id_, "fail", what, "Node on this computer", f"install Node {wanted}, then run `make setup`")]


def _name(package: str) -> str:
    return re.sub(r"[-_.]+", "-", package).lower()


def _python_packages(repo: Repo, installed: dict[str, Any]) -> list[str]:
    rel = "pyproject.toml"
    try:
        data = tomllib.loads((repo.root / rel).read_text(encoding="utf-8"))
        listed = [*data["project"]["dependencies"], *(d for g in data.get("dependency-groups", {}).values() for d in g)]
    except (OSError, ValueError, KeyError, AttributeError) as exc:
        raise RepoFileError(rel, f"{rel} can't be read ({type(exc).__name__})", RERENDER.format(path=rel)) from None
    have = {_name(str(k)): str(v) for k, v in installed.items()}
    off: list[str] = []
    for item in listed:
        if not isinstance(item, str) or not (m := EXACT.match(item.strip())):
            continue  # a group that includes another, or a range: R-LOCK looks at those
        got = have.get(_name(m.group(1)))
        if got is None and m.group(3):
            continue  # only for another system (`; sys_platform == …`)
        if got != m.group(2):
            off.append(f"{m.group(1)} {got or 'missing'}, pinned {m.group(2)}")
    return off


def _npm_packages(repo: Repo, folder: str) -> list[str]:
    rel = f"{folder}/package.json"
    try:
        data = json.loads((repo.root / rel).read_text(encoding="utf-8"))
        listed = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        raise RepoFileError(rel, f"{rel} can't be read ({type(exc).__name__})", RERENDER.format(path=rel)) from None
    off: list[str] = []
    for name, pin in listed.items():
        if not isinstance(pin, str) or not NPM_EXACT.match(pin):
            continue
        try:
            got = json.loads((repo.root / folder / "node_modules" / name / "package.json").read_text("utf-8"))[
                "version"
            ]
        except (OSError, ValueError, KeyError, TypeError):
            got = None
        if got != pin:
            off.append(f"{name} {got or 'missing'}, pinned {pin}")
    return off


# --- the render ------------------------------------------------------------------------------------------------------


@check("freshness.render", AREA, 3)
def render(repo: Repo) -> list[Finding]:
    """The profile is the one the repo was last rendered from (plan 08's render-fresh)."""
    tool = repo.tool(DOC_FRESH)
    return [
        _finding("freshness.render", "fail", what, rel, fix)
        for rel, _, what, fix in tool.render_fresh_problems(repo.root)
    ]
