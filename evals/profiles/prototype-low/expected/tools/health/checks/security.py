"""Level 3, security: the locked packages were audited for known vulnerabilities, no exception outlived its date,
new releases still wait out the cooldown, and the outside skills are the bytes that were pinned.

The audit needs the network. Without it, the last one's log answers for a week, for the very lockfiles it read.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import hashlib
import json
from typing import Any

from health import gitread, rulelist
from health.model import Finding, Status
from health.registry import check
from health.repo import CantCheck, Repo, RepoFileError

AREA = "security"
AUDIT, EXCEPTIONS, RUN = "tools/checks/dep_audit.py", "tools/checks/exceptions.py", "tools/checks/run.py"
LIST = ".rekha/exceptions.toml"
AUDIT_S = 900
LOG_DAYS = 7
SETTINGS = (("R-COOLDOWN", "dep-cooldown"), ("R-LOCK", "dep-lock"))


def _finding(id_: str, status: Status, what: str, where: str, fix: str, level: int | None = 3) -> Finding:
    return Finding(id_, AREA, level, status, what, where, fix)


# --- the audit -------------------------------------------------------------------------------------------------------


@check("security.dep-audit", AREA, 3)
def dep_audit(repo: Repo) -> list[Finding]:
    """No known vulnerability in the locked packages is left without a fix or an exception. The audit runs now; when
    the network doesn't answer, the last one's log does, for 7 days. With neither, it is "couldn't be checked"."""
    id_ = "security.dep-audit"
    if not _in_force(repo, "R-CVE", "dep-audit"):
        what = "the rule that packages are audited (R-CVE) is switched off here, so nothing looks for vulnerabilities"
        return [
            _finding(
                id_, "fail", what, "tools/checks/dep_audit.toml", rulelist.put_back(repo, "tools/checks/dep_audit.toml")
            )
        ]
    done = repo.script(AUDIT, timeout=AUDIT_S)
    if done.returncode == 0:
        return []
    if done.returncode == 1 and "R-CVE broken in " in done.stdout:
        try:
            there = _read(repo)
        except (OSError, CantCheck):
            there = []
        return _by_package(id_, there) or rulelist.read_findings(done.stdout, id_, AREA, 3)
    why = "it took too long" if done.timed_out else _first(done.stderr) or f"it ended with exit code {done.returncode}"
    return _from_the_log(repo, id_, why)


def _read(repo: Repo) -> list[Any]:
    """What the audit kept, less what an exception of today excuses."""
    tool = repo.tool(AUDIT)
    text = (repo.root / tool.REPORT).read_text(encoding="utf-8")
    try:
        return tool.triage(tool.read_report(text, tool.REPORT, repo.root), repo.root, repo.today)
    except Exception as exc:
        if not rulelist.is_data_error(exc):
            raise
        raise CantCheck("the dependency audit", "what the audit found can't be read", "run it again") from None


def _by_package(id_: str, left: list[Any], seen: str = "") -> list[Finding]:
    """One line for each package, in words; the advisories' ids, which the agent needs, stand under `where`."""
    packages: dict[tuple[str, str, str], list[Any]] = {}
    for f in left:
        packages.setdefault((f.package, f.version, f.lockfile), []).append(f)
    out = []
    for (name, version, lockfile), holes in packages.items():
        one = len(holes) == 1
        count = "a known security hole" if one else f"{len(holes)} known security holes"
        worst = max((s for h in holes if (s := _severity(h.severity)) is not None), default=None)
        rated = "" if worst is None else f" ({'rated' if one else 'the worst is'} {worst} of 10)"
        gone = max((h.expired_on for h in holes if h.expired_on), default=None)
        expired = f"; its exception ran out on {gone.isoformat()}" if gone else ""
        what = f"{name} {version}, a package this app uses, has {count}{rated}{expired}{seen}"
        them = "it" if one else "them"
        fix = (
            f"ask your agent to move {name} to a release that fixes {them}. If there is none yet, it can ask you for "
            "an exception that ends within 90 days"
        )
        out.append(_finding(id_, "fail", what, f"{lockfile}: {', '.join(h.ids[0] for h in holes)}", fix))
    return out


def _severity(said: str | None) -> float | None:
    try:
        return float(said or "")
    except ValueError:
        return None


