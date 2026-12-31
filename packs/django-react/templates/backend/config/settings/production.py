"""Settings for the live site: one service on one domain that serves the API and the built React app.

Everything secret or host-specific is required from the environment, so a missing value stops the
app at start with a message that names it. The names are listed in docs/deploy.md.
"""

from urllib.parse import unquote, urlparse

from config.env import env
from config.settings.base import *  # noqa: F403
from config.settings.base import FRONTEND_DIST, MIDDLEWARE


def database_from_url(url: str) -> dict[str, object]:
    parts = urlparse(url)
    if parts.scheme not in ("postgres", "postgresql"):
        raise ValueError("DATABASE_URL must start with postgres:// or postgresql://. Fix: use the host's Postgres URL.")
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": unquote(parts.path.lstrip("/")),
        "USER": unquote(parts.username or ""),
        "PASSWORD": unquote(parts.password or ""),
        "HOST": parts.hostname or "",
        "PORT": str(parts.port or 5432),
        "CONN_MAX_AGE": 60,
        "CONN_HEALTH_CHECKS": True,  # after the database restarts, no request gets a dead connection
        "OPTIONS": {"connect_timeout": 10},
    }


ENVIRONMENT = "production"
DEBUG = False
SECRET_KEY = env.str("SECRET_KEY")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS")
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", [])
DATABASES = {"default": database_from_url(env.str("DATABASE_URL"))}
ADAPTERS_FAKE = False
API_DOCS = False
# No mail service is chosen yet, so mail is dropped. Choose one before turning on password reset.
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"

# HTTPS only, and cookies that never travel over plain HTTP. The host terminates TLS and says so
# in the X-Forwarded-Proto header.
SECURE_SSL_REDIRECT = True
SECURE_REDIRECT_EXEMPT = [r"^api/health"]  # a host asks these from inside, without HTTPS
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"

# Django serves the built React app (frontend/dist) at the site's root; WhiteNoise sends the files
# and `config.urls` answers every other page with index.html.
SERVE_FRONTEND = True
MIDDLEWARE = [MIDDLEWARE[0], "whitenoise.middleware.WhiteNoiseMiddleware", *MIDDLEWARE[1:]]
WHITENOISE_ROOT = FRONTEND_DIST
WHITENOISE_INDEX_FILE = True
WHITENOISE_MAX_AGE = 0


def _is_hashed_asset(path: str, url: str) -> bool:
    return url.startswith("/assets/")  # Vite names these files by their content: safe to cache for good


WHITENOISE_IMMUTABLE_FILE_TEST = _is_hashed_asset
