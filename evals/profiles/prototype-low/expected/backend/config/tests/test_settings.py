"""The settings files, loaded in a fresh process with exactly the variables a host would set.

Production needs its real values: a missing or empty secret, host list or database stops the app
at start with a message naming the variable. Nothing secret has a fallback there.
"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
PRODUCTION = {
    "SECRET_KEY": "x" * 50,
    "ALLOWED_HOSTS": "shop.example.test",
    "DATABASE_URL": "postgres://app:not-a-real-password@db.example.test:5432/shop",
}
SHOWN = [
    "DEBUG",
    "ALLOWED_HOSTS",
    "SESSION_COOKIE_SECURE",
    "SESSION_COOKIE_HTTPONLY",
    "CSRF_COOKIE_SECURE",
    "SECURE_SSL_REDIRECT",
    "SECURE_HSTS_SECONDS",
    "HEADLESS_CLIENTS",
    "ACCOUNT_SIGNUP_ENABLED",
    "API_DOCS",
    "ADAPTERS_FAKE",
    "ENVIRONMENT",
    "CSRF_TRUSTED_ORIGINS",
    "CACHES",
    "DATABASES",
    "ALLAUTH_TRUSTED_PROXY_COUNT",
]


def load(module: str, **variables: str) -> subprocess.CompletedProcess[str]:
    """Import `config.settings.<module>` in a new Python with only `variables` set, and print some values."""
    code = (
        "import json, django\n"
        "django.setup()\n"
        "from django.conf import settings\n"
        f"print(json.dumps({{k: getattr(settings, k, None) for k in {SHOWN!r}}}))\n"
    )
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND,
        env={"DJANGO_SETTINGS_MODULE": f"config.settings.{module}", "PYTHONPATH": str(BACKEND), **variables},
        text=True,
        capture_output=True,
        timeout=60,
        check=False,
    )


def test_production_with_its_values_is_locked_down():
    done = load("production", **PRODUCTION)
    assert done.returncode == 0, done.stderr
    values = json.loads(done.stdout)
    assert values["DEBUG"] is False and values["ENVIRONMENT"] == "production"
    assert values["ALLOWED_HOSTS"] == ["shop.example.test"]
    assert values["SESSION_COOKIE_SECURE"] and values["SESSION_COOKIE_HTTPONLY"] and values["CSRF_COOKIE_SECURE"]
    assert values["SECURE_SSL_REDIRECT"] and values["SECURE_HSTS_SECONDS"] > 0
    assert values["HEADLESS_CLIENTS"] == ["browser"]  # session cookie and CSRF only: no token client
    assert values["ACCOUNT_SIGNUP_ENABLED"] is False
    assert values["API_DOCS"] is False and values["ADAPTERS_FAKE"] is False


def test_what_servers_share_is_in_the_database_and_a_visitor_has_an_address_of_their_own():
    url = PRODUCTION["DATABASE_URL"] + "?sslmode=verify-full"
    done = load("production", **(PRODUCTION | {"DATABASE_URL": url}))
    assert done.returncode == 0, done.stderr
    values = json.loads(done.stdout)
    # Sign-in tries counted in a process's own memory would be limited for that process alone.
    assert values["CACHES"]["default"]["BACKEND"].endswith("DatabaseCache")
    assert values["ALLAUTH_TRUSTED_PROXY_COUNT"] == 1  # the host's proxy
    database = values["DATABASES"]["default"]
    assert database["NAME"] == "shop" and database["OPTIONS"]["sslmode"] == "verify-full"


@pytest.mark.parametrize("name", sorted(PRODUCTION))
@pytest.mark.parametrize("value", [None, "", "   "])
def test_production_refuses_a_missing_or_empty_value(name, value):
    variables = {k: v for k, v in PRODUCTION.items() if k != name}
    if value is not None:
        variables[name] = value
    done = load("production", **variables)
    assert done.returncode != 0
    assert name in done.stderr and "Fix:" in done.stderr


def test_production_refuses_an_empty_host_list():
    done = load("production", **(PRODUCTION | {"ALLOWED_HOSTS": " , "}))
    assert done.returncode != 0 and "ALLOWED_HOSTS" in done.stderr


def test_local_settings_refuse_to_run_as_production():
    done = load("local", ENVIRONMENT="production", APP_DB_NAME="app_x", APP_DB_PORT="5500")
    assert done.returncode != 0
    assert "config.settings.production" in done.stderr and "Fix:" in done.stderr


def test_local_settings_load_with_the_worktree_variables():
    done = load("local", APP_DB_NAME="app_x", APP_DB_PORT="5500")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["DEBUG"] is True


def test_local_settings_trust_the_frontend_dev_server_so_sign_in_works_through_its_proxy():
    done = load("local", APP_DB_NAME="app_x", APP_DB_PORT="5500", APP_WEB_PORT="8123")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout)["CSRF_TRUSTED_ORIGINS"] == ["http://127.0.0.1:9123", "http://localhost:9123"]
