"""Feature plans in a rendered repo (plan 08 T10): the script and its README are rendered, the `plans` step passes
on a fresh repo, and the clarify step reads the ask-or-decide line from the real `docs/facts.md` and writes on the
real spec page (R069, R070). The script itself is tested on hand-built trees in tests/core/test_plan.py."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

import rekha
from tests.pack.conftest import render_variant, sample_folder_name


def tool(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "tools/plan.py", *args], cwd=repo, text=True, capture_output=True)


def copy(src: Path, dest: Path) -> Path:
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist"))
    return dest


def first_module(repo: Path) -> str:
    text = (repo / "architecture/layers.toml").read_text()
    names = re.findall(r'"([a-z][a-z0-9_]*)"', text.split("layers", 1)[1].split("\n\n", 1)[0])
    return next(n for n in names if (repo / f"docs/spec/{n}.md").exists())


def filled(repo: Path, name: str, questions: list[str]) -> None:
    path = repo / f"docs/plans/active/{name}.md"
    text = re.sub(r"\(to write[^)]*\)", "Written", path.read_text())
    table = "| Id | Kind | Module | Point | Pick | Files | Status |\n|---|---|---|---|---|---|---|\n"
    text = text.replace(table, table + "".join(q + "\n" for q in questions))
    path.write_text(text)


def test_a_rendered_repo_has_the_plan_script_and_its_readme(repo):
    script = repo / "tools/plan.py"
    assert script.read_bytes() == (rekha.CORE / "templates/tools/plan.py").read_bytes()
    assert script.stat().st_mode & 0o111
    readme = (repo / "docs/plans/README.md").read_text()
    assert readme.startswith("---\nlast_verified: ")
    for row in (
        "| A setup fact | `docs/facts.md` |",
        "| A multi-PR feature's acceptance state, slices and next step | `docs/plans/active/<name>.md` |",
        "| A trap | The module's `AGENTS.md` |",
    ):
        assert row in readme
    assert "never defaulted, inferred or counted in the 5" in readme
    done = tool(repo, "check")
    assert done.returncode == 0, done.stdout + done.stderr


def test_clarify_reads_ask_or_decide_from_the_rendered_facts(rendered, tmp_path):
    ask = copy(rendered("min-low"), tmp_path / sample_folder_name("ask"))
    decide = render_variant(tmp_path, sample_folder_name("decide"), lambda d: d["answers"].update({"C3": "decide"}))
    for repo, how in ((ask, "ask"), (decide, "decide")):
        module = first_module(repo)
        assert tool(repo, "new", "first-feature", "--modules", module).returncode == 0
        gap = f"| Q1 | gap | {module} | Can a customer undo it? | No undo | | open |"
        migration = f"backend/modules/{module}/migrations/0002_x.py"
        approval = f"| Q2 | approval | {module} | A new table | Add it | {migration} | open |"
        filled(repo, "first-feature", [gap, approval])
        # the rendered spec page says `Purpose: unknown`, and this module owns the plan: no question is demanded
        # for it (R070 3d: only when it blocks choosing the owning module, which the agent raises as a row)
        spec = repo / f"docs/spec/{module}.md"
        before = spec.read_text()
        done = tool(repo, "clarify", "first-feature", "--pr", "7", "--today", "2027-02-10")
        assert done.returncode == 0 and "purpose" not in (done.stdout + done.stderr).lower(), done.stdout
        spec.write_text(before)
        (repo / "docs/plans/active/first-feature.md").unlink()
        assert tool(repo, "new", "first-feature", "--modules", module).returncode == 0
        # raised because it blocks choosing the owner: one of the points
        purpose = f"| Q3 | purpose | {module} | What is {module} for? | Taking the first orders | | open |"
        filled(repo, "first-feature", [gap, approval, purpose])
        done = tool(repo, "clarify", "first-feature", "--pr", "7", "--today", "2027-02-10")
        assert done.returncode == 0, done.stdout + done.stderr
        page = (repo / f"docs/spec/{module}.md").read_text()
        assert "0002_x.py" in done.stdout.split("Approvals", 1)[1]
        if how == "ask":
            assert "Questions for the owner" in done.stdout and "(agent default, 2027" not in page
        else:
            assert "Questions for the owner" not in done.stdout
            agents = page.split("## Current behaviour set by agents", 1)[1].split("\n## ", 1)[0]
            assert "- Current behaviour (agent default, 2027-02-10, PR #7): No undo" in agents
            assert "\nPurpose: Taking the first orders\n" in page and "None yet." not in agents
        assert tool(repo, "check").returncode == 0
