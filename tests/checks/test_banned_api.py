"""Plan 03 T2: the banned-api check (R-CLOCK, R-ENV, R-TODO, R-LINKS, R-PURE, R-STAGE and the owner's
nevers). Static tests run the rendered repo's runner with Rekha's Python (ruff is there; the
frontend half needs the repo's own packages, so it runs in the sample tests)."""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, in_repo, planting, run_checks
from tests.pack.conftest import load_tool, render_variant

DATA = "tools/checks/banned_api.toml"
FULL_HIGH_RULES = ["R-CLOCK", "R-ENV", "R-TODO", "R-LINKS", "R-PURE", "R-STAGE", "R-NEVER-1"]
MIN_LOW_RULES = ["R-TODO", "R-LINKS"]


def instances(repo: Path) -> list[dict]:
    return tomllib.loads((repo / DATA).read_text())["instance"]


def broken(done, rule: str) -> list[str]:
    """The `<rule> broken in <path:line>` places a run printed for one rule."""
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


# --- the data file ------------------------------------------------------------------------------------------


def test_the_data_file_has_each_active_rules_instances(rendered):
    assert sorted({i["rule"] for i in instances(rendered("full-high"))}) == sorted(FULL_HIGH_RULES)
    assert sorted({i["rule"] for i in instances(rendered("min-low"))}) == sorted(MIN_LOW_RULES)


def test_r_clock_and_r_env_are_absent_at_low(rendered):
    rules = {i["rule"] for i in instances(rendered("min-low"))}
    assert not rules & {"R-CLOCK", "R-ENV", "R-PURE", "R-STAGE"}
    assert not (rendered("min-low") / "backend/tests/rules/planted/r_clock.py").exists()


def test_each_rule_has_its_planted_test_in_the_add_check_shape(rendered):
    from tests.checks.helpers import planted_test

    for profile, rules in (("full-high", FULL_HIGH_RULES), ("min-low", MIN_LOW_RULES)):
        for rule in rules:
            path = rendered(profile) / f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py"
            assert path.read_text() == planted_test("banned-api", rule), path


def test_r_pure_covers_only_h1_modules_logic_files(tmp_path, rendered):
    pure = [i for i in instances(rendered("full-high")) if i["rule"] == "R-PURE"]
    assert pure and all(
        i["only_in"] == ["backend/modules/orders/**/logic.py", "backend/modules/payments/**/logic.py"] for i in pure
    )
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/orders/checkout/logic.py": "import os\n",
        "backend/modules/payments/logic.py": "from django.db import models\n",
        "backend/modules/orders/checkout/service.py": "import os\n",
        "backend/modules/reports/logic.py": "import os\n",
    }
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-PURE", *files)
    assert done.returncode == 1, done.stdout + done.stderr
    assert broken(done, "R-PURE") == [
        "backend/modules/orders/checkout/logic.py:1",
        "backend/modules/payments/logic.py:1",
    ]


def test_r_pure_catches_models_and_the_core_clock_in_logic(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/orders/a/logic.py": "from .models import Order\n",
        "backend/modules/orders/b/logic.py": "from modules.core.api import now\n",
        "backend/modules/orders/c/logic.py": "def total(prices: list[int]) -> int:\n    return sum(prices)\n",
    }
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-PURE", *files)
    assert broken(done, "R-PURE") == ["backend/modules/orders/a/logic.py:1", "backend/modules/orders/b/logic.py:1"]


def test_r_stage_bans_switch_settings_but_not_the_auth_librarys_own(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    assert "ACCOUNT_SIGNUP_ENABLED" in (repo / "backend/config/settings/base.py").read_text()
    files = {"backend/config/settings/extra.py": "FEATURE_NEW_CHECKOUT = False\nCHECKOUT_ENABLED = True\n"}
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-STAGE", "backend/config/settings/base.py", *files)
    assert broken(done, "R-STAGE") == ["backend/config/settings/extra.py:1", "backend/config/settings/extra.py:2"]


# --- what is and isn't a use ----------------------------------------------------------------------------------


def test_comments_strings_and_planted_folder_are_ignored(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/orders/notes.py": (
            '"""Never call datetime.now() here."""\n'
            "# don't call datetime.now(), os.environ or time.time()\n"
            'HINT = "use datetime.now() only in core"\n'
        ),
        "backend/tests/rules/planted/r_example.py": "import os\nfrom datetime import datetime\nx = datetime.now()\n",
    }
    with planting(repo, files):
        done = run_checks(repo, "banned-api", *files)
    assert done.returncode == 0, done.stdout + done.stderr


def test_aliases_and_noqa_dont_hide_a_use(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/orders/clocky.py": (
            "import datetime as dt\nfrom os import environ\n\nA = dt.datetime.now()  # noqa\nB = environ['X']\n"
        )
    }
    with planting(repo, files):
        done = run_checks(repo, "banned-api", *files)
    assert broken(done, "R-CLOCK") == ["backend/modules/orders/clocky.py:4"]
    assert broken(done, "R-ENV") == ["backend/modules/orders/clocky.py:2"]  # ruff reports the import once


