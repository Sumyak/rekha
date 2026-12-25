#!/usr/bin/env python3
"""The dep-audit check (section 05, R-CVE): every known vulnerability in the locked packages is
fixed, or has a recorded exception; none is ignored, and none is silenced by a major-version bump.

Each [[instance]] in tools/checks/dep_audit.toml has:
    audit      how often the workflows run the audit: pr, or pr+nightly where something is at stake
    lockfiles  the lockfiles audited (uv.lock, pnpm-lock.yaml)
    reports    globs of recorded OSV-Scanner reports (JSON) that the check triages
    message    what was found; fix: what to do instead

Two halves:
- The audit needs the network (the advisories are online), so it is not part of `make verify`:
      tools/checks/dep_audit.py            (also `make health ONLY=dep-audit`, from the workflows)
  installs the pinned OSV-Scanner if it isn't there (scanners.py), scans both lockfiles, keeps its
  report in .rekha/logs/audit/osv-scanner.json, triages it, looks at the age of the packages this change adds
  (new_packages.py, R-COOLDOWN), and writes .rekha/logs/audit.json
  ({"ts", "findings", "lockfiles": the sha256 of each one scanned}). Exit 0: nothing to triage; 1:
  findings (printed as section 05 writes them); 2: it couldn't run (no network, no lockfile), with
  the reason.
- The check (`tools/checks/run.py dep-audit`, offline, in `make verify`) reads the exceptions
  (.rekha/exceptions.toml): each R-CVE entry has a reason, the day it was written, an expiry at most
  90 days later and a decision, and no entry names a rule that takes none. Given a recorded report,
  it triages that the same way.
A finding is excused while an exception with rule R-CVE names its advisory id or one of its aliases.
    run(root) -> list[Finding]          the audit (network)
    triage(report, root) -> list[Finding]
Written by Rekha; standard library only, plus OSV-Scanner.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.append(str(Path(__file__).resolve().parent))
import checklib  # noqa: E402
import exceptions  # noqa: E402
import new_packages  # noqa: E402
import scanners  # noqa: E402
from report import Violation, format_violation  # noqa: E402

CAPABILITY = "dep-audit"
RULE = "R-CVE"
TAKES_EXCEPTIONS = {"R-COOLDOWN", "R-CVE", "R-SAST", "R-SECRETS"}
LOG = ".rekha/logs/audit.json"
REPORT = ".rekha/logs/audit/osv-scanner.json"
MANIFEST_OF = {"uv.lock": "pyproject.toml", "pnpm-lock.yaml": "pnpm-workspace.yaml"}
TIMEOUT_S = 900


class AuditError(Exception):
    """The audit couldn't run. The message says why and what to do."""


@dataclass(frozen=True)
class Finding:
    ids: tuple[str, ...]  # the advisory's id first, then its aliases
    package: str
    version: str
    ecosystem: str
    lockfile: str
    severity: str | None
    report: str
    expired_on: datetime.date | None = None

    def describe(self) -> str:
        first, *others = self.ids
        also = f" (also {', '.join(others)})" if others else ""
        severity = f", severity {self.severity}" if self.severity else ""
        expired = f"; its exception expired on {self.expired_on.isoformat()}" if self.expired_on else ""
        return f"{first}{also} in {self.package} {self.version} ({self.lockfile}{severity}){expired}"


def validate(instance: dict[str, Any]) -> None:
    for key in ("lockfiles", "reports"):
        if not checklib.strings(instance.get(key), key):
            raise checklib.DataError(
                f"{instance['rule']}: no `{key}` in {checklib.data_path(CAPABILITY)}. Fix: restore it from git."
            )


def targets(instance: dict[str, Any]) -> list[str]:
    """The projects whose lockfiles are audited (a lockfile appears at `make setup`)."""
    validate(instance)
    lockfiles = checklib.strings(instance["lockfiles"], "lockfiles")
    out = []
    for lock in lockfiles:
        name = lock.rsplit("/", 1)[-1]
        out.append(lock[: -len(name)] + MANIFEST_OF.get(name, name))
    return out


# --- triage -------------------------------------------------------------------------------------------------


