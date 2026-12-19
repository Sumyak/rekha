"""The six acceptance scenarios (plan 08 T17): each walks several parts of Rekha in a row, in a repo rendered and
installed for it. Every one is a `sample` test: it needs Docker, and no AI."""

from __future__ import annotations

import pytest

from tests.scenarios.refunds import Refunds, build
from tests.scenarios.walk import shop


@pytest.fixture
def open_shop(tmp_path):
    """`open_shop(name, profile, edit)` -> the repo, set up and committed; taken down when the test ends. One at a
    time: opening another takes the first one down (Docker has few free networks)."""
    opened = []

    def close() -> None:
        while opened:
            opened.pop().__exit__(None, None, None)

    def start(name: str, profile: str, edit=None):
        close()
        base = tmp_path / name
        base.mkdir()
        context = shop(base, name, profile, edit)
        made = context.__enter__()  # a failure in here takes its own database down
        opened.append(context)
        return made

    yield start
    close()


@pytest.fixture(scope="session")
def refunds_shop(tmp_path_factory):
    """The one repo scenarios 4 and 6 share: each of their tests has its own orders and its own gateway in it."""
    with shop(tmp_path_factory.mktemp("refunds"), "refunds", "full-high") as repo:
        build(repo)
        yield repo


@pytest.fixture
def refunds(refunds_shop, tmp_path):
    return Refunds(refunds_shop, tmp_path)
