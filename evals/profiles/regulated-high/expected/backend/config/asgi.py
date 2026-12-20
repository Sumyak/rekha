"""ASGI entry point. Serves with the production settings unless told otherwise."""

from config.env import set_default

set_default("DJANGO_SETTINGS_MODULE", "config.settings.production")

from django.core.asgi import get_asgi_application  # noqa: E402

application = get_asgi_application()