def test_allowed_path_lifts_only_its_own_rule(tmp_path, rendered):
    """payments may import the payment provider, and still may not read the clock itself."""
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {
        "backend/modules/payments/charge.py": (
            "import payment_provider\nfrom datetime import datetime\n\nWHEN = datetime.now()\n"
        ),
        "backend/modules/orders/charge.py": "import payment_provider\n",
    }
    with planting(repo, files):
        done = run_checks(repo, "banned-api", *files)
    assert broken(done, "R-NEVER-1") == ["backend/modules/orders/charge.py:1"]
    assert broken(done, "R-CLOCK") == ["backend/modules/payments/charge.py:4"]


def test_core_may_read_the_clock_and_env_py_the_environment(tmp_path, rendered):
    repo = rendered("full-high")
    done = run_checks(repo, "banned-api", "backend/modules/core/clock.py", "backend/config/env.py")
    assert done.returncode == 0, done.stdout + done.stderr


def test_message_names_file_line_and_fix(tmp_path, rendered):
    repo = copy_of(rendered("full-high"), tmp_path)
    files = {"backend/modules/orders/service2.py": "from datetime import datetime\n\nNOW = datetime.now()\n"}
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-CLOCK", *files)
    assert done.returncode == 1
    assert done.stdout == (
        "R-CLOCK broken in backend/modules/orders/service2.py:3: `datetime.now()` reads the clock outside core.\n"
        "Fix: take the time as an argument, or call now() or today() from modules.core.api, which a test can move. "
        "Why: docs/rules.md#r-clock\n"
    )


@pytest.mark.parametrize(
    ("comment", "tracked"),
    [
        ("# TODO: tidy", False),
        ("# FIXME later", False),
        ("# XXX", False),
        ("# TODO(ABC-12): tidy", True),
        ("# TODO(#4) tidy", True),
        ("# TODO(2027-01-31): tidy", True),
        ("# FIXME(sam, ABC-9): tidy", True),
        ("# TODO(sam): tidy", False),
        ("# a todo list, in prose", True),
    ],
)
def test_a_todo_needs_a_task_id_or_a_date(tmp_path, rendered, comment, tracked):
    repo = copy_of(rendered("min-low"), tmp_path)
    files = {"backend/modules/stock/todo.py": f"X = 1\n{comment}\n"}
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-TODO", *files)
    assert broken(done, "R-TODO") == ([] if tracked else ["backend/modules/stock/todo.py:2"]), done.stdout


@pytest.mark.parametrize(
    ("pattern", "hit", "near_miss"),
    [
        ("stripe.Charge", "import stripe\n\nstripe.Charge.create()\n", "import stripe\n\nstripe.Customer.create()\n"),
        ("a+b", "x = a+b\n", "x = aab\n"),
        ("re.compile(", "import re\n\nP = re.compile('x')\n", "import re\n\nP = re.compiled\n"),
        ('say "hi"', "MSG = 'say \"hi\"'\n", "MSG = 'say \"ho\"'\n"),
    ],
)
def test_patterns_are_literal(tmp_path, pattern, hit, near_miss):
    """A never's pattern is matched exactly as written: it can't break the TOML or be read as a regex."""
    never = {
        "id": "R-NEVER-2",
        "text": "Never use it outside stock",
        "capability": "banned-api",
        "params": {"pattern": pattern, "allowed": ["backend/modules/stock/**"]},
    }
    repo = render_variant(tmp_path, "lit", lambda d: d["nevers"].append(never))
    mine = [i for i in instances(repo) if i["rule"] == "R-NEVER-2"]
    assert [(i["side"], i["pattern"], i["allowed"]) for i in mine] == [
        ("backend", pattern, ["backend/modules/stock/**"])
    ]
    files = {"backend/hit.py": hit, "backend/miss.py": near_miss, "backend/modules/stock/ok.py": hit}
    with planting(repo, files):
        done = run_checks(repo, "banned-api", "--rule", "R-NEVER-2", *files)
    assert broken(done, "R-NEVER-2") == [f"backend/hit.py:{hit.count(chr(10))}"], done.stdout + done.stderr
    assert "R-NEVER-2" in (repo / "docs/rules.md").read_text()


def test_a_never_with_a_frontend_place_checks_the_frontend_only(tmp_path):
    never = {
        "id": "R-NEVER-2",
        "text": "Never use the chart library outside reports",
        "capability": "banned-api",
        "params": {"pattern": "chartkit", "allowed": ["frontend/src/features/reports/**"]},
    }
    repo = render_variant(tmp_path, "fe", lambda d: d["nevers"].append(never))
    mine = [i for i in instances(repo) if i["rule"] == "R-NEVER-2"]
    assert [(i["side"], i["allowed"]) for i in mine] == [("frontend", ["frontend/src/features/reports/**"])]


def test_a_never_without_a_place_checks_both_sides(tmp_path):
    never = {
        "id": "R-NEVER-2",
        "text": "Never use eval",
        "capability": "banned-api",
        "params": {"pattern": "eval", "allowed": []},
    }
    repo = render_variant(tmp_path, "both", lambda d: d["nevers"].append(never))
    assert [i["side"] for i in instances(repo) if i["rule"] == "R-NEVER-2"] == ["backend", "frontend"]


