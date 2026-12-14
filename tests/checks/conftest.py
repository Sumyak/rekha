"""The checks' tests use the pack's fixtures: a rendered repo per fixture profile (rendered once per
session, in a folder of its own so its database is its own too)."""

from tests.pack.conftest import pack, rendered, repo  # noqa: F401  (fixtures)
