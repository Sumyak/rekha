"""Settings for working on your own machine (`make dev`): debug on, fake outside services."""

from config.env import env
from config.settings.base import *  # noqa: F403
from config.settings.base import worktree_database

SECRET_KEY = "local-development-only"  # not a secret: this file is never used where real users sign in
DEBUG = True
ALLOWED_HOSTS = ["127.0.0.1", "localhost"]
DATABASES = {"default": worktree_database()}
ADAPTERS_FAKE = env.bool("ADAPTERS_FAKE", True)
API_DOCS = True
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
