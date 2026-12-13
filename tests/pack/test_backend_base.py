import ast
import tomllib

import pytest

from tests.pack.conftest import compose_down, files_containing, run

BACKEND_PY = "backend/**/*.py"


def test_only_env_py_reads_os_environ(repo):
    assert files_containing(repo / "backend", "os.environ") == ["config/env.py"]
    assert files_containing(repo / "backend", "os.getenv") == []
    assert files_containing(repo / "tools", "os.environ", "*.py") != []  # tools may; the app may not


def test_jobs_helper_only_with_e4(rendered):
    assert not (rendered("min-low") / "backend/modules/core/jobs.py").exists()
    assert not (rendered("min-low") / "backend/modules/core/tests/test_jobs.py").exists()
    assert (rendered("full-high") / "backend/modules/core/jobs.py").exists()
    assert (rendered("full-high") / "backend/modules/core/tests/test_jobs.py").exists()


def test_procrastinate_only_with_e4(rendered):
    low = tomllib.loads((rendered("min-low") / "pyproject.toml").read_text())
    high = tomllib.loads((rendered("full-high") / "pyproject.toml").read_text())
    assert not any("procrastinate" in d for d in low["project"]["dependencies"])
    assert any(d.startswith("procrastinate") for d in high["project"]["dependencies"])
    assert "procrastinate" not in (rendered("min-low") / "backend/config/settings/base.py").read_text()
    assert "procrastinate.contrib.django" in (rendered("full-high") / "backend/config/settings/base.py").read_text()


def test_tests_use_postgres_not_sqlite(repo):
    assert files_containing(repo / "backend", "sqlite") == []
    base = (repo / "backend/config/settings/base.py").read_text()
    assert "django.db.backends.postgresql" in base
    assert "sqlite" not in (repo / "pyproject.toml").read_text()


def test_core_public_api(repo):
    tree = ast.parse((repo / "backend/modules/core/api.py").read_text())
    exported = next(
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and n.targets[0].id == "__all__"  # type: ignore[union-attr]
    )
    expected = {"now", "today", "Adapter", "notify", "subscribe"}
    if (repo / "backend/modules/core/jobs.py").exists():
        expected.add("job")
        assert "from modules.core.jobs import job" in (repo / "backend/modules/core/api.py").read_text()
    assert set(exported) == expected


def test_core_has_its_agents_md_and_claude_stub(repo):
    core = repo / "backend/modules/core"
    assert (core / "CLAUDE.md").read_text().strip() == "@AGENTS.md"
    assert (core / "AGENTS.md").read_text().strip()


def test_settings_files_exist_and_production_serves_the_frontend(repo):
    settings = repo / "backend/config/settings"
    for name in ("base", "local", "test", "production"):
        assert (settings / f"{name}.py").is_file()
    prod = (settings / "production.py").read_text()
    assert "frontend" in prod and "dist" in prod and "SECURE_SSL_REDIRECT" in prod
    assert "SECRET_KEY = env.str(" in prod  # required, no default


def test_settings_take_the_database_from_the_worktree_variables(repo):
    base = (repo / "backend/config/settings/base.py").read_text()
    for name in ("APP_DB_NAME", "APP_DB_PORT"):
        assert f'"{name}"' in base


def test_no_secret_defaults_in_settings(repo):
    for name in ("base", "production"):
        text = (repo / f"backend/config/settings/{name}.py").read_text()
        assert 'SECRET_KEY = "' not in text


def test_pyproject_pins_every_direct_dependency_exactly(repo, pack):
    data = tomllib.loads((repo / "pyproject.toml").read_text())
    deps = data["project"]["dependencies"] + data["dependency-groups"]["dev"]
    assert deps and all("==" in d for d in deps), deps
    assert any(d == f"django=={pack.versions['django']}" for d in deps)
    assert data["project"]["requires-python"].startswith(">=3.13")
    assert data["tool"]["pytest"]["ini_options"]["DJANGO_SETTINGS_MODULE"] == "config.settings.test"


def test_every_python_file_parses(repo):
    for path in (repo / "backend").rglob("*.py"):
        ast.parse(path.read_text(), filename=str(path))


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_backend_tests_pass(rendered, name):
    repo = rendered(name)
    try:
        done = run(repo, "make", "test", timeout=900)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)
