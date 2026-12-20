import json
from io import StringIO

from django.core.management import call_command


def test_the_schema_exports_as_json_without_a_server():
    out = StringIO()
    call_command("export_openapi_schema", stdout=out)
    schema = json.loads(out.getvalue())
    assert schema["openapi"].startswith("3.")
    assert "/api/health" in schema["paths"]
