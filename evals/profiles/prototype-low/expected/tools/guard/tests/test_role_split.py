"""R-ROLESPLIT (section 07): no role holds untrusted text, production data or keys, and a way to act, all
at once. The test reads .rekha/roles.toml; a rendered repo runs it against its own file."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from guard import roles

GOOD = """
schema_version = 1

[role.builder]
reads_untrusted = true
holds = ["dev_db", "git_agent_identity"]
can = ["push_branch", "open_pr"]
tools = ["Read", "Edit"]
deny_read = [".env*"]
network = "sandbox-default"
task_source = "owner"

[role.production_reader]
reads_untrusted = false
holds = ["prod_readonly_db"]
can = ["run_query"]
tools = []
deny_read = []
network = "none"
task_source = "owner"

[role.chat_bot]
reads_untrusted = true
holds = []
can = ["comment", "file_task"]
"""


def write(tmp_path: Path, text: str) -> Path:
    (tmp_path / ".rekha").mkdir(exist_ok=True)
    path = tmp_path / roles.PATH
    path.write_text(text)
    return tmp_path


def test_a_sound_file_has_no_violations(tmp_path):
    loaded = roles.load(write(tmp_path, GOOD))
    assert sorted(loaded) == ["builder", "chat_bot", "production_reader"]
    assert roles.split_violations(loaded) == []


HOLDS = 'holds = ["dev_db", "git_agent_identity"]'
CAN = 'can = ["push_branch", "open_pr"]'


@pytest.mark.parametrize("prod", ["prod_db", "Prod_Key", "production_db", "PROD", " prod_x"])
def test_a_builder_with_all_three_is_reported(tmp_path, prod):
    plain = GOOD.replace(HOLDS, f'holds = ["dev_db", "{prod}"]')
    assert roles.split_violations(roles.load(write(tmp_path, plain))) == []  # production data, but only a branch
    acting = plain.replace(CAN, 'can = ["push_branch", "merge"]')
    found = roles.split_violations(roles.load(write(tmp_path, acting)))
    assert len(found) == 1 and "R-ROLESPLIT broken in .rekha/roles.toml" in found[0] and "builder" in found[0]
    assert "Fix:" in found[0]


@pytest.mark.parametrize("held", ["stripe_live_key", "customer_data", "db_prod", "live_db", "deploy_rights", "x"])
def test_anything_but_the_safe_holds_counts(tmp_path, held):
    """The holds list is closed, like `can`: a key the check doesn't know counts until it is named safe."""
    text = GOOD.replace(HOLDS, f'holds = ["dev_db", "{held}"]').replace(CAN, 'can = ["merge", "deploy"]')
    found = roles.split_violations(roles.load(write(tmp_path, text)))
    assert len(found) == 1 and held in found[0] and "builder" in found[0]


def test_the_safe_holds_alone_are_fine(tmp_path):
    safe = ", ".join(f'"{h}"' for h in sorted(roles.SAFE_HOLDS))
    text = GOOD.replace(HOLDS, f"holds = [{safe}]").replace(CAN, 'can = ["merge"]')
    assert roles.split_violations(roles.load(write(tmp_path, text))) == []


def test_each_leg_alone_or_in_pairs_is_fine(tmp_path):
    base = GOOD.split("[role.production_reader]")[0]
    for holds, can, untrusted in [
        ('["prod_db"]', '["push_branch"]', "false"),  # no untrusted text
        ('["dev_db"]', '["merge"]', "true"),  # no production
        ('["prod_db"]', '["push_branch", "comment"]', "true"),  # nothing beyond a branch
    ]:
        text = base.replace("reads_untrusted = true", f"reads_untrusted = {untrusted}")
        text = text.replace('holds = ["dev_db", "git_agent_identity"]', f"holds = {holds}")
        text = text.replace('can = ["push_branch", "open_pr"]', f"can = {can}")
        assert roles.split_violations(roles.load(write(tmp_path, text))) == []


def test_the_production_reader_in_a_session_with_untrusted_text_is_reported(tmp_path):
    text = GOOD.replace("reads_untrusted = false", "reads_untrusted = true")
    found = roles.split_violations(roles.load(write(tmp_path, text)))
    assert [f for f in found if "production_reader" in f] and not [f for f in found if "builder" in f]


@pytest.mark.parametrize(
    "text",
    [
        "",  # nothing at all
        "schema_version = 2\n[role.builder]\nreads_untrusted = true\nholds = []\ncan = []\n",
        "schema_version = true\n[role.builder]\nreads_untrusted = true\nholds = []\ncan = []\n",
        "schema_version = 1\n",  # no roles: a file that checks nothing isn't a pass
        "schema_version = 1\n[role.builder]\nholds = []\ncan = []\n",  # no reads_untrusted
        "schema_version = 1\n[role.builder]\nreads_untrusted = 'yes'\nholds = []\ncan = []\n",
        "schema_version = 1\n[role.builder]\nreads_untrusted = true\nholds = 'prod_db'\ncan = []\n",
        "schema_version = 1\n[role.builder]\nreads_untrusted = true\nholds = []\ncan = [1]\n",
        "schema_version = 1\n[role.builder]\nreads_untrusted = true\nholds = []\n",  # no can
        "schema_version = 1\n[role.builder\n",
    ],
)
def test_a_file_that_cannot_be_read_fails_closed(tmp_path, text):
    with pytest.raises(roles.RolesError) as err:
        roles.load(write(tmp_path, text))
    assert "Fix:" in str(err.value)


