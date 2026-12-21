import json
import os
import re
import subprocess
import sys

from tests.pack.conftest import load_tool, make_targets, run

BASE = [
    "setup", "dev", "agent", "fix", "lint", "typecheck", "test", "verify-fast", "verify", "e2e", "verify-full",
    "api", "health", "screens", "db-reset", "decision", "add-dep", "new-module", "new-feature", "new-screen",
    "new-adapter", "new-migration",
    # plan 08 (registered in its T0): context, feature plans, flows, the rule lifecycle
    "context", "plan", "plan-resume", "plan-done", "new-workflow", "rules", "rule-activate",
    "plan-clarify",  # plan 08 T10: the clarify step (R069)
    "decision-ask",  # 2026-12-19, try 4: the line a question to the owner needs
    "merge",  # R086: the owner's, where GitHub's checks don't run; it refuses everywhere else
    "nightly-on", "nightly-off", "nightly-status",  # R099: the night run on this computer (on and off: the owner's)
]  # fmt: skip
JOBS = ["worker", "new-job", "later"]  # with jobs on (E4)
AI = ["new-ai-job"]  # with AI on (B4)
OPTIONAL = JOBS + AI
# Plan 09 (production reads) moved to v0.1 (R064): none of its targets is registered in v0.
V01 = ["prod-reader", "prod-reader-setup", "prod-reader-check", "prod-views"]
# Who builds each target's script, while it isn't there: the target says so and exits 2 (plan 08,
# "Shared files have one owner"). Plan 07's `stubs` step proves none is left at the end.
UNBUILT: dict[str, str] = {}
# A value for every argument a target needs, so `make -n` expands each one.
ARGS = [
    "NAME=x", "MODULE=x", "ROLES=a", "ECO=pypi", "MODULES=x", "KIND=later", "STEPS=x.y", "RULE=R-X", "TARGET=x",
    "DECISION=0001", "ID=0001", "PR=12",
]  # fmt: skip


def test_targets_are_exactly_the_spec_list(rendered):
    assert make_targets(rendered("min-low")) == sorted(BASE)
    assert make_targets(rendered("full-high")) == sorted(BASE + OPTIONAL)


def test_makefile_never_reads_env_files(repo):
    assert ".env" not in (repo / "Makefile").read_text()


def test_pack_commands_cover_every_target(pack):
    assert set(pack.commands) == set(BASE) | set(OPTIONAL)
    assert all(text.strip() for text in pack.commands.values())
    assert not set(pack.commands) & set(V01)


def test_a_command_says_which_plan_builds_it_only_while_it_isnt_built(pack):
    """`pack.toml [commands]` marks a script that isn't there yet with its task, `(plan 08 T4)`. A built one
    carries no such mark: the two lists (this file's UNBUILT and the pack's) say the same."""
    marked = {name: m.group(1) for name, text in pack.commands.items() if (m := re.search(r"\((plan [^)]*)\)$", text))}
    assert marked == UNBUILT


def test_images_table_is_separate_from_versions(pack):
    assert set(pack.images) == {"postgres"}
    assert re.fullmatch(r"postgres:17\.\d+@sha256:[0-9a-f]{64}", pack.images["postgres"])
    assert "postgres" in pack.versions and "@" not in pack.versions["postgres"]  # [versions] stays exact pins
    tag = pack.images["postgres"].split("@")[0].split(":")[1]
    assert tag.split(".")[0] == pack.versions["postgres"].split(".")[0]  # the image is the pinned major's
    assert not set(pack.images) & {k for k, v in pack.versions.items() if "@" in v}


def test_pack_versions_are_exact_pins(pack):
    # Exact, not ranges: `3.13`, `5.2.20` and section 13's own `24` all count.
    assert pack.versions and all(re.fullmatch(r"\d+(\.\d+){0,2}", v) for v in pack.versions.values())
    for key in ("python", "django", "node", "typescript", "hey_api_openapi_ts"):
        assert key in pack.versions
    assert pack.versions["node"] == "24" and pack.versions["django"].startswith("5.2.")
    assert pack.versions["typescript"].startswith("6.") and pack.versions["python"] == "3.13"


