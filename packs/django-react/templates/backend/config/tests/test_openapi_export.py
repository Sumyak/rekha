import json
from io import StringIO
from typing import Any

import pytest
from django.core.management import call_command
from ninja.openapi.schema import OpenAPISchema
from pydantic import BaseModel


def test_the_schema_exports_as_json_without_a_server():
    out = StringIO()
    call_command("export_openapi_schema", stdout=out)
    schema = json.loads(out.getvalue())
    assert schema["openapi"].startswith("3.")
    assert "/api/health" in schema["paths"]


def ours(name: str, of: type[BaseModel] = BaseModel) -> set[type[BaseModel]]:
    """The classes of this product's own code with that name."""
    found = {of} if of.__name__ == name and of.__module__.startswith("modules.") else set()
    return found.union(*(ours(name, made) for made in of.__subclasses__()))


def test_no_two_schemas_share_a_name(monkeypatch: pytest.MonkeyPatch):
    """Ninja keeps the last of them without a word, and the frontend's types are then wrong for the other."""
    kept, twice = OpenAPISchema.add_schema_definitions, set()

    def watched(self: Any, definitions: dict[str, Any]) -> None:
        twice.update(name for name, made in definitions.items() if self.schemas.get(name, made) != made)
        kept(self, definitions)

    monkeypatch.setattr(OpenAPISchema, "add_schema_definitions", watched)
    call_command("export_openapi_schema", stdout=StringIO())
    # One class can read and write differently (an alias, a decimal), and that is no clash.
    shared = {name: sorted(made.__module__ for made in ours(name)) for name in twice if len(ours(name)) > 1}
    assert not shared, f"two different schemas have one name: {shared}. Fix: give each a name of its own."
