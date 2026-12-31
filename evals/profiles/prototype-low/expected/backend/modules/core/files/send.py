"""An uploaded file as an endpoint's response. Written by Rekha."""

import mimetypes

from django.db.models.fields.files import FieldFile
from django.http import FileResponse

# What a browser may show in the page. Anything else is downloaded: an uploaded web page or drawing (SVG)
# could run its own scripts as the signed-in user.
SHOWN = {"image/png", "image/jpeg", "image/gif", "image/webp", "application/pdf"}


def send_file(file: FieldFile, name: str) -> FileResponse:
    """The file as an endpoint's response, called `name` for the person who gets it. The endpoint has checked
    that this user may see the record it belongs to."""
    kind, packed = mimetypes.guess_type(name)
    if not kind or packed:  # a.pdf.gz isn't a PDF yet
        kind = "application/octet-stream"
    response = FileResponse(file.open("rb"), as_attachment=kind not in SHOWN, filename=name, content_type=kind)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