def test_pack_manifest_basics(pack):
    assert pack.requires == ["uv", "node", "docker", "gh"]  # not pnpm: `make setup` installs it (2026-12-19, try 3)
    assert pack.detect == ["backend/manage.py", "frontend/package.json"]
    assert pack.flags == {"has_ui": True, "has_db": True, "has_api_contract": True}


def test_an_unbuilt_target_says_so_in_plain_words_and_exits_2(rendered):
    """The owner reads this, so it says what isn't there in plain words, with no plan or task number of
    Rekha's own (the try's finding 6)."""
    repo = rendered("full-high")
    # The second try: `make plan` alone said "NAME is missing" with an example, so an agent filled it in. An
    # unbuilt target says it isn't available before it asks for any argument.
    for target in UNBUILT:
        done = run(repo, "make", "--no-print-directory", target)
        assert "is missing" not in done.stderr, (target, done.stderr)
        assert done.returncode == 2, (target, done.stdout, done.stderr)
        assert f"`make {target}` isn't available in this version of Rekha yet." in done.stderr, done.stderr
        assert "plan 0" not in done.stderr and "not built yet" not in done.stderr
        # make itself exits 2 for any failed recipe, so its own line is what shows the recipe's exit code
        assert re.search(rf"\*\*\* \[(?:[^\]]*: )?{target}\] Error 2\b", done.stderr), done.stderr
    # The same for a script the repo doesn't have (taken away here for a moment, so this holds once every target
    # is built): no argument is asked for first.
    script, kept = repo / "tools/plan.py", repo / "tools/plan.py.kept"
    script.rename(kept)
    try:
        said = {target: run(repo, "make", "--no-print-directory", target) for target in ("plan", "plan-clarify")}
    finally:
        kept.rename(script)
    for target, done in said.items():
        assert done.returncode == 2 and "is missing" not in done.stderr, (target, done.stderr)
        assert f"`make {target}` isn't available in this version of Rekha yet." in done.stderr, done.stderr
        assert re.search(rf"\*\*\* \[(?:[^\]]*: )?{target}\] Error 2\b", done.stderr), done.stderr
    # built in plan 08 T10: it runs tools/plan.py, which says there is no plan yet
    done = run(repo, "make", "--no-print-directory", "plan-resume")
    assert done.returncode == 0 and "No active plan" in done.stdout, done.stdout + done.stderr
    # built in plan 06 T1: it runs tools/health/run.py, which says the level (0: nothing is installed here)
    done = run(repo, "make", "--no-print-directory", "health")
    assert done.returncode == 0 and "isn't available" not in done.stderr, done.stderr
    assert "Level 4: not checked in v0" in done.stdout, done.stdout
    # each argument reaches the script whole: a space in ONLY can't slip in another option (`--seen` is the owner's)
    done = run(repo, "make", "--no-print-directory", "health", "ONLY=dep-audit --seen")
    assert done.returncode == 2 and "`dep-audit --seen`" in done.stderr, done.stderr
    # and it runs apart from the environment, as the guard's scripts do: PYTHONPATH can't put a module in its way
    (repo / ".rekha/zz-path").mkdir(exist_ok=True)
    (repo / ".rekha/zz-path/tomllib.py").write_text("raise SystemExit('a module from PYTHONPATH ran')\n")
    try:
        done = run(repo, "make", "--no-print-directory", "health", env={"PYTHONPATH": str(repo / ".rekha/zz-path")})
    finally:
        (repo / ".rekha/zz-path/tomllib.py").unlink()
        (repo / ".rekha/zz-path").rmdir()
    assert done.returncode == 0 and "Level 4: not checked in v0" in done.stdout, done.stderr
    # built in plan 08 T9: it runs tools/rules.py activate, which refuses here (the rule's table test isn't written)
    done = run(
        repo, "make", "--no-print-directory", "rule-activate", "RULE=R-NEVER-3", "TARGET=orders", "DECISION=0002"
    )
    assert "isn't available" not in done.stderr and "test_r_never_3_table" in done.stderr, done.stderr
    assert re.search(r"\*\*\* \[(?:[^\]]*: )?rule-activate\] Error 1\b", done.stderr), done.stderr
    text = (repo / "Makefile").read_text()
    assert "not installed yet" not in text  # plan 08 T0 replaced the old stub with `built`
    assert not re.search(r"\bplan \d\d\b|\bT\d+\)", text, flags=re.I)  # no task numbers of Rekha's
    for target in UNBUILT:
        if target in make_targets(repo):
            recipe = text.split(f"\n{target}:", 1)[1].split("\n\n", 1)[0]
            assert "$(call built," in recipe, target


