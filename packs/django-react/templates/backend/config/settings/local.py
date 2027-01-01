"""Settings for working on your own machine (`make dev`): debug on, fake outside services."""

from django.core.exceptions import ImproperlyConfigured

from config.env import env
from config.settings.base import *  # noqa: F403
from config.settings.base import ENVIRONMENT, worktree_database

if ENVIRONMENT == "production":
    raise ImproperlyConfigured(
        "These are the local settings (debug on, a known secret key), but ENVIRONMENT says production. "
        "Fix: set DJANGO_SETTINGS_MODULE=config.settings.production on the host."
    )

SECRET_KEY = "local-development-only"  # not a secret: this file is never used where real users sign in
DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
DATABASES = {"default": worktree_database()}
# The frontend's dev server (Django's port + 1000, see the Makefile) is a different origin from
# Django, and it proxies /api and /_allauth here, so Django must trust it for sign-in to pass its CSRF check.
_frontend_port = env.int("APP_WEB_PORT", 8000) + 1000
CSRF_TRUSTED_ORIGINS = [f"http://{host}:{_frontend_port}" for host in ("127.0.0.1", "localhost")]
ADAPTERS_FAKE = env.bool("ADAPTERS_FAKE", True)
API_DOCS = True
if str(DATABASES["default"]["NAME"]).endswith("_e2e"):  # the browser tests' server (config/browser_database.py)
    # It says which requests failed. A line for each that didn't buried the tests' own results.
    LOGGING["loggers"]["django.server"]["level"] = "WARNING"  # type: ignore[index]  # noqa: F405
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
