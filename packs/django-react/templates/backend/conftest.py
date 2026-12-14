"""Shared pytest fixtures. Module-specific ones live in that module's `tests/conftest.py`."""

from collections.abc import Callable

import pytest
from django.test import Client

DEMO_PASSWORD = "test-password-not-a-secret"


@pytest.fixture
def client_as(db) -> Callable[..., Client]:
    """`client_as(role)` -> a test client signed in as a new user with that role (each call is a new user)."""
    from modules.accounts.api import create_user

    made = 0

    def sign_in(role: str, **options: object) -> Client:
        nonlocal made
        made += 1
        user = create_user(f"{role}-{made}@example.test", role, password=DEMO_PASSWORD)
        client = Client(**options)  # type: ignore[arg-type]
        client.force_login(user)
        return client

    return sign_in