def test_each_target_is_phony_and_documented(repo):
    text = (repo / "Makefile").read_text()
    phony = " ".join(re.findall(r"^\.PHONY:(.*)$", text, re.M)).split()
    assert sorted(phony) == make_targets(repo)
    # `make` with no goal lists the targets, so a person (or agent) finds the commands.
    assert re.search(r"^help:|^\.DEFAULT_GOAL", text, re.M) is None or "help" not in make_targets(repo)


def test_makefile_passes_make_dry_run(repo):
    for target in make_targets(repo):
        done = run(repo, "make", "-n", target, *ARGS)
        assert done.returncode == 0, (target, done.stderr)


def test_new_arguments_are_passed_on(rendered):
    """`make decision` takes MODULES (with FEATURE, RULES, SUPERSEDES: plan 08 T1); `make new-module` takes
    CRITICAL and DECISION (plan 08 T16). Each is passed on to its script as a flag."""
    repo = rendered("full-high")
    done = run(repo, "make", "-n", "decision", "NAME=x", "MODULES=orders,payments", "FEATURE=orders/place_order",
               "RULES=R-NEVER-2", "SUPERSEDES=0002", "TITLE=T")  # fmt: skip
    assert done.returncode == 0, done.stderr
    for flag in ('--modules "orders,payments"', '--feature "orders/place_order"', '--rules "R-NEVER-2"',
                 '--supersedes "0002"', '--title "T"'):  # fmt: skip
        assert flag in done.stdout, (flag, done.stdout)
    done = run(repo, "make", "-n", "new-module", "NAME=refunds", "CRITICAL=1", "DECISION=0171")
    assert done.returncode == 0 and "--critical" in done.stdout and '--decision "0171"' in done.stdout, done.stdout
    done = run(repo, "make", "-n", "rule-activate", "RULE=R-NEVER-3", "TARGET=orders", "DECISION=0163")
    assert 'tools/rules.py activate --rule "R-NEVER-3" --target "orders" --decision "0163"' in done.stdout
    done = run(repo, "make", "-n", "rule-activate", "RULE=R-NEVER-3", "TARGET=orders")  # R071.1: no decision needed
    assert done.returncode == 0 and "--decision" not in done.stdout, done.stdout + done.stderr


def test_a_target_missing_its_argument_says_how(rendered, tmp_path):
    repo = rendered("full-high")
    # An unbuilt target asks for its arguments once its script is there (before, it says it isn't available):
    # a copy of the Makefile beside stand-ins for those scripts.
    built = tmp_path / "built"
    for rel in ("Makefile", "tools/plan.py", "tools/scaffold/new_workflow.py"):
        (built / rel).parent.mkdir(parents=True, exist_ok=True)
        (built / rel).write_text((repo / rel).read_text() if rel == "Makefile" else "")
    for target, needed, where in (
        ("rule-activate", "RULE", repo),
        ("plan", "NAME", built),
        ("plan-clarify", "NAME", built),
        ("plan-done", "NAME", built),
        ("new-workflow", "MODULE", built),
    ):
        done = run(where, "make", "-n", target)
        assert done.returncode == 2 and f"{needed} is missing. Fix: make {target} " in done.stderr, done.stderr


