"""The dep-cooldown check (section 05, R-COOLDOWN): a new release waits `days` before it is installed.

Each [[instance]] in tools/checks/dep_cooldown.toml has:
    days       the cooldown: 3, or 7 where something is at stake
    manifests  the files that set it, each of which must exist (pyproject.toml, pnpm-workspace.yaml,
               renovate.json)
    message    what was found; fix: what to do instead

Wherever they are in the repo:
- pyproject.toml ([tool.uv]) and uv.toml set `exclude-newer` to `days` (a relative span, such as
  "7 days"; a fixed date never moves, so it is no cooldown); `exclude-newer-package` lists only
  packages with an exception.
- uv.lock holds no file uploaded less than `days` ago (uv records each one's upload time), and no
  package whose age can't be known: one from a git repository or a URL, or with no upload time.
- pnpm-workspace.yaml sets `minimumReleaseAge` to `days` in minutes, lists in
  `minimumReleaseAgeExclude` only packages with an exception, and doesn't switch pnpm's own lockfile
  check off (`trustLockfile`, `minimumReleaseAgeStrict: false`, `minimumReleaseAgeIgnoreMissingTime`,
  however the value is spelled: pnpm reads `off` and `"false"` as false). Its settings are all in
  that file: no `include`, config packages or pnpmfile (.pnpmfile.cjs, whose hooks can set anything).
  pnpm itself refuses a pnpm-lock.yaml entry younger than the cooldown at each locked install.
- pnpm-lock.yaml holds no package from a git repository or a URL (the registry's cooldown can't hold
  for it).
- .npmrc sets none of these (pnpm reads them from pnpm-workspace.yaml).
- renovate.json waits `days` (`minimumReleaseAge`, with `internalChecksFilter: "strict"`), and no
  package rule waits less, except for packages with an exception.
An exception is an entry in .rekha/exceptions.toml with this rule and the package's name as target,
a reason, the day it was written, an expiry (at most 90 days later) and a decision: the per-package
exception an urgent fix gets.
Written by Rekha; standard library only.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any

import checklib
import deplib
import exceptions
from report import Violation

CAPABILITY = "dep-cooldown"
LOOSENERS = {  # pnpm settings that let a too-new release in, and the only value that doesn't
    "trustLockfile": False,
    "minimumReleaseAgeStrict": True,
    "minimumReleaseAgeIgnoreMissingTime": False,
}
NPMRC_KEYS = re.compile(r"^\s*(minimum-?release-?age[\w-]*|trust-?lockfile)\s*=", re.I | re.M)


def validate(instance: dict[str, Any]) -> None:
    days = instance.get("days")
    if not isinstance(days, int) or isinstance(days, bool) or days < 0:
        raise checklib.DataError(
            f"{instance['rule']}: `days` in {checklib.data_path(CAPABILITY)} must be a whole number of days. "
            "Fix: 3, or 7 where something is at stake (docs/facts.md)."
        )
    if not checklib.strings(instance.get("manifests"), "manifests"):
        raise checklib.DataError(
            f"{instance['rule']}: no `manifests` in {checklib.data_path(CAPABILITY)}. "
            'Fix: add manifests = ["pyproject.toml", "pnpm-workspace.yaml", "renovate.json"].'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return checklib.strings(instance["manifests"], "manifests")


def now() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)


class _Found:
    def __init__(self, instance: dict[str, Any], root: Path, every: list[str]):
        self.instance = instance
        self.root = root
        self.every = every
        self.rule = instance["rule"]
        self.days = instance["days"]
        self.excused = exceptions.excused(self.rule, root)
        self.expired = exceptions.expired(self.rule, root)
        self.out: list[Violation] = []

    def add(self, path: str, line: int | None, what: str, fix: str | None = None) -> None:
        detail = f"{self.instance['message']}: {what}"
        self.out.append(Violation(self.rule, path, line, detail, fix or self.instance["fix"]))

    def package_ok(self, name: str) -> tuple[bool, str]:
        """Whether an exception lets `name` skip the cooldown, and what to add to the message if not."""
        if name in self.excused or deplib.package_name(name) in self.excused:
            return True, ""
        gone = self.expired.get(name) or self.expired.get(deplib.package_name(name))
        return False, f" (its exception expired on {gone.expires.isoformat()})" if gone else ""

    def exception_fix(self, name: str, first: str = "remove it") -> str:
        return (
            f"{first}, or record a per-package exception in {exceptions.PATH}: rule {self.rule}, target "
            f"`{deplib.package_name(name)}`, a reason, the day it is written, an expiry at most 90 days later and "
            "a decision"
        )

    # --- uv -------------------------------------------------------------------------------------------------

    def uv_settings(self, rel: str) -> None:
        settings = deplib.uv_settings(rel, self.root)
        text = (self.root / rel).read_text(encoding="utf-8")
        name = rel.rsplit("/", 1)[-1]
        if name == "pyproject.toml" and settings is None and not deplib.is_uv_project(rel, self.root):
            return  # a tool's own settings file, not a Python project uv installs
        settings = settings or {}
        want = f'"{deplib.days_text(self.days)}"'
        value = settings.get("exclude-newer")
        line = deplib.line_of(text, r"^\s*exclude-newer\s*=")
        where = "[tool.uv]" if name == "pyproject.toml" else name
        if value is None:
            self.add(rel, None, f"{where} has no exclude-newer", f"add exclude-newer = {want} to {where}")
        elif not isinstance(value, str) or deplib.days_of(value) is None:
            self.add(rel, line, f"exclude-newer is {value!r}, a fixed date that never moves", f"set it to {want}")
        elif deplib.days_of(value) != self.days:
            self.add(rel, line, f"exclude-newer is {value!r}, not {want}", f"set exclude-newer = {want}")
        per_package = settings.get("exclude-newer-package") or {}
        if isinstance(per_package, dict):
            for package in per_package:
                ok, more = self.package_ok(package)
                if not ok:
                    line = deplib.line_of(text, rf"^\s*\"?{re.escape(package)}\"?\s*=") or deplib.line_of(
                        text, r"exclude-newer-package"
                    )
                    self.add(
                        rel,
                        line,
                        f"exclude-newer-package lets {package} skip the cooldown{more}",
                        self.exception_fix(package),
                    )

    def uv_lock(self, rel: str) -> None:
        text = (self.root / rel).read_text(encoding="utf-8")
        data = deplib.read_toml(self.root / rel, rel)
        cutoff = now() - datetime.timedelta(days=self.days)
        packages = data.get("package", [])
        for package in packages if isinstance(packages, list) else []:
            if not isinstance(package, dict):
                continue
            name, version = str(package.get("name", "?")), str(package.get("version", "?"))
            raw_source, raw_wheels = package.get("source"), package.get("wheels")
            source = raw_source if isinstance(raw_source, dict) else {}
            wheels = raw_wheels if isinstance(raw_wheels, list) else []
            files = ([package["sdist"]] if isinstance(package.get("sdist"), dict) else []) + [
                w for w in wheels if isinstance(w, dict)
            ]
            line = deplib.line_of(text, rf'^name = "{re.escape(name)}"\nversion = "{re.escape(version)}"')
            unknown = None  # why its age can't be known
            if "git" in source or "url" in source:
                unknown = f"comes from {'a git repository' if 'git' in source else 'a URL'}, not a package index, "
                unknown += "so no cooldown holds for it"
            elif "registry" in source and any(not f.get("upload-time") for f in files):
                unknown = "has no upload time, so its age can't be known"
            if unknown:
                ok, more = self.package_ok(name)
                if not ok:
                    self.add(
                        rel,
                        line,
                        f"{name} {version} {unknown}{more}",
                        self.exception_fix(name, "depend on a release from the package index"),
                    )
                continue
            newest = max((str(f["upload-time"]) for f in files if f.get("upload-time")), default=None)
            if newest is None:
                continue  # the project itself, or a folder in the repo
            try:
                when = datetime.datetime.fromisoformat(newest.replace("Z", "+00:00"))
            except ValueError:
                self.add(
                    rel, line, f"{name} {version} has an upload time that isn't a time ({newest!r})", "run `uv lock`"
                )
                continue
            if when.tzinfo is None:
                when = when.replace(tzinfo=datetime.UTC)
            if when <= cutoff:
                continue
            ok, more = self.package_ok(name)
            if ok:
                continue
            self.add(
                rel,
                line,
                f"{name} {version} has a file uploaded {when.date().isoformat()}, less than "
                f"{deplib.days_text(self.days)} ago{more}",
                f"lock it again with the cooldown on (`uv lock`), or record an exception: {self.exception_fix(name)}",
            )

    # --- pnpm -------------------------------------------------------------------------------------------------------

    def pnpm(self, rel: str) -> None:
        settings, lines = deplib.pnpm_workspace(rel, self.root)
        minutes = self.days * 24 * 60
        value = settings.get("minimumReleaseAge")
        if value is None:
            self.add(rel, None, "minimumReleaseAge isn't set", f"add `minimumReleaseAge: {minutes}`")
        elif value != minutes:
            self.add(
                rel,
                lines.get("minimumReleaseAge"),
                f"minimumReleaseAge is {value!r} minutes, not {minutes} ({deplib.days_text(self.days)})",
                f"set `minimumReleaseAge: {minutes}`",
            )
        for key, safe in LOOSENERS.items():
            if key in settings and deplib.switch(settings[key]) is not safe:
                value = settings[key]
                shown = str(value).lower() if isinstance(value, bool) else str(value)
                self.add(
                    rel,
                    lines[key],
                    f"{key}: {shown} lets a release younger than the cooldown in",
                    f"remove `{key}`",
                )
        for path, line, what, fix in deplib.pnpm_settings_elsewhere(rel, settings, lines, self.every, "the cooldown"):
            self.add(path, line, what, fix)
        excluded = settings.get("minimumReleaseAgeExclude")
        if excluded is not None and not isinstance(excluded, list):
            self.add(rel, lines.get("minimumReleaseAgeExclude"), "minimumReleaseAgeExclude isn't a list")
            excluded = []
        for entry in excluded or []:
            ok, more = self.package_ok(str(entry))
            if not ok:
                self.add(
                    rel,
                    lines.get("minimumReleaseAgeExclude"),
                    f"minimumReleaseAgeExclude lets {entry} skip the cooldown{more}",
                    self.exception_fix(str(entry)),
                )

    def pnpm_lock(self, rel: str) -> None:
        text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        for line, name in deplib.pnpm_locked_elsewhere(text):
            ok, more = self.package_ok(name)
            if not ok:
                self.add(
                    rel,
                    line,
                    f"{name} comes from a git repository or a URL, not the registry, so no cooldown holds for it{more}",
                    self.exception_fix(name, "depend on a release from the registry"),
                )

    def npmrc(self, rel: str) -> None:
        text = (self.root / rel).read_text(encoding="utf-8", errors="replace")
        for m in NPMRC_KEYS.finditer(text):
            self.add(
                rel,
                text.count("\n", 0, m.start()) + 1,
                f"{m.group(1)} is set in .npmrc, beside the cooldown in pnpm-workspace.yaml",
                "remove it from .npmrc; the cooldown and its exceptions are in pnpm-workspace.yaml",
            )

    # --- renovate ---------------------------------------------------------------------------------------------------

    def renovate(self, rel: str) -> None:
        text = (self.root / rel).read_text(encoding="utf-8")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise checklib.DataError(f"{rel} isn't valid JSON ({e}). Fix: correct it.") from None
        if not isinstance(data, dict) or not isinstance(data.get("packageRules", []), list):
            raise checklib.DataError(
                f"{rel} isn't a Renovate configuration (an object, with packageRules a list), so its cooldown "
                "can't be checked. Fix: correct it."
            )
        want = deplib.days_text(self.days)
        value = data.get("minimumReleaseAge")
        line = deplib.line_of(text, r'"minimumReleaseAge"')
        if not isinstance(value, str) or deplib.days_of(value) != self.days:
            self.add(rel, line, f"Renovate's minimumReleaseAge is {value!r}, not {want!r}", f'set "{want}"')
        if data.get("internalChecksFilter") != "strict":
            self.add(
                rel,
                deplib.line_of(text, r'"internalChecksFilter"'),
                'Renovate opens update PRs before the cooldown is over (internalChecksFilter isn\'t "strict")',
                'set "internalChecksFilter": "strict"',
            )
        for n, package_rule in enumerate(data.get("packageRules", []), 1):
            if not isinstance(package_rule, dict) or "minimumReleaseAge" not in package_rule:
                continue
            age = package_rule["minimumReleaseAge"]
            days = deplib.days_of(age) if isinstance(age, str) else None
            if days is not None and days >= self.days:
                continue
            names = package_rule.get("matchPackageNames")
            names = names if isinstance(names, list) and names else ["(every package it matches)"]
            for name in names:
                ok, more = self.package_ok(str(name))
                if not ok:
                    self.add(
                        rel,
                        line,
                        f"package rule {n} lets {name} through after {age!r}, less than {want}{more}",
                        self.exception_fix(str(name)),
                    )


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    every = checklib.all_files(root)
    # An exception or a pnpmfile changes what holds for the other files, so everything is looked at.
    whole = files is None or any(f == exceptions.PATH or f.rsplit("/", 1)[-1] in deplib.PNPMFILES for f in files)
    given = set(files or [])
    wanted = every if whole else [f for f in every if f in given]
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        f = _Found(instance, root, every)
        if files is None or exceptions.PATH in files:
            f.out += exceptions.problems(f.rule, root)
        for rel in wanted:
            name = rel.rsplit("/", 1)[-1]
            if name in ("pyproject.toml", "uv.toml"):
                f.uv_settings(rel)
            elif name == "uv.lock":
                f.uv_lock(rel)
            elif name == "pnpm-workspace.yaml":
                f.pnpm(rel)
            elif name == "pnpm-lock.yaml":
                f.pnpm_lock(rel)
            elif name == ".npmrc":
                f.npmrc(rel)
            elif name == "renovate.json":
                f.renovate(rel)
        found += f.out
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A project whose settings switch the cooldown off, and a lock with a release uploaded today."""
    validate(instance)
    base = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    today = now().strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        f"{base}/pyproject.toml": (
            '[project]\nname = "planted"\nversion = "0"\ndependencies = []\n\n[tool.uv]\nexclude-newer = "0 days"\n'
        ),
        f"{base}/uv.lock": (
            'version = 1\nrequires-python = ">=3.13"\n\n[[package]]\nname = "planted-release"\nversion = "1.0.0"\n'
            'source = { registry = "https://pypi.org/simple" }\n'
            f'sdist = {{ url = "https://example.invalid/planted-release-1.0.0.tar.gz", hash = "sha256:{"0" * 64}", '
            f'size = 1, upload-time = "{today}" }}\n'
        ),
        f"{base}/pnpm-workspace.yaml": "packages: []\nminimumReleaseAge: 0\n",
    }
