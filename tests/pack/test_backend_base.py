import ast
import json
import tomllib

import pytest

from tests.pack.conftest import compose_down, files_containing, make_setup, run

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
    expected = {"now", "today", "Adapter", "mask", "notify", "subscribe"}
    if (repo / "backend/modules/core/jobs.py").exists():
        expected |= {"job", "trouble_with_jobs"}
        assert (
            "from modules.core.jobs import job, trouble_with_jobs" in (repo / "backend/modules/core/api.py").read_text()
        )
    if (repo / "backend/modules/core/later.py").exists():  # plan 08 T7: the later-action record
        expected |= {"later", "Permanent", "NotSent", "KeyConflict"}
    if (repo / "backend/modules/core/append_only.py").exists():
        expected |= {"AppendOnly", "read_only", "send_file"}
    if (repo / "backend/modules/core/scoping.py").exists():
        expected |= {
            "ScopedManager",
            "ScopedModel",
            "ScopedQuerySet",
            "UnscopedQuery",
            "answer_for",
            "only_theirs",
            "whole_product",
            "organisation_in_scope",
            "scoped",
            "unscoped",
        }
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
        make_setup(repo)
        done = run(repo, "make", "test", timeout=900)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)


@pytest.mark.parametrize(("method", "raw"), [("str", ""), ("str", "  "), ("list", ""), ("list", " , ")])
def test_env_py_counts_a_required_but_empty_value_as_missing(monkeypatch, method, raw):
    from tests.pack.conftest import load_tool

    env_py = load_tool("backend/config/env.py")
    monkeypatch.setenv("APP_TEST_EMPTY", raw)
    with pytest.raises(env_py.MissingSetting, match="APP_TEST_EMPTY.*Fix:"):
        getattr(env_py.env, method)("APP_TEST_EMPTY")


def test_local_settings_refuse_to_run_as_production(repo):
    local = (repo / "backend/config/settings/local.py").read_text()
    assert 'if ENVIRONMENT == "production":' in local and "config.settings.production" in local
    assert (repo / "backend/config/tests/test_settings.py").is_file()  # the behaviour, tested in the repo


def test_event_tests_give_other_modules_handlers_back():
    """core's own event tests must not wipe the handlers product modules registered at import."""
    from tests.pack.conftest import load_tool

    events = load_tool("backend/modules/core/events.py")
    seen: list[str] = []
    events.subscribe("order.placed")(lambda: seen.append("product module"))
    with events.isolated():
        events.notify("order.placed")
    events.notify("order.placed")
    assert seen == ["product module"]
    assert not hasattr(events, "reset")  # nothing that forgets every handler for good


def compose_images(repo) -> list[str]:
    import re

    return re.findall(r"^[ \t]*image:[ \t]*(\S+)", (repo / "docker-compose.yml").read_text(), re.M)


def test_compose_image_is_pinned_by_digest(repo, pack):
    """R048 (plan 08 T11): the database image by its multi-platform digest, the one `pack.toml [images]` pins,
    so the same tag can't bring a different build. Major 17, as `[versions]` says; the tag stays beside the
    digest, so Renovate can tell a newer build of it (a digest update) from a new version."""
    import json
    import re

    (image,) = compose_images(repo)
    assert re.fullmatch(r"postgres:17(\.\d+)?@sha256:[0-9a-f]{64}", image)
    assert image == pack.images["postgres"]
    profile = json.loads((repo / ".rekha/profile.json").read_text())
    assert image.split("@")[0].split(":")[1].split(".")[0] == profile["versions"]["postgres"]
    compose = (repo / "docker-compose.yml").read_text()
    assert "${APP_DB_NAME:?" in compose and "127.0.0.1:${APP_DB_PORT:?" in compose  # still Compose's own variables