def test_new_workflow_says_steps_are_required(rendered):
    """A flow needs its steps (the owner's pick, 08 T8): the target asks for STEPS like the other three, and its
    usage line doesn't show it as optional."""
    repo = rendered("full-high")
    done = run(repo, "make", "-n", "new-workflow", "MODULE=orders", "NAME=cancel_order", "KIND=later")
    assert done.returncode == 2 and "STEPS is missing. Fix: make new-workflow " in done.stderr, done.stderr
    recipe = (repo / "Makefile").read_text().split("\nnew-workflow:\n", 1)[1].split("\n\n", 1)[0]
    assert "[STEPS" not in recipe and "STEPS=payments.refund" in recipe
    done = run(repo, "make", "-n", "new-workflow", "MODULE=orders", "NAME=cancel_order", "KIND=later", "STEPS=a.b")
    assert done.returncode == 0 and '--steps "a.b"' in done.stdout, done.stderr


def test_make_dev_makes_the_demo_logins_before_the_servers_start(repo):
    """After `make setup` and `make dev` a person must be able to sign in: nothing else runs the seed
    (only the browser tests did), and `backend/seed.py` run bare has no database name or port."""
    text = (repo / "Makefile").read_text()
    recipe = text.split("\ndev:\n", 1)[1].split("\n\n", 1)[0]
    lines = [line.strip() for line in recipe.splitlines()]
    migrate = next(i for i, line in enumerate(lines) if "manage.py migrate" in line)
    seed = next(i for i, line in enumerate(lines) if "backend/seed.py" in line)
    serve = next(i for i, line in enumerate(lines) if "runserver" in line)
    assert migrate < seed < serve
    assert lines[seed] == "@$(UV) python backend/seed.py"  # through make, so it has this worktree's database
    assert (repo / "backend/seed.py").is_file()


def test_make_dev_dry_run_shows_the_seed(repo):
    from tests.pack.conftest import run

    done = run(repo, "make", "-n", "dev")
    assert done.returncode == 0, done.stderr
    assert "backend/seed.py" in done.stdout


def test_the_seed_file_and_agents_md_say_make_dev_makes_the_demo_logins(repo):
    seed = (repo / "backend/seed.py").read_text()
    assert "`make dev`" in seed.split('"""')[1]
    assert "uv run python backend/seed.py" not in seed  # run bare it has no database name or port
    commands = (repo / "AGENTS.md").read_text().split("## Commands")[1].split("## ")[0]
    assert "`make dev`" in commands and "demo login" in commands


def test_make_puts_the_pnpm_setup_installed_first_on_path(rendered, tmp_path, monkeypatch):
    repo = rendered("min-low")
    env = {k: v for k, v in os.environ.items() if k != "REKHA_TOOLS_DIR"} | {"XDG_CACHE_HOME": str(tmp_path)}
    extra = tmp_path / "show.mk"
    extra.write_text("show-path:\n\t@echo $$PATH\n")
    show = ["make", "--no-print-directory", "-f", "Makefile", "-f", str(extra), "show-path"]
    before = subprocess.run(show, cwd=repo, env=env, text=True, capture_output=True)
    assert before.returncode == 0, before.stderr
    pin = json.loads((repo / "package.json").read_text())["packageManager"].removeprefix("pnpm@")
    assert str(tmp_path) not in before.stdout
    tool = load_tool("tools/worktree_env.py")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv("REKHA_TOOLS_DIR", raising=False)
    bin_dir = tool.pnpm_home(pin) / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "pnpm").write_text("")
    after = subprocess.run(show, cwd=repo, env=env, text=True, capture_output=True)
    assert after.stdout.strip().split(":")[0] == str(bin_dir), after.stdout


def unbuilt(pack) -> set[str]:
    return {name for name, text in pack.commands.items() if re.search(r"\(plan [^)]*\)$", text)}