def test_a_missing_file_fails_closed(tmp_path):
    with pytest.raises(roles.RolesError):
        roles.load(tmp_path)


def run_main(root: Path, *args: str) -> subprocess.CompletedProcess[str]:
    script = Path(roles.__file__).resolve()
    return subprocess.run(
        [sys.executable, str(script), "--root", str(root), *args], capture_output=True, text=True, check=False
    )


def test_the_script_prints_the_violation_and_exits_1(tmp_path):
    bad = GOOD.replace('holds = ["dev_db", "git_agent_identity"]', 'holds = ["prod_db"]').replace(
        'can = ["push_branch", "open_pr"]', 'can = ["merge"]'
    )
    done = run_main(write(tmp_path, bad))
    assert done.returncode == 1
    assert "R-ROLESPLIT broken" in done.stdout and "Fix:" in done.stdout


def test_the_script_passes_a_sound_file_and_fails_a_broken_one(tmp_path):
    assert run_main(write(tmp_path, GOOD)).returncode == 0
    assert run_main(write(tmp_path, "schema_version = 1\n[role.x\n")).returncode == 1


def test_this_repos_roles_pass_the_split():
    """In a rendered repo (this file is tools/guard/tests/...) this reads the repo's own .rekha/roles.toml,
    and a missing one fails; Rekha's own copy (core/guard/tests/...) has none to read."""
    here = Path(__file__).resolve()
    if here.parents[2].name != "tools":
        pytest.skip("Rekha's own copy of the guard: no rendered repo around it")
    assert roles.split_violations(roles.load(here.parents[3])) == []


# --- R057: the launcher leaves a production address out of the agent's session ---------------------------


@pytest.mark.parametrize(
    "name,value,flag",
    [
        ("PROD_READONLY_DATABASE_URL", "x", True),  # the old reader's variable, by name
        ("PROD_READONLY_DATABASE_URL", "", True),
        ("PRODUCTION_DATABASE_URL", "x", True),
        ("prod_db_url", "x", True),
        ("LIVE_POSTGRES_URI", "x", True),
        ("REPLICA_PG_DSN", "x", True),
        ("READONLY_DB_URL", "x", True),
        # 09-T1-review: the same words in any order (a suffix is as common as a prefix), and read_only spelt out
        ("DATABASE_URL_PROD", "x", True),
        ("DATABASE_URL_PRODUCTION", "x", True),
        ("DB_URL_PROD", "x", True),
        ("DATABASE_PROD_URL", "x", True),
        ("PG_URL_LIVE", "x", True),
        ("POSTGRES_URI_REPLICA", "x", True),
        ("db_dsn_replica", "x", True),
        ("DATABASE_READONLY_URL", "x", True),
        ("READ_ONLY_DATABASE_URL", "x", True),
        ("DATABASE_URL_READ_ONLY", "x", True),
        ("DATABASE_URL", "postgres://u@localhost:5433/app", False),  # the local dev database stays
        ("TEST_DATABASE_URL", "postgres://u@127.0.0.1:5433/test_app", False),
        ("DATABASE_URL", "postgres://u@db:5432/app", False),  # a Compose service name
        ("PGPORT", "5433", False),
        ("PROD_REGION", "x", False),
        ("PROD_API_URL", "x", False),  # an address, but no database's
        ("DB_URL", "x", False),
        ("LIVE_URL", "x", False),
        ("PROD_DB_POOL_SIZE", "x", False),
    ],
)
def test_a_production_address_is_known_by_its_name(name, value, flag):
    assert roles.production_address(name, value) is flag


# --- R064: a database client's and a hosting CLI's own variables --------------------------------------------


@pytest.mark.parametrize(
    "name,kind",
    [
        ("PGHOST", "a database login"),
        ("PGHOSTADDR", "a database login"),
        ("PGPASSWORD", "a database login"),
        ("PGPASSFILE", "a database login"),
        ("PGSERVICE", "a database login"),
        ("PGSERVICEFILE", "a database login"),
        ("PGSYSCONFDIR", "a database login"),
        ("RAILWAY_TOKEN", "a hosting login"),
        ("RAILWAY_API_TOKEN", "a hosting login"),
        ("HEROKU_API_KEY", "a hosting login"),
        ("FLY_ACCESS_TOKEN", "a hosting login"),
        ("FLY_API_TOKEN", "a hosting login"),
        ("RENDER_API_KEY", "a hosting login"),
        ("VERCEL_TOKEN", "a hosting login"),
        ("SUPABASE_ACCESS_TOKEN", "a hosting login"),
        ("SUPABASE_DB_PASSWORD", "a hosting login"),
        ("PROD_DATABASE_URL", "a production address"),
        ("PGPORT", None),  # says nothing about where, and holds no login
        ("PGUSER", None),
        ("PGDATABASE", None),
        ("PGAPPNAME", None),
        ("DATABASE_URL", None),  # the local dev database's (its value isn't read yet: plan 09, v0.1)
        ("ANTHROPIC_API_KEY", None),  # the session's own key
        ("RAILWAY_ENVIRONMENT", None),
        ("VERCEL_ENV", None),
        ("FLY_REGION", None),
    ],
)
def test_what_is_kept_from_an_agents_session_is_known_by_its_name(name, kind):
    assert roles.kept_from_agents(name, "x") == kind
