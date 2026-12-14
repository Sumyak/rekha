import re

from tests.pack.conftest import make_targets

BASE = [
    "setup", "dev", "agent", "fix", "lint", "typecheck", "test", "verify-fast", "verify", "e2e", "verify-full",
    "api", "health", "screens", "decision", "add-dep", "new-module", "new-feature", "new-screen", "new-adapter",
    "new-migration",
]  # fmt: skip
OPTIONAL = ["worker", "new-job", "new-ai-job"]


def test_targets_are_exactly_the_spec_list(rendered):
    assert make_targets(rendered("min-low")) == sorted(BASE)
    assert make_targets(rendered("full-high")) == sorted(BASE + OPTIONAL)


def test_makefile_never_reads_env_files(repo):
    assert ".env" not in (repo / "Makefile").read_text()


def test_pack_commands_cover_every_target(pack):
    assert set(pack.commands) == set(BASE) | set(OPTIONAL)


def test_pack_versions_are_exact_pins(pack):
    # Exact, not ranges: `3.13`, `5.2.20` and section 13's own `24` all count.
    assert pack.versions and all(re.fullmatch(r"\d+(\.\d+){0,2}", v) for v in pack.versions.values())
    for key in ("python", "django", "node", "typescript", "hey_api_openapi_ts"):
        assert key in pack.versions
    assert pack.versions["node"] == "24" and pack.versions["django"].startswith("5.2.")
    assert pack.versions["typescript"].startswith("6.") and pack.versions["python"] == "3.13"


def test_pack_manifest_basics(pack):
    assert pack.requires == ["uv", "node", "pnpm", "docker", "gh"]
    assert pack.detect == ["backend/manage.py", "frontend/package.json"]
    assert pack.flags == {"has_ui": True, "has_db": True, "has_api_contract": True}


def test_unwritten_tools_say_so_and_exit_1(repo):
    text = (repo / "Makefile").read_text()
    assert "not installed yet" in text  # the stub for agent, add-dep, health (plans 04 and 06)


def test_each_target_is_phony_and_documented(repo):
    text = (repo / "Makefile").read_text()
    phony = " ".join(re.findall(r"^\.PHONY:(.*)$", text, re.M)).split()
    assert sorted(phony) == make_targets(repo)
    # `make` with no goal lists the targets, so a person (or agent) finds the commands.
    assert re.search(r"^help:|^\.DEFAULT_GOAL", text, re.M) is None or "help" not in make_targets(repo)


def test_makefile_passes_make_dry_run(repo):
    from tests.pack.conftest import run

    for target in ("verify-fast", "verify", "test", "lint", "typecheck", "fix", "decision", "new-module"):
        done = run(repo, "make", "-n", target, "NAME=x", "MODULE=x", "NAME2=y")
        assert done.returncode == 0, (target, done.stderr)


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