def _relative(path: str, root: Path) -> str:
    try:
        return Path(path).resolve().relative_to(root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.rsplit("/", 1)[-1] if "/" in path else path


def read_report(text: str, report: str, root: Path) -> list[Finding]:
    """OSV-Scanner's JSON report: one finding per advisory group of each package."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise checklib.DataError(f"{report} isn't OSV-Scanner's JSON ({e}). Fix: run the audit again.") from None
    if not isinstance(data, dict) or not isinstance(data.get("results", []), list):
        raise checklib.DataError(f"{report} isn't OSV-Scanner's JSON report. Fix: run the audit again.")
    try:
        return _findings(data, report, root)
    except (AttributeError, TypeError, KeyError):
        raise checklib.DataError(f"{report} isn't OSV-Scanner's JSON report. Fix: run the audit again.") from None


def _findings(data: dict[str, Any], report: str, root: Path) -> list[Finding]:
    found = []
    for result in data.get("results") or []:
        lockfile = _relative(str((result.get("source") or {}).get("path", "?")), root)
        for item in result.get("packages") or []:
            package = item.get("package") or {}
            vulns = {v.get("id"): v for v in item.get("vulnerabilities") or [] if v.get("id")}
            groups = item.get("groups") or [{"ids": [i], "aliases": vulns[i].get("aliases", [])} for i in vulns]
            for group in groups:
                ids = [str(i) for i in group.get("ids") or []]
                for alias in group.get("aliases") or []:
                    if str(alias) not in ids:
                        ids.append(str(alias))
                for vid in group.get("ids") or []:
                    for alias in (vulns.get(vid) or {}).get("aliases") or []:
                        if str(alias) not in ids:
                            ids.append(str(alias))
                if not ids:
                    continue
                severity = group.get("max_severity")
                found.append(
                    Finding(
                        tuple(ids),
                        str(package.get("name", "?")),
                        str(package.get("version", "?")),
                        str(package.get("ecosystem", "?")),
                        lockfile,
                        str(severity) if severity not in (None, "") else None,
                        report,
                    )
                )
    return found


def triage(findings: list[Finding], root: Path, day: datetime.date | None = None) -> list[Finding]:
    """The findings no unexpired exception excuses, each marked if its exception has expired."""
    excused = exceptions.excused(RULE, root, day)
    expired = exceptions.expired(RULE, root, day)
    out = []
    for finding in findings:
        if any(i in excused for i in finding.ids):
            continue
        gone = next((expired[i] for i in finding.ids if i in expired), None)
        out.append(Finding(**{**finding.__dict__, "expired_on": gone.expires if gone else None}))
    return out


def violation(instance: dict[str, Any], finding: Finding) -> Violation:
    fix = f"{instance['fix']} (target `{finding.ids[0]}`)"
    return Violation(instance["rule"], finding.report, None, f"{instance['message']}: {finding.describe()}", fix)


# --- the check (offline) ------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        if files is None or exceptions.PATH in files:
            found += exceptions.problems(instance["rule"], root)
            for line, what in exceptions.orphans(TAKES_EXCEPTIONS, root):
                found.append(
                    Violation(
                        instance["rule"],
                        exceptions.PATH,
                        line,
                        f"{what}, so nothing reads it",
                        f"name one of {', '.join(sorted(TAKES_EXCEPTIONS))}, or remove it",
                    )
                )
        reports = checklib.strings(instance["reports"], "reports")
        given = checklib.all_files(root) if files is None else files
        for rel in given:
            if checklib.matches(rel, reports) and (root / rel).is_file():
                findings = read_report((root / rel).read_text(encoding="utf-8"), rel, root)
                found += [violation(instance, f) for f in triage(findings, root)]
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A recorded OSV-Scanner report with one advisory that no exception excuses."""
    validate(instance)
    base = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    rel = f"{base}/osv-scanner.json"
    if not checklib.matches(rel, checklib.strings(instance["reports"], "reports")):
        raise checklib.DataError(
            f'{instance["rule"]}: {rel} isn\'t a report `reports` names. Fix: add "**/osv-scanner.json".'
        )
    report = {
        "results": [
            {
                "source": {"path": "uv.lock", "type": "lockfile"},
                "packages": [
                    {
                        "package": {"name": "planted-package", "version": "1.0.0", "ecosystem": "PyPI"},
                        "vulnerabilities": [{"id": f"PLANTED-{n}", "aliases": [], "summary": "a planted advisory"}],
                        "groups": [{"ids": [f"PLANTED-{n}"], "aliases": [], "max_severity": "9.8"}],
                    }
                ],
            }
        ]
    }
    return {rel: json.dumps(report, indent=2) + "\n"}


# --- the audit (network) ------------------------------------------------------------------------------------


def _instances(root: Path) -> list[dict[str, Any]]:
    inactive = checklib.inactive_rules(root)
    found = [i for i in checklib.load_instances(CAPABILITY, root) if i["rule"] not in inactive]
    if not found:
        raise AuditError(f"{checklib.data_path(CAPABILITY)} has no active R-CVE instance. Fix: restore it from git.")
    return found


def scan(root: Path, lockfiles: list[str]) -> str:
    """OSV-Scanner's JSON report on the lockfiles (needs the network). Its settings are an empty file: an
    osv-scanner.toml beside a lockfile, which it reads by itself, could switch off a package or an advisory with no
    exception recorded."""
    missing = [lock for lock in lockfiles if not (root / lock).is_file()]
    if missing:
        raise AuditError(f"{', '.join(missing)} isn't there, so it can't be audited. Fix: run `make setup`.")
    try:
        binary = scanners.install("osv-scanner", root)
    except scanners.ScannerError as e:
        raise AuditError(str(e)) from None
    with tempfile.TemporaryDirectory() as tmp:
        settings = Path(tmp) / "osv-scanner.toml"
        settings.write_text("", encoding="utf-8")
        argv = [str(binary), "scan", "source", "--format", "json", "--config", str(settings)]
        for lock in lockfiles:
            argv += ["-L", lock]
        done = subprocess.run(argv, cwd=root, text=True, capture_output=True, check=False, timeout=TIMEOUT_S)
    if done.returncode not in (0, 1) or not done.stdout.lstrip().startswith("{"):
        why = (done.stderr.strip().splitlines() or ["it printed nothing"])[-1]  # the lines before say what it read
        raise AuditError(
            f"OSV-Scanner couldn't audit the lockfiles (exit {done.returncode}): {why[-800:].rstrip('.')}. "
            "Fix: the audit needs the network (osv.dev); connect and run it again."
        )
    return done.stdout


def sha256(path: Path) -> str | None:
    """What a lockfile holds, as a hash; None when it isn't there."""
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def run(root: Path = checklib.ROOT, report_text: str | None = None) -> list[Finding]:
    """The audit: scan (or read `report_text`, a recorded report), keep the report, triage it, and log
    {"ts", "findings", "lockfiles"} in .rekha/logs/audit.json. `lockfiles` says what was scanned, so a recorded
    report names none: it never stands in for an audit (`make health`, offline)."""
    instances = _instances(root)
    lockfiles = sorted({lock for i in instances for lock in checklib.strings(i["lockfiles"], "lockfiles")})
    scanned = {} if report_text is not None else {lock: sha256(root / lock) for lock in lockfiles}
    text = scan(root, lockfiles) if report_text is None else report_text
    kept = root / REPORT
    kept.parent.mkdir(parents=True, exist_ok=True)
    kept.write_text(text, encoding="utf-8")
    findings = triage(read_report(text, REPORT, root), root)
    log = root / LOG
    log.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    said = {"ts": stamp, "findings": len(findings), "lockfiles": scanned}
    log.write_text(json.dumps(said) + "\n", encoding="utf-8")
    return findings


def main(argv: list[str] | None = None, root: Path = checklib.ROOT) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Audit the lockfiles for known vulnerabilities (R-CVE).")
    parser.add_argument("--report", help="triage this recorded OSV-Scanner report instead of scanning")
    args = parser.parse_args(argv)
    try:
        text = Path(args.report).read_text(encoding="utf-8") if args.report else None
        instances = _instances(root)
        findings = run(root, text)
        new = [] if text is not None else new_packages.problems(root)
    except (AuditError, new_packages.RegistryError, checklib.DataError, OSError) as e:
        print(str(e), file=sys.stderr)
        return 2
    if findings or new:
        print("\n\n".join(map(format_violation, [*(violation(instances[0], f) for f in findings), *new])))
        return 1
    print("No known vulnerability left to triage.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
