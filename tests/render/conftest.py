"""The `--update-golden` option: `make golden` rewrites evals/profiles/*/expected/ from a fresh render."""

from __future__ import annotations

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--update-golden",
        action="store_true",
        default=False,
        help="rewrite evals/profiles/*/expected/ from a fresh render (make golden); read their diff before committing",
    )


@pytest.fixture
def update_golden(request: pytest.FixtureRequest) -> bool:
    # A default, because this conftest isn't loaded before the command line is read when pytest runs from
    # the repo's root with no path: then the option can't have been given.
    return bool(request.config.getoption("--update-golden", default=False))
