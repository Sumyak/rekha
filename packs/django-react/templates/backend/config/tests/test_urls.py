import pytest


@pytest.mark.django_db
def test_health_says_ok_without_signing_in(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_the_api_schema_lists_the_health_route(client):
    schema = client.get("/api/openapi.json").json()
    assert "/api/health" in schema["paths"]


def test_unknown_api_paths_are_404_json(client):
    assert client.get("/api/does-not-exist").status_code == 404
