"""Settings every environment shares. `local`, `test` and `production` build on this.

Settings come from `config.env`, the only file that reads the environment. Nothing here has a
secret: the secret key and the database for production are required in `production.py`.
"""

from pathlib import Path

from config.env import env

BACKEND_DIR = Path(__file__).resolve().parents[2]
REPO_DIR = BACKEND_DIR.parent
ENVIRONMENT = env.str("ENVIRONMENT", "local")

DEBUG = False
ALLOWED_HOSTS: list[str] = []

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "allauth",
    "allauth.account",
    "allauth.headless",
    "ninja",
    "procrastinate.contrib.django",
    "modules.core.files",  # a part of core with a table of its own
    "modules.core.seen",  # another: who looked at which sensitive record
    # modules:begin (the product's modules and the pack's own, top to bottom as in architecture/layers.toml)
    "modules.reports",
    "modules.orders",
    "modules.payments",
    "modules.accounts",
    "modules.ai",
    "modules.core",
    # modules:end
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "allauth.account.middleware.AccountMiddleware",
    "modules.core.seen.sensitive.SeenMiddleware",  # stays last: it writes down who read which sensitive record
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]


def worktree_database() -> dict[str, object]:
    """Postgres on this worktree's own database name and port (set by `make`, from the folder name)."""
    return {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env.str("APP_DB_NAME"),
        "USER": "app",
        "HOST": "127.0.0.1",
        "PORT": env.str("APP_DB_PORT"),
    }


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = env.str("TIME_ZONE", "UTC")
USE_I18N = False
USE_TZ = True

STATIC_URL = "static/"
FRONTEND_DIST = REPO_DIR / "frontend" / "dist"
SERVE_FRONTEND = False

# Sign-in: django-allauth in headless browser mode (a session cookie and a CSRF header), email and
# password only. People are made by the seed data or an admin: there is no public sign-up.
AUTH_USER_MODEL = "accounts.User"
AUTHENTICATION_BACKENDS = [
    "django.contrib.auth.backends.ModelBackend",
    "allauth.account.auth_backends.AuthenticationBackend",
]
HEADLESS_ONLY = True
HEADLESS_CLIENTS = ("browser",)  # allauth's "app" client hands out session tokens; the browser one never does
ACCOUNT_LOGIN_METHODS = {"email"}
ACCOUNT_SIGNUP_FIELDS = ["email*", "password1*"]
ACCOUNT_USER_MODEL_USERNAME_FIELD = None
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_SIGNUP_ENABLED = False

# Sessions and CSRF: the browser holds a session cookie the page's scripts can't read, and sends
# the CSRF token in a header. No tokens are kept in the browser.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"

# Uploaded files go into the database (modules/core/files/storage.py): a server's own disk is wiped by the
# next release, and the worker can't read it.
STORAGES = {
    "default": {"BACKEND": "modules.core.files.storage.DatabaseStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}
FILE_MAX_BYTES = 20 * 1024**2

# Logging: one console handler, and every line it writes has email addresses and phone numbers masked
# (modules/core/logging.py, R-PII). Django's own loggers are pointed at it too, so none writes past it.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"redact": {"()": "modules.core.logging.RedactingFilter"}},
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "filters": ["redact"], "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {
        name: {"handlers": ["console"], "level": "INFO", "propagate": False}
        for name in ("django", "django.server", "py.warnings")
    }
    | {
        # The job library says "Registering task ..." for every task, twice, each time any command starts: noise
        # that buried `make dev`'s demo logins. Its worker's own lines (started, finished, failed) stay at INFO.
        name: {"handlers": ["console"], "level": "WARNING", "propagate": False}
        for name in ("procrastinate.periodic", "procrastinate.blueprints")
    },
}

# Outside services: the fake adapters (see modules/core/adapters.py) unless a settings file says otherwise.
ADAPTERS_FAKE = False
# The API's interactive docs and schema are served only where this is on.
API_DOCS = False
