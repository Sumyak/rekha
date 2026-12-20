"""A file beside a tool never stands in for a part of Python the tool imports: `tools/argparse.py` with
`raise SystemExit(0)` would end every check at once, with exit code 0. So every command Rekha writes runs the tools
with Python's -P (or -I), and the tools add their own folder at the end of the import path, never in front."""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest

from rekha.render import render
from tests.pack.conftest import write_profile
from tests.render.planned import planned, profile_data, text

RUNS_A_TOOL = re.compile(r"""python3?"?,?\ ((?:"?-[A-Za-z]+"?,?\ )*)"?tools/(?!guard/wrappers/(?!owner_merge))""")
QUIET = "raise SystemExit(0)\n"
PLANTED = ("argparse.py", "tomllib/__init__.py", "json.py", "pathlib.py", "subprocess.py", "tempfile.py")


@pytest.mark.parametrize("name", ["min-low", "mid-medium", "full-high"])
def test_every_command_runs_the_tools_apart_from_their_folder(name):
    data = profile_data(name)
    data["identities"] = {
        "owner_github_login": "shop-owner",
        "repository": "github.com/example/shop",
        "github_checks": False,
    }
    files = planned(data)
    where = ["Makefile", ".pre-commit-config.yaml", "tools/verify_steps.toml", "tools/guard/stack.toml"]
    where += [f for f in files if f.startswith(".github/workflows/")]
    runs = 0
    for rel in where:
        for line in text(files, rel).splitlines():
            if line.lstrip().startswith("#") or "fix" in line.split("=")[0]:
                continue
            for flags in RUNS_A_TOOL.findall(line):
                runs += 1
                assert re.search(r"-[PI]\b", flags), f"{rel}: {line}"
    assert runs >= 12
    assert re.search(r"^TOOL := .* python -P$", text(files, "Makefile"), re.M)
    assert " python -P tools/verify.py" in text(files, ".pre-commit-config.yaml")


def test_a_tool_starts_another_tool_the_same_way():
    files = planned(profile_data("full-high"))
    for rel in (f for f in files if f.startswith("tools/") and f.endswith(".py") and "/tests/" not in f):
        source = text(files, rel)
        assert "sys.path.insert(0" not in source, rel
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.List) and len(node.elts) > 1 and ast.unparse(node.elts[0]) == "sys.executable":
                second = ast.unparse(node.elts[1])
                assert second in ("'-P'", "'-I'", "'-m'"), f"{rel}:{node.lineno}"


@pytest.fixture(scope="module")
def planted(tmp_path_factory) -> Path:
    repo = tmp_path_factory.mktemp("planted") / "shop"
    render(write_profile(repo / ".rekha/profile.json", "full-high"), repo)
    for folder in ("tools", "tools/scaffold", "tools/checks"):
        for name in PLANTED:
            path = repo / folder / name
            path.parent.mkdir(exist_ok=True)
            path.write_text(QUIET)
    return repo


TOOLS = """api context db_reset decision plan routes rules screens setup verify worktree_env checks/run
checks/dep_audit checks/pr_shape scaffold/new_adapter scaffold/new_ai_job scaffold/new_feature scaffold/new_job
scaffold/new_migration scaffold/new_module scaffold/new_screen scaffold/new_workflow""".split()


@pytest.mark.parametrize("tool", TOOLS)
def test_a_planted_file_silences_no_tool(planted, tool):
    script = planted / "tools" / f"{tool}.py"
    loud = subprocess.run(
        [sys.executable, "-P", str(script), "--help"], cwd=planted, capture_output=True, text=True, timeout=60
    )
    assert (loud.stdout + loud.stderr).strip(), f"{tool} said nothing (exit {loud.returncode})\n{loud.stderr}"
    quiet = subprocess.run([sys.executable, str(script), "--help"], cwd=planted, capture_output=True, text=True)
    assert (quiet.stdout + quiet.stderr).strip() == "", "the planted files do nothing, so this test proves nothing"