def test_the_compose_file_says_its_database_is_local_and_its_digest_update_waits(repo):
    """R048, as the owner settled it: the Compose database is for local development and CI only, so a newer
    build Renovate holds back is acceptable, and the file says so plainly. Docker Hub gives Renovate no push
    time for the tag without signing in, and under the cooldown (timestamp-required) a digest it can't date
    waits on the dependency dashboard: nothing in the file claims the update comes on its own."""
    compose = (repo / "docker-compose.yml").read_text()
    head = " ".join(line.lstrip("# ") for line in compose.splitlines() if line.startswith("#"))
    assert "local development and CI only" in head
    assert "dependency dashboard" in head and "until someone ticks it" in head
    assert "Docker Hub" in head
    assert head.count("on its own") == head.count("doesn't arrive on its own") == 1


def test_the_image_comes_from_the_packs_images_not_the_profiles_versions(tmp_path, pack):
    """The image is a reference, not a version: `[versions]` keeps the major (17) for the rest of the repo, and
    a profile's own `postgres` there doesn't move the image off its digest (plan 08 T0, T11)."""
    import json

    from rekha.render import render
    from tests.helpers import load
    from tests.pack.conftest import pack_versions

    data = load("min-low.json") | {"versions": pack_versions() | {"postgres": "17.7"}}
    (tmp_path / ".rekha").mkdir()
    (tmp_path / ".rekha/profile.json").write_text(json.dumps(data))
    render(tmp_path / ".rekha/profile.json", tmp_path)
    assert compose_images(tmp_path) == [pack.images["postgres"]]


# --- plan 08 T7: the later-action record (R044) -----------------------------------------------------------------

LATER = [  # rendered with background jobs on (E4), all owned
    "backend/modules/core/later.py",
    "backend/modules/core/models.py",
    "backend/modules/core/tasks.py",
    "backend/modules/core/migrations/__init__.py",
    "backend/modules/core/migrations/0001_initial.py",
    "backend/modules/core/management/__init__.py",
    "backend/modules/core/management/commands/__init__.py",
    "backend/modules/core/management/commands/later_actions.py",
    "backend/modules/core/tests/test_later.py",
]
APPS = "backend/modules/core/apps.py"  # always: it loads every module's handlers.py


@pytest.fixture(scope="session")
def jobs_without_organisations(tmp_path_factory):
    """min-low with background jobs on: later actions, and no organisations (E3 = no)."""
    from tests.pack.conftest import render_variant, sample_folder_name

    return render_variant(
        tmp_path_factory.mktemp("variants"),
        sample_folder_name("jobs-no-orgs"),
        lambda data: data["answers"].update(E4=True),
    )


def test_later_is_absent_when_jobs_are_off(rendered):
    low, high = rendered("min-low"), rendered("full-high")
    packages = [p for p in LATER if "/management/" in p and p.endswith("__init__.py")]  # of `release` too
    assert [p for p in LATER if (low / p).exists()] == packages
    assert not (low / "backend/modules/core/migrations").exists()
    assert (low / APPS).is_file() and (high / APPS).is_file()
    api = (low / "backend/modules/core/api.py").read_text()
    assert "later" not in api and "Permanent" not in api
    assert [p for p in LATER if not (high / p).is_file()] == []


def test_the_new_core_files_are_recorded_owned_files(rendered):
    """PQ2: the new core files are Rekha's. The registry test (its RECORDED list) fails on an edit nobody
    recorded with a decision, as it does for the scoping and append-only guards."""
    repo = rendered("full-high")
    manifest = json.loads((repo / ".rekha/manifest.json").read_text())["files"]
    recorded = tomllib.loads((repo / "tools/stack.toml").read_text())["guards"]
    for path in [*LATER, APPS]:
        assert manifest[path]["kind"] == "owned", path
        assert path.startswith(tuple(recorded)), path
    low = rendered("min-low")
    assert json.loads((low / ".rekha/manifest.json").read_text())["files"][APPS]["kind"] == "owned"


