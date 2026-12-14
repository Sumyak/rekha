"""The planted tests' shared harness (section 05, "Every check must prove itself").

Each rule has a planted test in backend/tests/rules/planted/<rule slug>.py. It is three lines, and
the add-check skill writes them exactly as the render does:

    from tests.rules import harness
    def test_r_never_5_is_caught():
        harness.expect_broken("banned-api", "R-NEVER-5", harness.planted_banned_api("R-NEVER-5"))

`planted_<capability>(rule_id)` asks the capability's runner (tools/checks/<capability>.py) for a
breaking example of each of the rule's instances in tools/checks/<capability>.toml. `expect_broken`
writes the examples at their real paths, runs the check on them and expects it to fail with this
rule's message for every one, then removes them, pass or fail. Written by Rekha.
"""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CHECKS = ROOT / "tools" / "checks"
TIMEOUT_S = 600


def _checklib() -> Any:
    """tools/checks/checklib.py, which knows the data files and the runners."""
    if str(CHECKS) not in sys.path:
        sys.path.insert(0, str(CHECKS))
    return importlib.import_module("checklib")


@contextmanager
def plant(files: dict[str, str]) -> Iterator[list[str]]:
    """Write each file (a repo-relative path and its text), yield the paths, and remove the files and
    any folder made for them on the way out, even when the body fails. A file that already exists is
    never overwritten: that would destroy real work, so it stops here instead."""
    made: list[Path] = []
    folders: list[Path] = []
    try:
        for rel, text in files.items():
            path = ROOT / rel
            if path.exists() or path.is_symlink():
                raise FileExistsError(
                    f"{rel} already exists, so the planted example can't be written there. "
                    "Fix: if it is left over from a stopped run, delete it; otherwise choose another path."
                )
            missing = [p for p in reversed(path.parents) if not p.exists()]
            for folder in missing:
                folder.mkdir()
                folders.append(folder)
            path.write_text(text, encoding="utf-8")
            made.append(path)
        yield list(files)
    finally:
        for path in made:
            path.unlink(missing_ok=True)
        for folder in reversed(folders):
            if folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()


def run_check(capability: str, rule_id: str, paths: list[str]) -> subprocess.CompletedProcess[str]:
    """`tools/checks/run.py <capability> --rule <rule_id> <paths>`, as the repo's own checks run it."""
    return subprocess.run(
        [sys.executable, str(CHECKS / "run.py"), capability, "--rule", rule_id, *paths],
        cwd=ROOT,
        text=True,
        capture_output=True,
        timeout=TIMEOUT_S,
        check=False,
    )


def expect_broken(capability: str, rule_id: str, files: dict[str, str]) -> None:
    """Plant `files`, run the capability's check, and expect exit 1 with every planted file reported
    as broken under `rule_id` (section 05's message: `<rule_id> broken in <path>...`)."""
    assert files, f"{rule_id}: there is no planted example to write. Fix: give the rule an [[instance]]."
    with plant(files) as paths:
        done = run_check(capability, rule_id, paths)
    shown = f"exit {done.returncode}\n--- stdout\n{done.stdout}\n--- stderr\n{done.stderr}"
    assert done.returncode == 1, f"{rule_id}: the {capability} check should fail on the planted example.\n{shown}"
    assert done.stdout.startswith(f"{rule_id} broken in "), f"{rule_id}: the message isn't this rule's.\n{shown}"
    missed = [p for p in paths if not re.search(rf"^{re.escape(rule_id)} broken in {re.escape(p)}:", done.stdout, re.M)]
    assert not missed, f"{rule_id}: the check didn't catch {', '.join(missed)}.\n{shown}"


def planted(capability: str, rule_id: str) -> dict[str, str]:
    """A breaking example for each of the rule's instances, built by the capability's runner from
    the instance's own data (so the example follows the rule when the rule changes)."""
    lib = _checklib()
    instances = [i for i in lib.load_instances(capability) if i["rule"] == rule_id]
    assert instances, (
        f"{rule_id} has no [[instance]] in {lib.data_path(capability)}, so there is nothing to plant. "
        "Fix: add it (the add-check skill says how)."
    )
    runner = lib.runner(capability)
    files: dict[str, str] = {}
    for n, instance in enumerate(instances, 1):
        for path, text in runner.planted(instance, n, ROOT).items():
            assert path not in files, f"{rule_id}: two instances plant the same file {path}."
            files[path] = text
    return files


def __getattr__(name: str) -> Callable[[str], dict[str, str]]:
    """`planted_banned_api(rule_id)` is `planted("banned-api", rule_id)`, for every capability."""
    if name.startswith("planted_") and re.fullmatch(r"[a-z][a-z0-9_]*", name):
        capability = name.removeprefix("planted_").replace("_", "-")
        return lambda rule_id: planted(capability, rule_id)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
