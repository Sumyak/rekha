"""What `/rekha:adopt` reads from an app that exists, before it asks anything. The shapes are those of real
open-source apps."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from rekha.found import look


def app(root: Path, files: dict[str, str], branch: str = "main") -> Path:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q", "-b", branch], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    return root


def package(**scripts: str) -> str:
    return json.dumps({"name": "shop", "description": "A shop", "scripts": scripts})


def ran(found, group: str) -> list[tuple[str, str]]:
    return [(" ".join(c.run), c.cwd) for c in found.commands if c.group == group]


def test_a_node_app(tmp_path):
    files = {
        "package.json": package(
            test="vitest run", lint="eslint . --fix", typecheck="tsc --noEmit", **{"lint:check": "eslint ."}
        ),
        "yarn.lock": "",
        ".husky/pre-commit": "yarn lint-staged\n",
        "server/migrations/20260101000000-add-orders.js": "module.exports = {}",
        "server/test/migrations/20260101000000-x.js": "",
        "src/versions/index.ts": "",
        "AGENTS.md": "# Shop\n\nUse tabs.\n",
    }
    found = look(app(tmp_path, files))
    assert (found.name, found.about, found.main, found.hooks) == ("shop", "A shop", "main", "husky")
    assert ran(found, "unit") == [("yarn run test", ".")]
    assert ran(found, "lint") == [("yarn run lint:check", ".")]  # the one that changes files is no check
    assert ran(found, "types") == [("yarn run typecheck", ".")]
    assert found.migrations == ["server/migrations/*.js"]
    assert found.pages == {"AGENTS.md": 3}
    assert found.in_the_way == []


def test_a_workspace_with_a_python_api(tmp_path):
    files = {
        "package.json": package(check="turbo run check"),
        "pnpm-lock.yaml": "",
        "apps/web/package.json": package(test="vitest run"),
        "packages/ui/package.json": package(test="vitest run"),
        "apps/api/pyproject.toml": '[project]\nname = "api"\n[tool.ruff]\n[tool.pytest.ini_options]\n',
        "apps/api/uv.lock": "",
        "apps/api/manage.py": "",
        "apps/api/shop/migrations/0001_initial.py": "class Migration(migrations.Migration): ...",
        "apps/api/shop/migrations/__init__.py": "",
    }
    found = look(app(tmp_path, files, branch="trunk"))
    assert found.main == "trunk"
    assert ran(found, "unit") == [("pnpm -r run test", "."), ("uv run pytest", "apps/api")]
    assert ran(found, "lint") == [("pnpm run check", "."), ("uv run ruff check .", "apps/api")]
    assert [(" ".join(c.run), c.cwd) for c in found.install] == [
        ("pnpm install --frozen-lockfile", "."),
        ("uv sync --locked", "apps/api"),
    ]
    assert found.migrations == ["apps/api/shop/migrations/[0-9]*.py"]


@pytest.mark.parametrize(
    ("rel", "text", "glob"),
    [
        ("prisma/migrations/20260101000000_init/migration.sql", "", "prisma/migrations/*/*.sql"),
        ("drizzle/0000_init.sql", "", "drizzle/*.sql"),
        ("supabase/migrations/20260101000000_init.sql", "", "supabase/migrations/*.sql"),
        ("app/alembic/versions/1a2b3c4d5e6f_init.py", "def upgrade():\n    pass\n", "app/alembic/versions/*.py"),
    ],
)
def test_each_tools_migrations(tmp_path, rel, text, glob):
    assert look(app(tmp_path, {rel: text})).migrations == [glob]


def test_migrations_no_reader_knows_are_named_apart(tmp_path):
    found = look(app(tmp_path, {"db/migrate/20260101000000_create_orders.rb": "class CreateOrders"}))
    assert (found.migrations, found.unread_migrations) == ([], ["db/migrate/*.rb"])


def test_a_makefiles_target_goes_before_a_script(tmp_path):
    makefile = "test:\n\tdocker compose up -d db\n\tnpm test\nNAME := shop\n"
    found = look(app(tmp_path, {"package.json": package(test="jest"), "Makefile": makefile}))
    assert ran(found, "unit") == [("make test", ".")]
    assert found.targets == ["test"]


def test_what_stands_where_rekha_writes(tmp_path):
    files = {"tools/verify.py": "", "docs/facts.md": "", "docs/adr/0001-postgres.md": "", ".env": "KEY=1\n"}
    found = look(app(tmp_path, files))
    assert found.in_the_way == ["docs/facts.md", "tools/verify.py"]
    assert found.decisions == "docs/adr"
    assert found.env_files == [".env"]


def test_the_default_branch_of_a_clone(tmp_path):
    app(tmp_path, {"README.md": "# The Shop\n"}, branch="work")
    (tmp_path / ".git/refs/remotes/origin").mkdir(parents=True)
    (tmp_path / ".git/refs/remotes/origin/HEAD").write_text("ref: refs/remotes/origin/preview\n")
    found = look(tmp_path)
    assert (found.name, found.main) == ("The Shop", "preview")
