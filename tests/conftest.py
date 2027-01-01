"""Shared by every test under tests/: the record of the owner's Rekha repos (rekha.owned) is kept in a folder of
the test's own, never in the person's home."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _owned_record_in_a_test_folder(tmp_path_factory, monkeypatch):
    try:
        from rekha import owned
    except ImportError:  # before rekha.owned existed
        return
    folder = tmp_path_factory.mktemp("config-rekha")
    monkeypatch.setattr(owned, "config_home", lambda: folder)


@pytest.fixture(autouse=True)
def _no_cloud_session(request, monkeypatch):
    """The tests run in Claude Code's cloud sessions too, where the tools do a little more (tools/worktree_env.py). A
    sample is a real run where it is: in the cloud, setup must do there what it does for a person."""
    if request.node.get_closest_marker("sample") is None:
        monkeypatch.delenv("CLAUDE_CODE_REMOTE", raising=False)
