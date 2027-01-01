"""The secret-scan check (section 05, R-SECRETS' scan half): no secret is written in a file the repo
would commit.

Each [[instance]] in tools/checks/secret_scan.toml has:
    config   gitleaks' settings (tools/checks/scanners/gitleaks.toml: gitleaks' default rules)
    paths    globs of the files scanned (`**`: every file)
    message  what was found; fix: what to do instead

The files are the ones git would commit (tracked, or new and not ignored), so a git-ignored `.env`
is never read; outside a git repo, every file but installed and generated folders and `.env*`.
gitleaks' default rules skip some of them by path (lockfiles, pictures, fonts, PDFs, vendored
libraries such as jquery*.js, anything under a `venv/lib` folder); a secret there is not found. They
are copied to a temporary folder and gitleaks scans that, with the secrets redacted from its report,
so nothing it finds is ever printed. `gitleaks:allow` comments, a .gitleaksignore and a .gitleaks.toml
in the repo change nothing: a false positive gets an exception in .rekha/exceptions.toml whose target
is `<path>:<gitleaks rule>`. gitleaks is the pinned build `make setup` installs (scanners.py).
Written by Rekha; standard library only, plus gitleaks.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import checklib
import deplib
import exceptions
import scanners
import stack
from report import Violation

CAPABILITY = "secret-scan"
RULE_FILES = (".gitleaksignore",)  # gitleaks would read it from the scanned folder; it is never copied
MAX_BYTES = 10 * 1024 * 1024


def validate(instance: dict[str, Any]) -> None:
    if not isinstance(instance.get("config"), str) or not instance["config"]:
        raise checklib.DataError(
            f"{instance['rule']}: no `config` in {checklib.data_path(CAPABILITY)}. "
            'Fix: add config = "tools/checks/scanners/gitleaks.toml".'
        )
    if not checklib.strings(instance.get("paths"), "paths"):
        raise checklib.DataError(
            f'{instance["rule"]}: no `paths` in {checklib.data_path(CAPABILITY)}. Fix: add paths = ["**"].'
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [instance["config"], *checklib.strings(instance["paths"], "paths")]


def scanned(instance: dict[str, Any], files: list[str] | None, root: Path) -> list[str]:
    """The files to scan: what git would commit (or, outside git, every file but `.env*`), matching
    the instance's paths, and only the given files when there are some."""
    universe = deplib.committable(root)
    if universe is None:
        universe = [f for f in checklib.all_files(root) if not f.rsplit("/", 1)[-1].startswith(".env")]
    if files is not None:
        wanted = set(files)
        universe = [f for f in universe if f in wanted]
    patterns = checklib.strings(instance["paths"], "paths")
    return [f for f in universe if checklib.matches(f, patterns) and f.rsplit("/", 1)[-1] not in RULE_FILES]


def gitleaks(root: Path, config: str, files: list[str]) -> list[dict[str, Any]]:
    """gitleaks' findings in `files` (repo-relative), secrets redacted: [{"path", "line", "rule", "what"}]."""
    if not files:
        return []
    try:
        binary = scanners.path("gitleaks", root)
    except scanners.ScannerError as e:
        raise checklib.DataError(str(e)) from None
    settings = root / config
    if not settings.is_file():
        raise checklib.DataError(f"{config} is missing, so the secret scan has no rules. Fix: restore it from git.")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "src"
        for rel in files:
            path = root / rel
            if not path.is_file() or path.stat().st_size > MAX_BYTES:
                continue
            dest = source / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        report = Path(tmp) / "report.json"
        nothing = Path(tmp) / "no-ignores"
        nothing.mkdir()
        argv = [str(binary), "dir", str(source), "--config", str(settings), "--report-format", "json"]
        argv += ["--report-path", str(report), "--redact", "--no-banner", "--no-color", "--exit-code", "0"]
        argv += ["--log-level", "error", "--ignore-gitleaks-allow", "--gitleaks-ignore-path", str(nothing)]
        done = subprocess.run(argv, cwd=tmp, text=True, capture_output=True, check=False, timeout=600)
        if done.returncode != 0 or not report.is_file():
            raise checklib.DataError(
                f"gitleaks couldn't scan the files (exit {done.returncode}): {done.stderr.strip()[:800]}. "
                f"Fix: check {config} is gitleaks' format, or reinstall it with `make setup`."
            )
        try:
            found = json.loads(report.read_text(encoding="utf-8") or "[]")
        except json.JSONDecodeError:
            raise checklib.DataError("gitleaks' report isn't JSON. Fix: reinstall it with `make setup`.") from None
        out = []
        for item in found:
            try:
                rel = Path(item["File"]).resolve().relative_to(source.resolve()).as_posix()
            except (KeyError, ValueError):
                rel = str(item.get("File", "?"))
            # Only the rule and the place: the finding's Secret and Match fields are never read.
            out.append(
                {
                    "path": rel,
                    "line": item.get("StartLine"),
                    "rule": str(item.get("RuleID") or "unknown"),
                    "what": str(item.get("Description") or "a secret").strip(),
                }
            )
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        rule = instance["rule"]
        if files is None or exceptions.PATH in files:
            found += exceptions.problems(rule, root)
        excused = exceptions.excused(rule, root)
        expired = exceptions.expired(rule, root)
        for item in gitleaks(root, instance["config"], scanned(instance, files, root)):
            target = f"{item['path']}:{item['rule']}"
            if target in excused:
                continue
            what = f"{instance['message']}: gitleaks' {item['rule']} rule ({item['what'].rstrip('.')})"
            if target in expired:
                what += f"; its exception expired on {expired[target].expires.isoformat()}"
            fix = f"{instance['fix']} (target `{target}`)"
            found.append(Violation(rule, item["path"], item["line"], what, fix))
    return found


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A made-up API token in a new file of the app's code: gitleaks' generic-api-key rule catches it. It is
    built here, so no file of the repo holds it, and it is plainly not a real one."""
    validate(instance)
    slug = instance["rule"].lower().replace("-", "_")
    value = "rekha_planted_" + hashlib.sha256(f"{instance['rule']} {n}".encode()).hexdigest()[:24]
    side = next(iter(stack.SIDES.values()))
    python = side["language"] == "python"
    rel = f"{side['folder']}/_planted_{slug}_{n}.{'py' if python else 'ts'}"
    if not checklib.matches(rel, checklib.strings(instance["paths"], "paths")):
        raise checklib.DataError(f'{instance["rule"]}: the planted file {rel} isn\'t one `paths` names. Fix: add "**".')
    doc = "A planted secret: made up, and removed as soon as the check has run."
    doc, let = (f'"""{doc}"""', "") if python else (f"// {doc}", "export const ")
    return {rel: f'{doc}\n\n{let}planted_api_token = "{value}"\n'}
