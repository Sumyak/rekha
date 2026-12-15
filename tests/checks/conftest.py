"""The checks' tests use the pack's fixtures: a rendered repo per fixture profile (rendered once per
session, in a folder of its own so its database is its own too)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import pytest

from tests.pack.conftest import pack, rendered, repo, run  # noqa: F401  (fixtures)


@pytest.fixture(scope="session")
def installed(rendered) -> Callable[[str], Path]:  # noqa: F811
    """`installed("min-low")` -> the session's rendered repo with both stacks installed (`tools/setup.py
    --no-db`: no database, so nothing to stop afterwards). For the sample tests that run its checks."""
    done: set[str] = set()

    def get(profile_name: str) -> Path:
        out = rendered(profile_name)
        if profile_name not in done:
            tool = re.search(r"^TOOL := (.+)$", (out / "Makefile").read_text(), re.M)
            assert tool, "the Makefile has no TOOL line"
            setup = run(out, *tool.group(1).split(), "tools/setup.py", "--no-db", timeout=1800)
            assert setup.returncode == 0, setup.stdout[-3000:] + setup.stderr[-3000:]
            done.add(profile_name)
        return out

    return get
