"""Stand-ins for what a test can't run for real here (an installed repo, the test database, GitHub), written into a
`copy` so health calls them exactly as it calls the real ones: the same paths, arguments and output. The real runs
are in tests/health (Rekha's repo), on a repo that is set up.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import json
import os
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


def install(copy: Path, planted: dict[str, str] | None = None) -> None:
    """The repo's own Python, with a pytest that writes the results it is told to: every planted file passes unless
    `planted` ({file name without .py: failed | skipped | missing | no-tool}) says otherwise; and the frontend's
    packages."""
    (copy / "frontend/node_modules").mkdir(exist_ok=True)
    script(
        copy / ".venv/bin/python",
        f"""#!{sys.executable}
import json, sys
from pathlib import Path
told = json.loads({json.dumps(json.dumps(planted or {}))})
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