def test_bad_data_stops_with_a_fix(tmp_path, rendered):
    repo = copy_of(rendered("min-low"), tmp_path)
    data = repo / DATA
    data.write_text(data.read_text().replace('side = "backend"', 'side = "server"', 1))
    done = run_checks(repo, "banned-api", "backend/seed.py")
    assert done.returncode == 2 and 'side must be "backend" or "frontend"' in done.stderr and "Fix:" in done.stderr


def test_every_planted_example_lands_inside_its_rules_places(rendered):
    runner = load_tool("tools/checks/banned_api.py")
    for profile in ("full-high", "min-low"):
        repo = rendered(profile)
        for n, instance in enumerate(instances(repo), 1):
            [(path, _)] = runner.planted(instance, n, repo).items()
            assert runner.files_for(instance, [path]) == [path], (instance["rule"], path)
            assert not (repo / path).exists(), path


# --- in an installed repo (Docker isn't needed, but Node and the installs are) ----------------------------------


@pytest.mark.sample
@pytest.mark.parametrize(
    ("profile", "rule"), [("full-high", r) for r in FULL_HIGH_RULES] + [("min-low", r) for r in MIN_LOW_RULES]
)
def test_planted_violation_is_caught(installed, profile, rule):
    repo = installed(profile)
    test = f"backend/tests/rules/planted/{rule.lower().replace('-', '_')}.py"
    done = in_repo(repo, "uv", "run", "pytest", test, "-q", "-p", "no:cacheprovider")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_clean_tree_has_no_violations(installed, profile):
    done = in_repo(installed(profile), "uv", "run", "python", "tools/checks/run.py", "banned-api")
    assert done.returncode == 0 and done.stdout == "No rule broken.\n", done.stdout + done.stderr


@pytest.mark.sample
def test_planted_tests_fail_when_the_check_finds_nothing(installed):
    """No planted test can pass without the check catching its example."""
    repo = installed("full-high")
    runner = repo / "tools/checks/banned_api.py"
    before = runner.read_text()
    try:
        runner.write_text(before + "\n\ndef check(instances, files, root=None):\n    return []\n")
        done = in_repo(repo, "uv", "run", "pytest", "backend/tests/rules/planted", "-q", "-p", "no:cacheprovider")
    finally:
        runner.write_text(before)
    assert done.returncode == 1 and f"{len(FULL_HIGH_RULES)} failed" in done.stdout, done.stdout[-3000:]
    assert "the banned-api check should fail on the planted example" in done.stdout


@pytest.mark.sample
def test_frontend_uses_comments_strings_and_safe_links(installed):
    repo = installed("full-high")
    files = {
        "frontend/src/features/place_order/zz_logic_check/logic.ts": (
            "// Date.now() and new Date() belong to the caller\n"
            'export const hint = "Date.now() is passed in";\n'
            "export const at = (now: number) => now + 1;\n"
            "// eslint-disable-next-line\n"
            "export const bad = Date.now();\n"
            "export const worse = new Date();\n"
            "export const fine = new Date(0);\n"
        ),
        "frontend/src/features/place_order/ZzLinks.tsx": (
            "const base = 'https://example.test';\n"
            "const id = 1;\n"
            'export const a = <a href="#main">Skip</a>;\n'
            "export const b = <a href={`${base}/x`}>Out</a>;\n"
            'export const c = <a href="https://example.test/x">Out</a>;\n'
            "export const d = <a href={`/orders/${id}`}>Raw</a>;\n"
            'export const e = { to: "/orders" };\n'
            "export const f = { to: `/orders/${id}` };\n"
            "// TODO(ABC-1): fine\n"
            "// TODO: not fine\n"
        ),
    }
    with planting(repo, files):
        done = in_repo(repo, "uv", "run", "python", "tools/checks/run.py", "banned-api", *files)
    logic, links = files
    assert broken(done, "R-CLOCK") == [f"{logic}:5", f"{logic}:6"], done.stdout + done.stderr
    assert broken(done, "R-LINKS") == [f"{links}:6", f"{links}:7", f"{links}:8"], done.stdout + done.stderr
    assert broken(done, "R-TODO") == [f"{links}:10"], done.stdout + done.stderr


@pytest.mark.sample
def test_the_frontends_environment_is_read_in_its_two_places(installed):
    repo = installed("full-high")
    files = {
        "frontend/src/shared/zz_env.ts": "export const mode: unknown = import.meta.env.MODE;\n",
        "frontend/e2e/zz_env.ts": "export const ci = process.env.CI;\n",
    }
    with planting(repo, files):
        done = in_repo(
            repo,
            "uv",
            "run",
            "python",
            "tools/checks/run.py",
            "banned-api",
            "--rule",
            "R-ENV",
            *files,
            "frontend/src/lib/config.ts",
            "frontend/worktree.ts",
        )
    assert broken(done, "R-ENV") == ["frontend/e2e/zz_env.ts:1", "frontend/src/shared/zz_env.ts:1"], done.stdout
