"""`in_copy` (backend/tests/rules/harness.py) copies the repo for a planted example that changes a file that is
there. Another test running at the same time (a shard of `make verify-full`, or a reviewer's checks beside the
main agent's) creates and deletes `_planted_*` files in the real tree, which made the copy fail with
`shutil.Error ... _planted_r_lock_1`. A copy leaves those out, and a test that runs two at once passes repeatedly."""

from __future__ import annotations

import importlib.util
import shutil
import sys
import threading
from pathlib import Path

import pytest

from tests.pack.conftest import sample_folder_name


@pytest.fixture
def harness(tmp_path, rendered, monkeypatch):
    repo = tmp_path / sample_folder_name("planted-copy")
    shutil.copytree(rendered("min-low"), repo, ignore=shutil.ignore_patterns(".venv", "__pycache__", "node_modules"))
    path = repo / "backend/tests/rules/harness.py"
    spec = importlib.util.spec_from_file_location("planted_copy_harness", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    return repo, module


@pytest.mark.parametrize("name", ["_planted_r_lock_1", "planted_r_x_2", "rekha_planted_r_done.py", "_planted_r_y_1.py"])
def test_a_copy_leaves_out_planted_files_and_folders(harness, name):
    repo, module = harness
    target = repo / "backend" / name
    if name.endswith(".py"):
        target.write_text("x = 1\n")
    else:
        target.mkdir()
        (target / "inner.py").write_text("x = 1\n")
    with module.in_copy({"README.md": "changed\n"}) as copy:
        assert not (copy / "backend" / name).exists()
        assert (copy / "README.md").read_text() == "changed\n" and (copy / "backend/manage.py").is_file()


def test_the_real_planted_tests_folder_is_still_copied(harness):
    repo, module = harness
    with module.in_copy({}) as copy:
        assert (copy / "backend/tests/rules/planted").is_dir() == (repo / "backend/tests/rules/planted").is_dir()
        assert (copy / "backend/tests/rules/harness.py").is_file()


def test_two_runs_at_once_pass_repeatedly(harness):
    """One thread plants and removes `_planted_*` files in the real tree, as another shard does, while copies are
    made again and again."""
    repo, module = harness
    stop = threading.Event()

    def churn() -> None:
        n = 0
        while not stop.is_set():
            folder = repo / "backend" / f"_planted_r_lock_{n % 7}"
            folder.mkdir(exist_ok=True)
            for i in range(30):
                (folder / f"f{i}.py").write_text("x = 1\n")
            shutil.rmtree(folder, ignore_errors=True)
            n += 1

    thread = threading.Thread(target=churn)
    thread.start()
    try:
        for _ in range(25):
            with module.in_copy({"README.md": "x\n"}) as copy:
                assert not list(Path(copy / "backend").glob("_planted_*"))
    finally:
        stop.set()
        thread.join()


def test_a_file_that_vanishes_while_copying_is_tried_again(harness, monkeypatch):
    repo, module = harness
    real = shutil.copytree
    calls: list[int] = []
    copy_root = Path()

    def flaky(src, dst, *args, **kwargs):
        if not calls:  # the first copy of the repo; copytree calls itself for each folder, which are not counted
            calls.append(1)
            Path(dst).mkdir(parents=True)
            raise shutil.Error([(str(src), str(dst), "[Errno 2] No such file or directory: 'x'")])
        if not Path(dst).is_relative_to(copy_root):
            calls.append(2)
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(module.shutil, "copytree", flaky)
    with module.in_copy({}) as copy:
        assert (copy / "backend/manage.py").is_file()
    assert calls[:2] == [1, 2]


def test_another_copy_error_is_not_hidden(harness, monkeypatch):
    _, module = harness

    def broken(src, dst, **kwargs):
        raise shutil.Error([("a", "b", "[Errno 13] Permission denied: 'a'")])

    monkeypatch.setattr(module.shutil, "copytree", broken)
    with pytest.raises(shutil.Error), module.in_copy({}):
        pass
