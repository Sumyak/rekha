"""The sast check (section 05, R-SAST): code with the common security flaws AI-written code has is
caught before review.

Each [[instance]] in tools/checks/sast.toml has:
    python          globs of the Python code ruff's security rules (flake8-bandit, `S`) read; left out where
                    the app has none
    ruff_select     the rule codes, and ruff_ignore: the ones left out everywhere (too noisy to triage)
    test_files      globs of tests, fixtures and demo data, where test_ignore's codes (made-up
                    passwords, temporary paths, SQL text) are left out too
    selectors       for a side written in TypeScript: ESLint selectors over selector_files of selector_side, each
                    {code, selector, what, fix} (banned_api.py runs them); left out where the app has none
    semgrep         true where something is at stake: Semgrep runs the pack's rules (semgrep_config) over
                    semgrep_files
    message         what was found; fix: what to do instead

`# noqa` and `# nosemgrep` comments don't hide a finding, and neither does a file's place or name:
migrations and generated files are read too (hand-written code runs from a migration as well), only
the planted tests are left out. A false positive gets an exception in
.rekha/exceptions.toml whose target is `<path>:<code>` (a ruff code such as S602, a selector's code, or
the Semgrep rule's id). Semgrep runs from its own environment (.rekha/venvs/semgrep, which `make setup` makes
from tools/checks/scanners/semgrep/), so none of its packages is in the app's.
Written by Rekha; standard library only, plus ruff and Semgrep.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import checklib
import exceptions
import stack
from report import Violation

CAPABILITY = "sast"
SEMGREP = ".rekha/venvs/semgrep/bin/semgrep"
CHUNK = 200


def validate(instance: dict[str, Any]) -> None:
    selectors = instance.get("selectors", [])
    if not isinstance(selectors, list) or any(
        not isinstance(s, dict) or not all(isinstance(s.get(k), str) for k in ("code", "selector", "what", "fix"))
        for s in selectors
    ):
        raise checklib.DataError(
            f"{instance['rule']}: each of `selectors` has a code, a selector, what it finds and a fix. Fix: add them."
        )
    if selectors:
        if instance.get("selector_side") not in stack.SIDES or not checklib.strings(
            instance.get("selector_files"), "selector_files"
        ):
            raise checklib.DataError(
                f"{instance['rule']}: `selectors` need selector_side and selector_files. Fix: restore them from git."
            )
    for key in ("python", "ruff_select") if "python" in instance or not (instance.get("semgrep") or selectors) else ():
        if not checklib.strings(instance.get(key), key):
            raise checklib.DataError(
                f"{instance['rule']}: no `{key}` in {checklib.data_path(CAPABILITY)}. Fix: restore it from git."
            )
    if not isinstance(instance.get("semgrep", False), bool):
        raise checklib.DataError(f"{instance['rule']}: `semgrep` must be true or false. Fix: correct it.")
    config, files = instance.get("semgrep_config"), instance.get("semgrep_files")
    if instance.get("semgrep") and not (isinstance(config, str) and checklib.strings(files, "semgrep_files")):
        raise checklib.DataError(
            f"{instance['rule']}: Semgrep is on, but semgrep_config or semgrep_files is missing. Fix: restore them."
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    out = checklib.strings(instance.get("python"), "python")
    out += checklib.strings(instance.get("selector_files"), "selector_files")
    if instance.get("semgrep"):
        out += [instance["semgrep_config"], *checklib.strings(instance["semgrep_files"], "semgrep_files")]
    return out


def _chunks(items: list[str]) -> Iterable[list[str]]:
    for start in range(0, len(items), CHUNK):
        yield items[start : start + CHUNK]


def _code_files(globs: list[str], files: list[str] | None, root: Path) -> list[str]:
    """The code to read. Unlike the other checks, migrations and generated files are read too: only
    the planted tests (which name flaws on purpose) are left out."""
    universe = checklib.all_files(root) if files is None else files
    planted = (f"{checklib.PLANTED_DIR}/**",)
    return [
        f for f in universe if checklib.matches(f, globs) and not checklib.matches(f, planted) and (root / f).is_file()
    ]


def ruff(files: list[str], select: list[str], ignore: list[str], root: Path) -> list[dict[str, Any]]:
    """Ruff's findings for `select` minus `ignore`: [{"path", "line", "code", "what"}]."""
    if not files:
        return []
    config = ["[lint]", f"select = {json.dumps(select)}", f"ignore = {json.dumps(ignore)}"]
    out: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "ruff.toml"
        path.write_text("\n".join(config) + "\n", encoding="utf-8")
        for part in _chunks(files):
            argv = [sys.executable, "-m", "ruff", "check", "--config", str(path), "--output-format", "json"]
            argv += ["--no-cache", "--ignore-noqa", "--exit-zero", "--", *part]
            done = subprocess.run(argv, cwd=root, text=True, capture_output=True, check=False)
            if done.returncode != 0 or not done.stdout.lstrip().startswith("["):
                if "No module named ruff" in done.stderr:
                    raise checklib.DataError("ruff isn't installed here. Fix: run `make setup`.")
                raise checklib.DataError(f"ruff couldn't check the files: {done.stderr.strip()[:800]}")
            for item in json.loads(done.stdout):
                if not item.get("code"):
                    continue  # a file that doesn't parse: the lint step reports it
                rel = (checklib.rel_paths([item["filename"]], root) or [item["filename"]])[0]
                what = str(item.get("message") or "").strip()
                out.append({"path": rel, "line": item["location"]["row"], "code": item["code"], "what": what})
    return out


