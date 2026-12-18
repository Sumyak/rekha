"""The rendered files and the scaffolds' files pass the repo's own format and lint checks at every name length the
interview accepts (a role, module or feature name is at most `CODE_NAME_MAX` characters).

An owner's first `make verify` must not stop on Rekha's own files, so each name length is rendered and the pinned
formatters (ruff format, ruff check, prettier) are run over the result, and the same for every scaffold."""

from __future__ import annotations

import functools
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import rekha
from rekha.pack import load_pack
from rekha.profile import CODE_NAME_MAX
from tests.helpers import load
from tests.pack.conftest import render_variant, run, sample_folder_name

NAMES = {  # short, the samples', ordinary but longer than the samples', and the longest the interview accepts
    "short": ("a", "b", "c"),
    "sample": ("staff", "stock", "count_item"),
    "long": ("clinic_administrator", "prescriptions", "upload_prescription_photo"),
    "max": (
        "role_" + "r" * (CODE_NAME_MAX - 5),
        "module_" + "m" * (CODE_NAME_MAX - 7),
        "feature_" + "f" * (CODE_NAME_MAX - 8),
    ),
    "max-role-only": ("role_" + "r" * (CODE_NAME_MAX - 5), "stock", "count_item"),
    "max-module-only": ("staff", "module_" + "m" * (CODE_NAME_MAX - 7), "count_item"),
    "max-feature-only": ("staff", "stock", "feature_" + "f" * (CODE_NAME_MAX - 8)),
    "edge-14-and-16": ("clinic_admin_x", "pharmacy_orders_", "check_in_patient"),
}


def pinned(tool: str) -> str:
    return dict(load_pack(rekha.ROOT, "django-react").versions)[tool]


@functools.cache
def prettier_cmd() -> list[str]:
    """Prettier at the pack's pinned version, found once: one on PATH if it says so, else installed once into a
    cache folder with npm (Node is a Rekha requirement), so each check below doesn't ask the network again."""
    version = pinned("prettier")
    found = shutil.which("prettier")
    if found and run(Path.cwd(), found, "--version").stdout.strip() == version:
        return [found]
    npm = shutil.which("npm")
    assert npm, "needs Node (npm) to run prettier: install Node 24 or newer"
    home = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "rekha-tests" / f"prettier-{version}"
    binary = home / "node_modules" / ".bin" / "prettier"
    if not binary.exists():
        home.mkdir(parents=True, exist_ok=True)
        done = run(home, npm, "install", "--prefix", str(home), "--no-fund", "--no-audit", f"prettier@{version}")
        assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-1500:]
    return [str(binary)]


def ruff_cmd() -> list[str]:
    return [sys.executable, "-m", "ruff"]


def format_problems(repo: Path) -> list[str]:
    """What ruff format, ruff check and prettier say about the repo's files, as short lines."""
    found: list[str] = []
    for args in (["format", "--check"], ["check"]):
        done = run(repo, *ruff_cmd(), *args, "--output-format", "concise", ".")
        if done.returncode:
            lines = (done.stdout + done.stderr).splitlines()
            found += [f"ruff {args[0]}: {line}" for line in lines if line.strip() and "--> " not in line]
    done = run(repo / "frontend", *prettier_cmd(), "--check", ".")
    if done.returncode:
        found += [f"prettier: {line}" for line in (done.stdout + done.stderr).splitlines() if "[warn]" in line]
    return found


def edit_names(data: dict, role: str, module: str, feature: str) -> None:
    data["answers"]["A2"] = [role]
    data["answers"]["H1"] = []
    data["modules"] = {"layers": [[module]], "first": module, "first_feature": feature}
    data["nevers"] = [n for n in data["nevers"] if n["capability"] in ("banned-api", "prose-only", "generated-path")]
    for i, never in enumerate(data["nevers"], 1):
        never["id"] = f"R-NEVER-{i}"


@pytest.mark.parametrize("case", NAMES)
def test_a_fresh_render_passes_the_format_and_lint_checks(case, tmp_path):
    role, module, feature = NAMES[case]
    repo = render_variant(tmp_path, sample_folder_name(case), lambda d: edit_names(d, role, module, feature))
    assert not (problems := format_problems(repo)), "\n".join(problems)


