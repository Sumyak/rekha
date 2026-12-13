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
ADAPTERS_FAKE = env.bool("ADAPTERS_FAKE", True)
API_DOCS = True
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
