from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpRequest
from django.urls import URLPattern, URLResolver, include, path, re_path

from config.api import api


def frontend(request: HttpRequest, page: str = "") -> FileResponse:
    """The built React app's index.html, for every page the app's router handles."""
    index = Path(settings.FRONTEND_DIST) / "index.html"
    if not index.is_file():
        raise Http404("The frontend isn't built. Fix: run `pnpm --dir frontend build`.")
    return FileResponse(index.open("rb"), content_type="text/html")


urlpatterns: list[URLPattern | URLResolver] = [
    path("api/", api.urls),
    path("_allauth/", include("allauth.headless.urls")),
]

if settings.SERVE_FRONTEND:
    urlpatterns.append(re_path(r"^(?!api/|_allauth/)(?P<page>.*)$", frontend))
