import ast
import json
import re

import pytest

from tests.pack.conftest import compose_down, make_setup, run

ROLES = {"min-low": ["staff"], "full-high": ["owner", "staff", "customer"]}
ACCOUNTS = "backend/modules/accounts"


def members(repo) -> dict[str, str]:
    text = (repo / ACCOUNTS / "roles.py").read_text()
    return dict(re.findall(r"^    ([A-Z][A-Z0-9_]*) = \"([a-z][a-z0-9_]*)\"$", text, re.M))


@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_role_enum_matches_a2(rendered, name):
    found = members(rendered(name))
    assert list(found.values()) == ROLES[name]  # one member per A2 role, in order
    assert all(k == v.upper() for k, v in found.items())  # upper-case names never clash with str methods


def test_role_enum_is_a_strenum(repo):
    assert "class Role(StrEnum):" in (repo / ACCOUNTS / "roles.py").read_text()


def test_organisation_model_only_with_e3(rendered):
    low = (rendered("min-low") / ACCOUNTS / "models.py").read_text()
    high = (rendered("full-high") / ACCOUNTS / "models.py").read_text()
    assert "Organisation" not in low and "organisation" not in low
    assert "class Organisation(models.Model):" in high and "organisation = models.ForeignKey" in high
    assert "Organisation" not in (rendered("min-low") / ACCOUNTS / "api.py").read_text()
    assert "Organisation" in (rendered("full-high") / ACCOUNTS / "api.py").read_text()
    assert not (rendered("min-low") / ACCOUNTS / "tests/test_organisation.py").exists()
    assert (rendered("full-high") / ACCOUNTS / "tests/test_organisation.py").exists()
    assert "Organisation" not in (rendered("min-low") / ACCOUNTS / "migrations/0001_initial.py").read_text()
    assert "Organisation" in (rendered("full-high") / ACCOUNTS / "migrations/0001_initial.py").read_text()


def test_role_screens_file_names_every_role_once(rendered):
    for name, roles in ROLES.items():
        data = json.loads((rendered(name) / ACCOUNTS / "role_screens.json").read_text())
        assert list(data) == roles
        assert all(isinstance(ids, list) and ids and len(set(ids)) == len(ids) for ids in data.values())


def test_signin_uses_allauth_headless_with_a_session_cookie_and_no_tokens(repo):
    base = (repo / "backend/config/settings/base.py").read_text()
    assert '"allauth.headless"' in base and "HEADLESS_ONLY = True" in base
    assert 'AUTH_USER_MODEL = "accounts.User"' in base
    assert 'ACCOUNT_LOGIN_METHODS = {"email"}' in base  # email and password only (E2's default)
    assert "ACCOUNT_SIGNUP_ENABLED = False" in base
    assert 'HEADLESS_CLIENTS = ("browser",)' in base  # allauth's token ("app") client stays off
    assert "TOKEN" not in base and "JWT" not in base
    urls = (repo / "backend/config/urls.py").read_text()
    assert '"_allauth/"' in urls and "allauth.headless.urls" in urls
    for path in (repo / "backend").rglob("*.py"):
        assert "localStorage" not in path.read_text(), path


def test_production_cookie_flags(repo):
    prod = (repo / "backend/config/settings/production.py").read_text()
    for needle in ("SESSION_COOKIE_SECURE = True", "CSRF_COOKIE_SECURE = True", "SECURE_SSL_REDIRECT = True"):
        assert needle in prod
    base = (repo / "backend/config/settings/base.py").read_text()
    assert "SESSION_COOKIE_HTTPONLY = True" in base and 'SESSION_COOKIE_SAMESITE = "Lax"' in base
    assert "CSRF_COOKIE_HTTPONLY = True" not in base  # the page must read the CSRF cookie to send the header


def test_accounts_module_shape(repo):
    root = repo / ACCOUNTS
    for name in ("api.py", "models.py", "adapters.py", "roles.py", "AGENTS.md", "CLAUDE.md", "role_screens.json"):
        assert (root / name).is_file(), name
    for name in ("endpoint.py", "service.py", "schemas.py"):
        assert (root / "signin" / name).is_file(), name
    assert (root / "CLAUDE.md").read_text().strip() == "@AGENTS.md"
    assert (root / "migrations/0001_initial.py").is_file()
    for name in ("test_roles.py", "test_signin.py"):
        assert (root / "tests" / name).is_file(), name


def test_the_me_route_is_wired_into_the_api(repo):
    assert (
        'api.add_router("/accounts", "modules.accounts.signin.endpoint.router")'
        in (repo / "backend/config/api.py").read_text()
    )


def call_keywords(source: str, func: str) -> dict[str, str]:
    """The keyword arguments of the first call to `func` in `source`, as source text."""
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == func:
            return {k.arg: ast.unparse(k.value) for k in node.keywords if k.arg}
    raise AssertionError(f"no call to {func}()")


def test_the_api_is_closed_by_default(repo):
    """A route that forgets `auth=` still needs a signed-in role; only /health is open, and says so."""
    source = (repo / "backend/config/api.py").read_text()
    assert call_keywords(source, "NinjaAPI")["auth"] == "require_role(*Role)"
    health = next(n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef) and n.name == "health")
    decorator = health.decorator_list[0]
    assert isinstance(decorator, ast.Call)
    assert {k.arg: ast.unparse(k.value) for k in decorator.keywords}["auth"] == "None"
    tests = ast.parse((repo / "backend/config/tests/test_api_auth.py").read_text())
    names = {n.name for n in ast.walk(tests) if isinstance(n, ast.FunctionDef)}
    assert {
        "test_every_route_but_the_public_ones_needs_a_signed_in_role",
        "test_the_default_is_signed_in_with_a_known_role",
    } <= names


def test_require_screen_is_public_and_feature_endpoints_point_to_it(repo):
    """The server enforces the screen map through `require_screen`, and every feature's endpoint says how."""
    api = ast.parse((repo / ACCOUNTS / "api.py").read_text())
    assert any(isinstance(n, ast.FunctionDef) and n.name == "require_screen" for n in api.body)
    exported = next(n for n in api.body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "__all__")
    assert "require_screen" in ast.literal_eval(exported.value)
    profile = json.loads((repo / ".rekha/profile.json").read_text())["modules"]
    endpoint = repo / "backend/modules" / profile["first"] / profile["first_feature"] / "endpoint.py"
    assert "require_screen(" in (ast.get_docstring(ast.parse(endpoint.read_text())) or "")


@pytest.mark.sample
@pytest.mark.parametrize("name", ["min-low", "full-high"])
def test_accounts_verify_passes(rendered, name):
    repo = rendered(name)
    try:
        make_setup(repo)
        done = run(repo, "make", "verify", timeout=1800)  # format, lint, types, migrations check, tests
        assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-2000:]
    finally:
        compose_down(repo)
