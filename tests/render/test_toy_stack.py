"""A stack with no screens, no database and no API renders with nothing added to core, and its repo speaks of nothing
it doesn't have (spec section 06)."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from rekha.pack import load_pack
from rekha.profile import load_profile
from rekha.rules import dropped_rules
from tests.toy import render_toy, toy_root

# What only another stack has. The tools are left out: core's serve every stack, and look for a thing before they
# speak of it; the real run below reads what they say.
ELSEWHERE = re.compile(r"django|manage\.py|backend/|frontend/|postgres|make (?:dev|e2e|api|screens|new-)", re.I)


@pytest.fixture(scope="module")
def toy(tmp_path_factory) -> Path:
    return render_toy(tmp_path_factory.mktemp("toy"))


def _texts(repo: Path) -> list[str]:
    files = [p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file() and "__pycache__" not in p.parts]
    return sorted(
        f
        for f in files
        if not re.match(r"tools/.*\.py$|\.claude/guard/|\.rekha/(tools|manifest|profile|as-written)", f)
    )


def test_its_pages_name_nothing_of_another_stack(toy):
    found = [
        f"{rel}:{n}: {line.strip()[:120]}"
        for rel in _texts(toy)
        for n, line in enumerate((toy / rel).read_text(encoding="utf-8").splitlines(), 1)
        if ELSEWHERE.search(line)
    ]
    assert not found


def test_a_make_target_its_pages_name_is_there(toy):
    targets = set(re.findall(r"^([a-z][a-z-]*):", (toy / "Makefile").read_text(encoding="utf-8"), re.M))
    named = {m for rel in _texts(toy) for m in re.findall(r"`make ([a-z][a-z-]*)", (toy / rel).read_text("utf-8"))}
    assert named and named <= targets


def test_a_rule_without_a_check_is_dropped_and_said(toy, tmp_path):
    pack = load_pack(toy_root(tmp_path / "rekha"), "toy-cli")
    gone = {rule.id for rule in dropped_rules(load_profile(toy / ".rekha" / "profile.json"), pack)}
    assert {"R-LAYERS", "R-SAST"} <= gone
    assert not {"R-CLOCK", "R-SECRETS", "R-LOCK"} & gone


@pytest.mark.sample
def test_it_runs_from_nothing_to_the_top_health_level(toy):
    """`make setup`, `make verify` with its planted violations, a broken rule refused, `make health` at level 3."""

    def make(*args: str, code: int = 0) -> str:
        done = subprocess.run(["make", *args], cwd=toy, text=True, capture_output=True, check=False, timeout=900)
        assert (done.returncode == 0) == (code == 0), done.stdout[-3000:] + done.stderr[-3000:]
        return done.stdout + done.stderr

    def git(*args: str) -> None:
        who = ["-c", "user.name=Toy", "-c", "user.email=toy@example.invalid"]
        subprocess.run(["git", *who, *args], cwd=toy, check=True, capture_output=True)

    make("setup")
    git("add", "-A")
    git("commit", "--no-verify", "-m", "Start")
    assert "passed  verify" in make("verify")
    assert "logic.js:1" in make("context", "MODULE=greetings")
    assert "Level 3: Current" in make("health")
    logic = toy / "src/greetings/logic.js"
    logic.write_text(logic.read_text("utf-8") + 'export const page = () => fetch("/x");\n', encoding="utf-8")
    assert "R-NEVER-1 broken in src/greetings/logic.js" in make("verify", code=1)