def _from_the_log(repo: Repo, id_: str, why: str) -> list[Finding]:
    tool = repo.tool(AUDIT)
    again = "connect to the internet and run `make health ONLY=dep-audit`"

    def cant(what: str) -> CantCheck:
        return CantCheck("the dependency audit", f"the packages couldn't be audited now ({why}), and {what}", again)

    try:
        log = json.loads((repo.root / tool.LOG).read_text(encoding="utf-8"))
        when = datetime.datetime.fromisoformat(log["ts"])
    except (OSError, ValueError, KeyError, TypeError):
        raise cant("no earlier audit is on record") from None
    day = when.astimezone().date()  # the log is in UTC, and today is this computer's day
    said = day.isoformat()
    age = (repo.today - day).days
    if age < 0:
        raise cant(f"the last one on record is dated {said}, a day still to come")
    if age > LOG_DAYS:
        raise cant(f"the last one was on {said}, more than {LOG_DAYS} days ago")
    if when.tzinfo is None:
        raise cant("the last one's record doesn't say when it was")
    locks = {lock for i in tool.checklib.load_instances("dep-audit", repo.root) for lock in i["lockfiles"]}
    read = log.get("lockfiles") if isinstance(log.get("lockfiles"), dict) else {}
    # by what they hold: a file's date says nothing (a copy put back keeps an old one, a branch switch sets a new one)
    other = sorted(lock for lock in locks if not read.get(lock) or read[lock] != tool.sha256(repo.root / lock))
    if other:
        raise cant(f"{', '.join(other)} changed after the last one ({said}), or wasn't in it")
    try:
        text = (repo.root / tool.REPORT).read_text(encoding="utf-8")
        there = tool.read_report(text, tool.REPORT, repo.root)
        left = tool.triage(there, repo.root, repo.today)
    except OSError:
        raise cant(f"what the last one found ({said}) is gone") from None
    except Exception as exc:
        if not rulelist.is_data_error(exc):
            raise
        raise cant(f"what the last one found ({said}) can't be read") from None
    if left:
        return _by_package(id_, left, f" (seen on {said})")
    if not isinstance(log.get("findings"), int) or log["findings"] > len(there):
        raise cant(f"the last one's record ({said}) and what it found don't agree")
    what = f"the packages couldn't be audited now ({why}), so this is the answer of {said}: nothing known was left"
    return [_finding(id_, "info", what, tool.LOG, f"{again}; this answer counts for {LOG_DAYS} days")]


def _first(text: str) -> str:
    said = next((s.strip() for s in text.splitlines() if s.strip() and not s.startswith("Traceback")), "")
    return said.split(" Fix: ")[0].rstrip(".")[:300]


def _in_force(repo: Repo, rule: str, capability: str) -> bool:
    """Whether the rule has settings that run: a check with none finds nothing wrong, whatever is there."""
    lib = repo.tool(rulelist.CHECKLIB)
    try:
        return bool(lib.active_instances(capability, repo.root, rule))
    except Exception as exc:
        if not rulelist.is_data_error(exc):
            raise
        return rulelist.unreadable(exc, lib.data_path(capability))


# --- the exceptions --------------------------------------------------------------------------------------------------


@check("security.exceptions", AREA, 3)
def exceptions(repo: Repo) -> list[Finding]:
    """No recorded exception is past its date or unfounded; the ones that still count are listed with theirs."""
    id_ = "security.exceptions"
    tool = repo.tool(EXCEPTIONS)
    rules = sorted(repo.tool(AUDIT).TAKES_EXCEPTIONS)
    try:
        entries = tool.load(repo.root, repo.today)
        wrong = [v for rule in rules for v in tool.problems(rule, repo.root, day=repo.today)]
        orphans = tool.orphans(set(rules), repo.root)
    except Exception as exc:
        if not rulelist.is_data_error(exc):
            raise
        return rulelist.unreadable(exc, LIST)
    out = [_finding(id_, "fail", v.what, f"{LIST}:{v.line}" if v.line else LIST, v.fix) for v in wrong]
    out += [
        _finding(
            id_,
            "fail",
            f"{what}, so nothing reads it",
            f"{LIST}:{line}",
            f"name one of {', '.join(rules)}, or remove it",
        )
        for line, what in orphans
    ]
    for e in sorted((e for e in entries if e.rule in rules), key=lambda e: e.expires):
        name, where = f"the exception to {e.rule} for `{e.target}`", f"{LIST}:{e.line}"
        if repo.today > e.expires:
            what = f"{name} ran out on {e.expires.isoformat()}"
            fix = "fix what it excused and remove it, or ask the owner to renew it with a new decision"
            out.append(_finding(id_, "fail", what, where, fix))
        else:
            left = (e.expires - repo.today).days
            what = (
                f"{name} is open until {e.expires.isoformat()} ({left} day{'' if left == 1 else 's'} left): {e.reason}"
            )
            out.append(_finding(id_, "info", what, where, f"fix what it excuses before then (decision {e.decision})"))
    return out