def semgrep(files: list[str], config: str, root: Path) -> list[dict[str, Any]]:
    """Semgrep's findings with the pack's rules: [{"path", "line", "code", "what", "fix"}]."""
    if not files:
        return []
    binary = root / SEMGREP
    if not binary.is_file():
        raise checklib.DataError(
            f"Semgrep isn't installed here ({SEMGREP} is missing), so R-SAST's Semgrep rules can't run. "
            "Fix: run `make setup`."
        )
    if not (root / config).is_file():
        raise checklib.DataError(f"{config} is missing, so Semgrep has no rules. Fix: restore it from git.")
    out: list[dict[str, Any]] = []
    for part in _chunks(files):
        argv = [str(binary), "scan", "--config", config, "--json", "--metrics", "off", "--disable-version-check"]
        argv += ["--disable-nosem", "--quiet", "--no-git-ignore", "--", *part]
        done = subprocess.run(argv, cwd=root, text=True, capture_output=True, check=False, timeout=900)
        try:
            data = json.loads(done.stdout or "{}")
        except json.JSONDecodeError:
            data = {}
        errors = [e for e in data.get("errors", []) if e.get("level") == "error"]
        if done.returncode not in (0, 1) or "results" not in data or errors:
            detail = "; ".join(str(e.get("message", "")).strip() for e in errors) or done.stderr.strip()[-800:]
            raise checklib.DataError(f"Semgrep couldn't check the files (exit {done.returncode}): {detail[:800]}")
        for item in data["results"]:
            extra = item.get("extra") or {}
            code = str(item.get("check_id", "semgrep")).rsplit(".", 1)[-1]
            out.append(
                {
                    "path": (checklib.rel_paths([item["path"]], root) or [item["path"]])[0],
                    "line": (item.get("start") or {}).get("line"),
                    "code": code,
                    "what": " ".join(str(extra.get("message", "")).split()),
                    "fix": str((extra.get("metadata") or {}).get("fix") or ""),
                }
            )
    return out


