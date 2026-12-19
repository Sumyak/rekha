"""Stand-ins for what a test can't run for real here (an installed repo, the test database, GitHub), written into a
`copy` so health calls them exactly as it calls the real ones: the same paths, arguments and output. The real runs
are in tests/health (Rekha's repo), on a repo that is set up.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from health import proof

# What tools/guard/planted.py prints for a rule whose every case was caught.
CAUGHT = "{rule} caught all 3 planted cases"
GUARD_RULES = [
    "R-SECRETS",
    "R-GIT",
    "R-MERGE",
    "R-TESTS",
    "R-GEN",
    "R-MIGR",
    "R-MAP",
    "R-ASK",
    "R-GUARDS",
    "R-DEPS",
    "R-DONE",
    "R-ROLESPLIT",
]


def script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def install(
    copy: Path,
    planted: dict[str, str] | None = None,
    *,
    versions: dict[str, str | None] | None = None,
    later: str = "",
) -> None:
    """The repo's own Python, with a pytest that writes the results it is told to: every planted file passes unless
    `planted` ({file name without .py: failed | skipped | missing | no-tool}) says otherwise; and the frontend's
    packages. Everything is installed at its pin but what `versions` says ({name: version, or None for "not there"};
    `python` is the Python's own). `later` is what `manage.py later_actions` prints; nothing: it fails."""
    told, have = versions or {}, {"python": "3.13.1", "packages": {}}
    pins = re.findall(r'"([A-Za-z0-9._-]+)(?:\[[^]]*\])?==([^";]+)"', (copy / "pyproject.toml").read_text())
    have["python"] = told.get("python") or have["python"]
    have["packages"] = {n: v for n, pin in pins if (v := told.get(n, pin)) is not None}
    frontend = json.loads((copy / "frontend/package.json").read_text())
    for name, pin in {**frontend["dependencies"], **frontend["devDependencies"]}.items():
        home = copy / "frontend/node_modules" / name
        home.mkdir(parents=True, exist_ok=True)
        if (version := told.get(name, pin)) is not None:
            (home / "package.json").write_text(json.dumps({"name": name, "version": version}))
    script(
        copy / ".venv/bin/python",
        f"""#!{sys.executable}
import json, sys
from pathlib import Path
told = json.loads({json.dumps(json.dumps(planted or {}))})
if "-c" in sys.argv:
    print({json.dumps(have)!r})
    sys.exit(0)
if "later_actions" in sys.argv:
    print({later!r})
    sys.exit(0 if {later!r} else 1)
junit = next(a.split("=", 1)[1] for a in sys.argv if a.startswith("--junitxml="))
cases = []
for path in sorted(Path({proof.PLANTED_DIR!r}).glob("r_*.py")):
    name, outcome = path.stem, told.get(path.stem, "passed")
    if outcome == "missing":
        continue
    inner = {{"failed": '<failure message="the check let it through"/>', "skipped": '<skipped message="not today"/>',
        "no-tool": '<failure message="it should fail on the planted example.">\\nexit 2\\n--- stderr\\n'
        "Semgrep isn't installed here (.rekha/venvs/semgrep is missing). Fix: run `make setup`.</failure>"}}
    cases.append(
        f'<testcase classname="backend.tests.rules.planted.{{name}}" name="test_{{name}}_is_caught">'
        + inner.get(outcome, "") + "</testcase>"
    )
Path(junit).write_text("<testsuites><testsuite>" + "".join(cases) + "</testsuite></testsuites>")
sys.exit(0 if "failed" not in told.values() else 1)
""",
    )


def guard_says(copy: Path, lines: list[str] | None = None, *, code: int = 0, without: tuple[str, ...] = ()) -> None:
    """tools/guard/planted.py prints `lines` after a "caught" line for every rule not in `without`."""
    said = [CAUGHT.format(rule=r) for r in GUARD_RULES if r not in without] + (lines or [])
    script(copy / proof.GUARD_PLANTED, f"import sys\nprint({chr(10).join(said)!r})\nsys.exit({code})\n")


def evidence_says(copy: Path, outcomes: dict[str, str] | None = None, *, docker: bool = True) -> None:
    """`tools/verify.py --evidence <ids>` answers "passed" for each id but those in `outcomes` (a part of the id)."""
    script(
        copy / "tools/verify.py",
        f"""import sys
assert sys.argv[1] == "--evidence", sys.argv
told = {outcomes or {}!r}
if not {docker}:
    print("evidence: NOT RUN  unit-py: Docker isn't running, so the database can't start.", file=sys.stderr)
    sys.exit(1)
for i in sys.argv[2:]:
    said = next((v for k, v in told.items() if k in i), "passed")
    print(f"{{said:<10}} {{i}}")
""",
    )


def git(copy: Path, *args: str) -> str:
    done = subprocess.run(
        [
            "git",
            *("-c", "user.name=t"),
            *("-c", "user.email=t@example.com"),
            *("-c", "commit.gpgsign=false"),
            *args,
        ],
        cwd=copy,
        check=True,
        capture_output=True,
        text=True,
        env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null"},
    )
    return done.stdout


def commit(copy: Path, message: str = "a change") -> str:
    """Everything in `copy` committed (a repo made on main the first time); the commit's id."""
    if not (copy / ".git").exists():
        git(copy, "init", "-q", "-b", "main")
    git(copy, "add", "-A")
    # Made without `git commit`, so no hook in the copy (a test's own stand-in) is run or stepped past.
    branch = git(copy, "symbolic-ref", "HEAD").strip()
    parent = [f"-p{rev}" for rev in git(copy, "for-each-ref", "--format=%(objectname)", branch).split()]
    made = git(copy, "commit-tree", git(copy, "write-tree").strip(), *parent, "-m", message).strip()
    git(copy, "update-ref", "HEAD", made)
    return made


def node(folder: Path, version: str = "v24.1.0") -> None:
    """A `node` that says this version, in a folder to put first on PATH."""
    script(folder / "node", f"#!/bin/sh\necho {version}\n")


def checks_say(copy: Path, **said: tuple[int, str]) -> None:
    """tools/checks/run.py answers (exit code, what it prints) for a check (`dep_cooldown=(1, "…")`), and 0 for the
    others. Code 2 is said on standard error, as the real one does."""
    script(
        copy / "tools/checks/run.py",
        f"""import sys
code, text = {said!r}.get(sys.argv[1].replace("-", "_"), (0, "No rule broken."))
print(text, file=sys.stderr if code == 2 else sys.stdout)
sys.exit(code)
""",
    )


def audit_says(copy: Path, report: str | None = None) -> None:
    """The audit's scanner answers with this report, or (None) can't reach the network. The rest is the real one."""
    path = copy / "tools/checks/dep_audit.py"
    start = 'if __name__ == "__main__":'
    body = (
        f"    return {report!r}"
        if report is not None
        else '    raise AuditError("osv.dev didn\'t answer. Fix: connect.")'
    )
    text = path.read_text(encoding="utf-8").split("# a test's scanner", 1)[0].split(start)[0].rstrip("\n")
    path.write_text(
        f"{text}\n\n\n# a test's scanner\ndef scan(root, lockfiles):\n{body}\n\n\n"
        f"{start}\n    raise SystemExit(main())\n",
        encoding="utf-8",
    )