# --- the settings ----------------------------------------------------------------------------------------------------


@check("security.cooldown-lock", AREA, 3)
def cooldown_lock(repo: Repo) -> list[Finding]:
    """A new release waits out the cooldown, and every install comes from a committed lockfile."""
    id_ = "security.cooldown-lock"
    out: list[Finding] = []
    for rule, capability in SETTINGS:
        if _in_force(repo, rule, capability):
            out += rulelist.tool_findings(repo, id_, AREA, 3, RUN, capability, stopped="unknown")
        else:
            rel = f"tools/checks/{capability.replace('-', '_')}.toml"
            out.append(
                _finding(
                    id_, "fail", f"{rule} is switched off here, so nothing checks it", rel, rulelist.put_back(repo, rel)
                )
            )
    return out


# --- the outside skills ----------------------------------------------------------------------------------------------


@check("security.vendored", AREA, 3)
def vendored(repo: Repo) -> list[Finding]:
    """Each skill taken from outside is, byte for byte, what was pinned: no file changed, gone or added."""
    id_ = "security.vendored"
    files = repo.manifest.get("files") if isinstance(repo.manifest, dict) else None
    if not isinstance(files, dict):
        raise RepoFileError(
            gitread.MANIFEST, "it doesn't list Rekha's files", rulelist.put_back(repo, gitread.MANIFEST)
        )
    now = {rel: e for rel, e in files.items() if isinstance(e, dict) and e.get("kind") == "vendored"}
    out: list[Finding] = []
    for rel, entry in sorted(now.items()):
        pin = _pin(entry)
        if not entry.get("commit"):
            what = "the manifest doesn't say which commit it was taken from"
            out.append(_finding(id_, "fail", what, rel, rulelist.put_back(repo, gitread.MANIFEST)))
            continue
        try:
            same = hashlib.sha256((repo.root / rel).read_bytes()).hexdigest() == entry.get("sha256")
        except OSError:
            out.append(_finding(id_, "fail", f"it is missing; it belongs to {pin}", rel, rulelist.put_back(repo, rel)))
            continue
        if not same:
            what = f"it isn't the file that was taken from {pin}"
            out.append(_finding(id_, "fail", what, rel, rulelist.put_back(repo, rel)))
    for folder in sorted({"/".join(rel.split("/")[:3]) for rel in now if rel.count("/") >= 3}):
        for path in sorted((repo.root / folder).rglob("*")):
            rel = path.relative_to(repo.root).as_posix()
            if (path.is_file() or path.is_symlink()) and rel not in files and "__pycache__" not in path.parts:
                what = "it was added to a skill taken from outside, so the skill isn't the one that was pinned"
                out.append(_finding(id_, "fail", what, rel, "move it out of that folder, or delete it"))
    return out + _repinned(repo, id_, files)


def _pin(entry: dict[str, Any]) -> str:
    return f"{entry.get('source', 'its source')} at commit {str(entry.get('commit', ''))[:12]}"


def _repinned(repo: Repo, id_: str, files: dict[str, Any]) -> list[Finding]:
    """A manifest edited to fit: an entry whose hash moved though its commit didn't, one pinned to another commit by
    no other version of Rekha (which commit is whose is written in Rekha, and nothing here can look it up), or one
    that is gone while the file stayed. The manifest's history on this branch tells."""
    out: list[Finding] = []
    version = repo.profile.get("rekha_version")
    told: set[str] = set()
    for state in repo.once("manifest-states", lambda: gitread.manifest_states(repo)):
        for rel, entry in state.files.items():
            if entry.get("kind") != "vendored" or rel in told:
                continue
            now = files.get(rel)
            gone = not isinstance(now, dict) or now.get("kind") != "vendored"
            same = isinstance(now, dict) and now.get("commit") == entry.get("commit")
            moved = isinstance(now, dict) and (
                now.get("sha256") != entry.get("sha256") if same else state.profile.get("rekha_version") == version
            )
            if (gone and (repo.root / rel).is_file()) or (not gone and moved):
                told.add(rel)
                what = f"the manifest no longer says what {_pin(entry)} held"
                out.append(_finding(id_, "fail", what, rel, rulelist.put_back(repo, gitread.MANIFEST)))
    return out
