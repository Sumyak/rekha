"""tools/run_while.py: the browser tests' servers end when Playwright does, however it ends."""

import os
import signal
import subprocess
import sys
import time

import rekha

TOOL = str(rekha.ROOT / "packs/django-react/templates/tools/run_while.py")
# A server of a server, as `pnpm exec vite` is: it says its own id and its child's, then both stay.
SERVER = """
import os, subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
print(os.getpid(), child.pid, flush=True)
time.sleep(60)
"""


def there(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pids: list[int], seconds: float = 10) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if not any(there(pid) for pid in pids):
            return True
        time.sleep(0.05)
    return False


def test_the_servers_end_when_the_process_they_are_for_is_killed():
    """Ctrl-C, or an agent's time limit, stopped `make e2e` and left both servers on their ports: every run after
    that failed with "already used" until someone found them."""
    runner = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    server = subprocess.Popen(
        [sys.executable, TOOL, str(runner.pid), sys.executable, "-c", SERVER],
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,  # its own process group, as Playwright starts it
    )
    assert server.stdout is not None
    try:
        pids = [int(p) for p in server.stdout.readline().split()]
        assert len(pids) == 2
        time.sleep(1)
        assert all(there(p) for p in pids)  # the runner is there, so they stay
        runner.send_signal(signal.SIGKILL)
        runner.wait()
        server.wait(timeout=10)
        assert gone(pids)
    finally:
        runner.kill()
        runner.wait()
        try:
            os.killpg(server.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        server.wait()


def test_started_in_a_terminals_own_group_it_stops_only_its_server():
    """Never the group it was started in by hand: that holds the shell's other commands."""
    runner = subprocess.Popen([sys.executable, "-c", "pass"])
    runner.wait()
    code = "import sys, subprocess; print(subprocess.call(sys.argv[1:]), 'still here')"
    argv = [sys.executable, TOOL, str(runner.pid), sys.executable, "-c", "import time; time.sleep(60)"]
    done = subprocess.run(
        [sys.executable, "-c", code, *argv],
        text=True,
        capture_output=True,
        timeout=30,
        check=False,
        start_new_session=True,
    )
    assert done.returncode == 0 and "still here" in done.stdout, done.stdout + done.stderr


def test_a_server_that_ends_by_itself_gives_its_own_exit_code():
    argv = [sys.executable, TOOL, str(os.getpid()), sys.executable, "-c", "raise SystemExit(7)"]
    assert subprocess.run(argv, check=False, timeout=30).returncode == 7
