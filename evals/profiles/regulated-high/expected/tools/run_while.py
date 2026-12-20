#!/usr/bin/env python3
"""Run a server for as long as another process is there: `run_while.py <process id> <command> ...`.

Playwright starts the browser tests' two servers (frontend/playwright.config.ts) and stops them when it is done. When
it is stopped itself (Ctrl-C on `make e2e`, an agent's time limit), it can't: the servers stayed on their ports, and
every later run failed because the ports were taken. Each server runs through this file, which stops it, and what it
started, once the Playwright that asked for it is gone. Standard library only.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys

LOOK_EVERY = 0.3  # seconds
TIME_TO_STOP = 5  # seconds, then it is killed


def there(pid: int) -> bool:
    try:
        os.kill(pid, 0)  # signal 0 asks, and sends nothing
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def own_group(pid: int) -> bool:
    """Whether this runs in a process group apart from `pid`'s: Playwright gives each server one of its own, so all of
    it is the server's. When that can't be told, no."""
    try:
        return os.getpgid(pid) != os.getpgrp()
    except OSError:
        return False


def main(argv: list[str]) -> int:
    if len(argv) < 2 or not argv[0].isdigit() or int(argv[0]) < 1:
        print("Usage: run_while.py <process id> <command> ...", file=sys.stderr)
        return 2
    pid = int(argv[0])
    whole_group = own_group(pid)
    server = subprocess.Popen(argv[1:])
    while there(pid):
        try:
            return server.wait(timeout=LOOK_EVERY)
        except subprocess.TimeoutExpired:
            continue
    if whole_group:
        os.killpg(os.getpgrp(), signal.SIGTERM)  # this process too
    server.terminate()
    try:
        server.wait(timeout=TIME_TO_STOP)
    except subprocess.TimeoutExpired:
        server.kill()
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
