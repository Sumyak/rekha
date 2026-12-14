"""Settings for the tests: Postgres (the same as production, so triggers work), fakes, a fast password hasher."""

from config.settings.base import *  # noqa: F403
from config.settings.base import worktree_database

ENVIRONMENT = "test"
SECRET_KEY = "test-only"  # not a secret: used only while the tests run
ALLOWED_HOSTS = ["testserver"]
DATABASES = {"default": worktree_database()}
ADAPTERS_FAKE = True
API_DOCS = True
PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