def test_nothing_sends_the_owner_or_an_agent_to_a_command_that_isnt_built(rendered, pack):
    """The try's finding 6: every guard failure ended "tell the owner (run make health)", and AGENTS.md said
    `make health` checks the setup, while `make health` printed "not built yet". Until a target is built, no
    Fix line, hook message or AGENTS.md line tells anyone to run it."""
    if not unbuilt(pack):
        return  # every target is built (plan 08 T8 and T10 took the last ones): nothing can send anyone to one
    names = "|".join(sorted(unbuilt(pack), key=len, reverse=True))
    told = re.compile(rf"(?:\b[Rr]un `?make ({names})\b|\(make ({names})\b|`make ({names})[^`]*` (?:checks|lists))")
    repo = rendered("full-high")
    places = ["AGENTS.md", "backend/conftest.py", *[str(p.relative_to(repo)) for p in (repo / "tools").rglob("*.py")]]
    places += [str(p.relative_to(repo)) for p in (repo / ".claude/hooks").iterdir()]
    found = [
        f"{rel}:{n}: {line.strip()}"
        for rel in places
        for n, line in enumerate((repo / rel).read_text().splitlines(), 1)
        if told.search(line) and "/tests/" not in rel
    ]
    assert found == []


def test_make_dev_says_which_address_is_the_app_and_calls_djangos_a_detail(repo):
    """2026-12-19, try 3: it printed Django's address first, a 404 page; the app is the frontend's address."""
    from tests.pack.conftest import run

    done = run(repo, "make", "-n", "dev")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    first = next(i for i, ln in enumerate(lines) if ln.startswith("if [ -f frontend/package.json ]; then app="))
    last = next(i for i, ln in enumerate(lines) if "Open the app" in ln and i >= first)
    shown = run(repo, "sh", "-c", "\n".join(lines[first : last + 3]))
    out = shown.stdout.splitlines()
    ports = dict(
        line.split("=", 1)
        for line in run(repo, sys.executable, "tools/worktree_env.py").stdout.splitlines()
        if "=" in line
    )
    web = int(ports["APP_WEB_PORT"])
    open_line = next(ln for ln in out if ln.startswith("Open the app: "))
    assert open_line == f"Open the app: http://127.0.0.1:{web + 1000}"  # the frontend's, where the app is
    detail = next(ln for ln in out if "Django" in ln)
    assert out.index(open_line) < out.index(detail) and f"http://127.0.0.1:{web}" in detail
    assert "Django on http" not in done.stdout


def test_the_job_librarys_registration_lines_do_not_bury_the_demo_logins(rendered):
    base = (rendered("full-high") / "backend/config/settings/base.py").read_text()  # a product with jobs (E4)
    assert '"procrastinate.periodic"' in base and '"procrastinate.blueprints"' in base
    assert '"level": "WARNING"' in base
    assert "procrastinate" not in (rendered("min-low") / "backend/config/settings/base.py").read_text()


def test_decision_ask_prints_the_line_for_the_question_and_grants_nothing(rendered):
    """Draft, ask, then the owner's words: the line names everything the draft does."""
    repo = rendered("full-high")
    done = run(repo, "make", "--no-print-directory", "decision-ask")
    assert done.returncode == 2 and "ID is missing" in done.stderr, done.stderr
    draft = repo / "docs/decisions/0097-parcels.md"
    draft.write_text(
        "# 0097 · Parcels\n- Date: 2026-12-19\n- Modules: repo\n- The owner's words: \n- What changed:\n"
        "  - the package `barcodes`, with `make add-dep ECO=pypi NAME=barcodes`\n  - `merge.py`, once checks pass\n"
    )
    try:
        done = run(repo, "make", "--no-print-directory", "decision-ask", "ID=0097")
        kept = draft.read_text()
    finally:
        draft.unlink()
    assert done.returncode == 0, done.stderr
    line = "For the record: the package `barcodes`, with `make add-dep ECO=pypi NAME=barcodes`; `merge.py`, once checks"
    assert line in done.stdout and "grants nothing" in done.stdout, done.stdout
    assert "- The owner's words: \n" in kept