@pytest.mark.parametrize("case", ["short", "long", "max"])
def test_a_render_with_every_part_of_the_product_passes_at_these_names(case, tmp_path):
    """The richest fixture (jobs, AI, nevers, several roles) with the first feature's names at each length."""
    role, module, feature = NAMES[case]

    def edit(data: dict) -> None:
        data["answers"]["A2"] = [role, "owner", "customer"]
        data["modules"] = {
            "layers": [["reports"], [module, "payments"]],
            "first": module,
            "first_feature": feature,
        }
        data["nevers"] = [
            n for n in data["nevers"] if n["capability"] in ("banned-api", "prose-only", "generated-path")
        ]
        for i, never in enumerate(data["nevers"], 1):
            never["id"] = f"R-NEVER-{i}"
        data["answers"]["H1"] = []
        data["answers"]["B5"] = []

    repo = render_variant(tmp_path, sample_folder_name(f"rich-{case}"), edit, profile="full-high")
    assert not (problems := format_problems(repo)), "\n".join(problems)


def test_the_longest_name_is_what_the_interview_says_it_is():
    from rekha.profile import name_problem

    assert name_problem("a" * CODE_NAME_MAX, "x", "module") is None
    problem = name_problem("a" * (CODE_NAME_MAX + 1), "x", "module")
    assert problem and str(CODE_NAME_MAX) in problem.message


# --- the scaffolds -------------------------------------------------------------------------------


def scaffold(repo: Path, script: str, *args: str) -> None:
    done = subprocess.run(
        [sys.executable, f"tools/scaffold/{script}", *args], cwd=repo, text=True, capture_output=True, check=False
    )
    assert done.returncode == 0, f"{script} {args}: {done.stderr}"


@pytest.mark.parametrize("case", ["short", "long", "max"])
def test_every_scaffold_writes_files_that_pass_the_format_and_lint_checks(case, tmp_path, rendered):
    role, module, feature = NAMES[case]
    sample = rendered("full-high")
    repo = tmp_path / sample_folder_name(f"scaffold-{case}")
    shutil.copytree(sample, repo, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules", "dist"))
    assert not (problems := format_problems(repo)), "\n".join(problems)  # the starting point is clean
    # the names a scaffold takes, at this length
    tail = {"short": "x", "long": "_the_long_one", "max": "z" * 30}[case]
    new_module = (module + tail)[:CODE_NAME_MAX]
    new_feature = (feature + tail)[:CODE_NAME_MAX]
    adapter = ("payment_provider_" + tail)[:CODE_NAME_MAX]
    job = ("send_reminders_" + tail)[:CODE_NAME_MAX]
    ai_job = ("summarise_order_" + tail)[:CODE_NAME_MAX]
    screen = ("screen_" + tail + "_" + feature)[:CODE_NAME_MAX]
    entity = ("entity_" + tail)[:CODE_NAME_MAX]
    first_role = load("full-high.json")["answers"]["A2"][0]
    scaffold(repo, "new_module.py", new_module)
    lower = ("lower_" + tail)[:CODE_NAME_MAX]  # made after, so just below the first: the flows below call it
    scaffold(repo, "new_module.py", lower)
    (repo / "backend/modules" / lower / "api.py").write_text(
        'def charge(order_id: int, *, idempotency_key: str) -> None:\n    """Outside."""\n'
    )
    scaffold(repo, "new_feature.py", new_module, new_feature)
    scaffold(repo, "new_feature.py", new_module, "no_route_" + new_feature[:30], "--no-endpoint")
    scaffold(repo, "new_adapter.py", new_module, adapter)
    scaffold(repo, "new_job.py", new_module, job)
    scaffold(repo, "new_ai_job.py", ai_job)
    flow = ("recount_" + tail)[:CODE_NAME_MAX]
    scaffold(repo, "new_workflow.py", new_module, flow, "--kind", "transaction", "--steps", "accounts.create_user")
    later = ("after_" + tail)[:20]  # a later action's key is limited, so its feature name is shorter
    scaffold(repo, "new_workflow.py", new_module, later, "--kind", "later", "--steps", "accounts.create_user")
    scaffold(
        repo, "new_workflow.py", new_module, "ext_" + later[:15], "--kind", "external", "--steps", f"{lower}.charge"
    )
    scaffold(repo, "new_screen.py", screen, "--roles", first_role, "--entity", entity, "--no-build")
    assert not (problems := format_problems(repo)), "\n".join(problems)


def test_the_long_names_sample_profile_passes_the_format_and_lint_checks(tmp_path):
    """A sample with ordinary names longer than the other samples' (a role, module and first feature of 20, 13 and
    25 characters), so a layout that fits only short names can't come back unseen."""
    from tests.pack.conftest import write_profile

    out = tmp_path / sample_folder_name("long-names")
    from rekha.render import render

    render(write_profile(out / ".rekha" / "profile.json", "long-names"), out)
    assert not (problems := format_problems(out)), "\n".join(problems)
