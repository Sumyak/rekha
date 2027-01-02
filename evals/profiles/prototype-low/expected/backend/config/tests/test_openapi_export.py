import json
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command
from ninja.openapi.schema import OpenAPISchema


def test_the_schema_exports_as_json_without_a_server():
    out = StringIO()
    call_command("export_openapi_schema", stdout=out)
    schema = json.loads(out.getvalue())
    assert schema["openapi"].startswith("3.")
    assert "/api/health" in schema["paths"]


def test_no_two_schemas_share_a_name(monkeypatch: pytest.MonkeyPatch):
    """Ninja keeps the last of them without a word, and the frontend's types are then wrong for the other."""
    kept, shared = OpenAPISchema.add_schema_definitions, set()

    def watched(self: Any, definitions: dict[str, Any]) -> None:
        shared.update(name for name, made in definitions.items() if self.schemas.get(name, made) != made)
        kept(self, definitions)

    monkeypatch.setattr(OpenAPISchema, "add_schema_definitions", watched)
    call_command("export_openapi_schema", stdout=StringIO())
    assert not shared, f"two different schemas are called {sorted(shared)}. Fix: give each a name of its own."