def selected(instance: dict[str, Any], files: list[str] | None, root: Path) -> list[dict[str, Any]]:
    """What the instance's selectors find, in the shape the other two give."""
    selectors = instance.get("selectors", [])
    read = _code_files(checklib.strings(instance.get("selector_files"), "selector_files"), files, root)
    if not selectors or not read:
        return []
    import banned_api  # beside this file wherever a side is written in TypeScript

    named = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    checks = [{"kind": "selector", "pattern": s["selector"], "files": read, "named": named} for s in selectors]
    return [
        {"path": path, "line": line, **{k: selectors[n][k] for k in ("code", "what", "fix")}}
        for n, path, line in banned_api.ask_eslint(instance["selector_side"], checks, root)
    ]


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    for instance in instances:
        validate(instance)
        rule = instance["rule"]
        if files is None or exceptions.PATH in files:
            found += exceptions.problems(rule, root)
        select = checklib.strings(instance.get("ruff_select"), "ruff_select")
        ignore = checklib.strings(instance.get("ruff_ignore"), "ruff_ignore")
        tests = checklib.strings(instance.get("test_files"), "test_files")
        python = _code_files(checklib.strings(instance.get("python"), "python"), files, root)
        items = ruff([f for f in python if not checklib.matches(f, tests)], select, ignore, root)
        test_ignore = ignore + checklib.strings(instance.get("test_ignore"), "test_ignore")
        items += ruff([f for f in python if checklib.matches(f, tests)], select, test_ignore, root)
        items += selected(instance, files, root)
        if instance.get("semgrep"):
            code = _code_files(checklib.strings(instance["semgrep_files"], "semgrep_files"), files, root)
            items += semgrep(code, instance["semgrep_config"], root)
        excused = exceptions.excused(rule, root)
        expired = exceptions.expired(rule, root)
        for item in items:
            target = f"{item['path']}:{item['code']}"
            if target in excused:
                continue
            what = f"{instance['message']}: {item['code']} {item['what'].rstrip('.')}"
            if target in expired:
                what += f"; its exception expired on {expired[target].expires.isoformat()}"
            own = item.get("fix") or (f"see `uv run ruff rule {item['code']}`" if item["code"][:1] == "S" else "")
            fix = f"{instance['fix']} (target `{target}`)"
            fix = f"{own.rstrip('.')}. {fix}" if own else fix
            found.append(Violation(rule, item["path"], item["line"], what, fix))
    return found


# One flaw of each kind a planted test shows, by the ending of the file it is put in.
FLAWS = {
    ".py": '"""A planted flaw: removed as soon as the check has run."""\n\nimport subprocess\n\n\n'
    "def run(command: str) -> None:\n    subprocess.run(command, shell=True, check=True)\n",
    ".tsx": "// A planted flaw: removed as soon as the check has run.\n"
    "export function Planted({ html }: { html: string }) {\n"
    "  return <div dangerouslySetInnerHTML={{ __html: html }} />;\n}\n",
    ".ts": "// A planted flaw: removed as soon as the check has run.\n"
    "export const planted = (code: string): unknown => eval(code);\n",
}


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """A command run through the shell (ruff's S602); text run as code where selectors read TypeScript; where Semgrep
    runs, also raw HTML put into a React page, or text run as code where there are no pages (the pack's own rules)."""
    validate(instance)
    name = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    python = checklib.strings(instance.get("python"), "python")
    read = checklib.strings(instance["semgrep_files"], "semgrep_files") if instance.get("semgrep") else []
    wanted = [(python, ".py")] if python else []
    if instance.get("selectors"):
        wanted.append((checklib.strings(instance.get("selector_files"), "selector_files"), ".ts"))
    if pages := next((e for e in (".tsx", ".ts") if any(g.endswith(e) for g in read)), None):
        wanted.append((read, pages))
    files = {}
    for globs, ending in wanted:
        glob = next((g for g in globs if g.endswith(ending)), "")
        rel = glob.partition("**")[0] + name + ending
        if "**" not in glob or not checklib.matches(rel, globs):
            raise checklib.DataError(
                f"{instance['rule']}: no glob in {checklib.data_path(CAPABILITY)} names a folder's {ending} files. "
                f'Fix: add one such as "<folder>/**/*{ending}".'
            )
        files[rel] = FLAWS[ending]
    return files