def test_the_organisation_is_part_of_the_key_only_with_organisations(rendered, jobs_without_organisations):
    """With organisations (E3) the same key in two organisations is two actions; the migration and the model
    agree, which `make verify`'s migrations step checks in an installed sample."""
    with_orgs = (rendered("full-high") / LATER[4]).read_text()
    without = (jobs_without_organisations / LATER[4]).read_text()
    assert '"organisation"' in with_orgs and 'fields=("organisation", "name", "key")' in with_orgs
    assert "nulls_distinct=False" in with_orgs and '("accounts", "0001_initial")' in with_orgs
    assert "organisation" not in without and 'fields=("name", "key")' in without
    assert "dependencies = []" in without
    for repo in (rendered("full-high"), jobs_without_organisations):
        compile((repo / LATER[4]).read_text(), LATER[4], "exec")


def test_the_later_target_runs_the_command(rendered):
    text = (rendered("full-high") / "Makefile").read_text()
    recipe = text.split("\nlater:", 1)[1].split("\n\n", 1)[0]
    assert "manage.py later_actions" in recipe and '--retry "$(RETRY)"' in recipe and "--checked" in recipe


def test_deploy_md_says_how_later_actions_recover(rendered):
    high = (rendered("full-high") / "docs/deploy.md").read_text()
    assert "make later" in high and "every 10 minutes" in high and "outcome_unknown" in high
    # What a release must know: a worker without an action's handler leaves the action to a person.
    assert "`no_handler`" in high and "release what does the action first" in high and "its retry runs it" in high
    assert "fails the action" not in high and "never run again" not in high
    assert "make later" not in (rendered("min-low") / "docs/deploy.md").read_text()


def test_core_agents_md_says_what_a_handler_and_an_adapter_must_know(rendered, jobs_without_organisations):
    """What the code does and an agent can't guess: an adapter marks a request that never left with `NotSent`
    (or a provider with no idempotency key is never retried), and the `key` a handler is given is the action's
    whole address (its name, and with organisations its organisation in front), passed on as it is."""
    high = (rendered("full-high") / "backend/modules/core/AGENTS.md").read_text()
    without = (jobs_without_organisations / "backend/modules/core/AGENTS.md").read_text()
    for text in (high, without):
        assert "`NotSent`" in text
    for text in (high, without):  # an instruction file reads no answer (plan 08 T2): both forms, said once
        assert "`orders.cancel_order.refund:order:12`" in text
        assert "`org7:orders.cancel_order.refund:order:12`" in text and "where organisations share the app" in text
    for text in (high, without):  # what the adapter sees, and how long it can be
        assert "252 characters" in text and "no_handler" in text
    assert "NotSent" not in (rendered("min-low") / "backend/modules/core/AGENTS.md").read_text()


@pytest.mark.sample
def test_later_tests_pass_without_organisations(jobs_without_organisations):
    """No fixture profile has jobs without organisations, so this one is installed here, and its `make verify`
    runs: the later actions' tests, the model against its migration, types, lint and the checks, with E3 = no."""
    repo = jobs_without_organisations
    try:
        make_setup(repo)
        done = run(repo, "make", "verify", timeout=1800)
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)


def test_who_looked_at_a_record_is_kept_only_where_there_is_health_data(rendered, tmp_path):
    """R116: the module, its middleware (last, so it sees everything the request read), names and command."""
    from tests.pack.conftest import render_variant, sample_folder_name

    folder = sample_folder_name("health")
    health = render_variant(tmp_path, folder, lambda data: data["answers"].update(B2=["health-children"]))
    for repo, wanted in ((health, True), (rendered("full-high"), False)):
        settings = (repo / "backend/config/settings/base.py").read_text()
        middleware = settings.split("MIDDLEWARE = [")[1].split("]")[0].strip().splitlines()
        assert ("SeenMiddleware" in middleware[-1]) is wanted
        assert ('"modules.core.seen"' in settings) is wanted
        assert (repo / "backend/modules/core/seen/sensitive.py").is_file() is wanted
        assert ("SensitiveModel" in (repo / "backend/modules/core/api.py").read_text()) is wanted
        assert ("\nseen:" in (repo / "Makefile").read_text()) is wanted
