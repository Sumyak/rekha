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
    # Asked for anew each time, so nobody keeps the page of an older release, whose files are gone.
    return FileResponse(index.open("rb"), content_type="text/html", headers={"Cache-Control": "no-cache"})


urlpatterns: list[URLPattern | URLResolver] = [
    path("api/", api.urls),
    path("_allauth/", include("allauth.headless.urls")),
]

if settings.SERVE_FRONTEND:
    # WhiteNoise sends the files there are. One of another release is a 404, never the page in its place.
    urlpatterns.append(re_path(r"^(?!api/|_allauth/|assets/)(?P<page>.*)$", frontend))
