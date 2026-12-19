"""The refund flow of scenarios 4 and 6: a `full-high` repo where `orders` gives money back through a card gateway in
`billing`, made with the repo's own scaffolds, and its real worker, run and killed as a computer does it.

Nothing here is a stand-in for Rekha's code: the runner, the claim, the sweep, the queue and the database are the
repo's. What is made up is the gateway (tests/fixtures/scenarios/gateway.py: the scaffold's own fake, with a memory
that outlives a killed worker) and the clock: time passes by moving what is in the database back."""

from __future__ import annotations

import json
import shutil
import signal
import subprocess
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import rekha
from tests.checks.helpers import worktree_env
from tests.scenarios.walk import Shop, said

FLOWS = Path(rekha.ROOT) / "tests/fixtures/flows"
GATEWAY = Path(rekha.ROOT) / "tests/fixtures/scenarios/gateway.py"


def build(repo: Shop) -> None:
    """Two flows with a gateway step and a local one. `send_voucher` is for a service that takes no idempotency key."""
    repo.make("new-module", "NAME=billing")
    repo.make("new-adapter", "MODULE=billing", "NAME=card_gateway")
    for path in (FLOWS / "billing").iterdir():
        shutil.copy(path, repo.path / "backend/modules/billing" / path.name)
    repo.make("new-migration", "MODULE=billing")
    for feature in ("refund_order", "send_voucher"):
        repo.make(
            "new-workflow", "MODULE=orders", f"NAME={feature}", "KIND=external", "STEPS=billing.refund,billing.fee"
        )
    workflow = "backend/modules/orders/send_voucher/workflow.py"
    repo.swap(workflow, "outside=True)\ndef refund(", "outside=True, idempotent=False)\ndef refund(")
    done = repo.run("uv", "run", "python", "backend/manage.py", "migrate", "--noinput", env=worktree_env(repo.path))
    assert done.returncode == 0, said(done)


class Refunds:
    """What a scenario does with the flow, and what it can see. `state` is the gateway's memory: one per test."""

    def __init__(self, repo: Shop, state: Path):
        self.repo, self.state = repo, state
        self.env = {**repo.env, **worktree_env(repo.path), "GATEWAY_STATE": str(state)}

    def gateway(self, *args: str) -> str:
        done = self.repo.run("uv", "run", "python", str(GATEWAY), *args, env=self.env)
        assert done.returncode == 0, (args, said(done))
        return done.stdout

    def start(self, feature: str, order: int) -> dict[str, int]:
        """The change, committed; its later actions' ids, by step."""
        return json.loads(self.gateway("start", feature, str(order)).splitlines()[-1])

    def look(self) -> dict[str, Any]:
        return json.loads(self.gateway("look").splitlines()[-1])

    def action(self, id_: int) -> dict[str, Any]:
        return self.look()["actions"][str(id_)]

    def calls(self, step: str) -> list[tuple[str, str]]:
        """The calls the gateway got for `step` (`refund_order.refund:order:7`): the worker's name, and the key."""
        return [(worker, key) for worker, key in self.look()["calls"] if key.endswith(f":orders.{step}")]

    def acts(self, step: str) -> int:
        """How many times the gateway did it."""
        return len([key for key in self.look()["done"] if key.split("#")[0].endswith(f":orders.{step}")])

    def worker(self, name: str) -> str:
        """A worker that runs every job that is due, then stops; what it logged."""
        done = self.repo.run("uv", "run", "python", str(GATEWAY), "worker", name, env=self.env)
        assert done.returncode == 0, said(done)
        return done.stdout + done.stderr

    def killed(self, name: str, when: str) -> None:
        """A worker that is killed (SIGKILL) at its first call to the gateway."""
        with self.started(name, "--do", when) as worker:
            out, _ = worker.communicate(timeout=300)
            assert worker.returncode == -signal.SIGKILL, (worker.returncode, out[-4000:])

    @contextmanager
    def started(self, name: str, *args: str) -> Iterator[subprocess.Popen[str]]:
        """A worker in the background. It runs the repo's own Python, so a signal reaches the worker itself."""
        worker = subprocess.Popen(
            [str(self.repo.path / ".venv/bin/python"), str(GATEWAY), "worker", name, *args],
            cwd=self.repo.path,
            env=self.env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            yield worker
        finally:
            if worker.poll() is None:
                worker.kill()
            worker.communicate()

    @contextmanager
    def hanging(self, name: str) -> Iterator[subprocess.Popen[str]]:
        """A worker whose call the gateway has acted on, and that hears nothing until `give_up(name)`."""
        with self.started(name, "--do", "hang-after") as worker:
            until = time.monotonic() + 300
            while not (self.state / f"{name}.acted").exists():
                assert worker.poll() is None and time.monotonic() < until, worker.communicate()[0][-4000:]
                time.sleep(0.2)
            yield worker

    def give_up(self, name: str, worker: subprocess.Popen[str]) -> str:
        """The hanging call times out at last, and the worker writes that down and stops; what it logged."""
        (self.state / f"{name}.go").touch()
        out, _ = worker.communicate(timeout=300)
        assert worker.returncode == 0, out[-4000:]
        return out

    def later(self, minutes: int, *, dead: bool = False) -> None:
        self.gateway("later", str(minutes), *(["--dead"] if dead else []))

    def recover(self, name: str) -> str:
        """The recovery jobs the worker's cron queues every 10 minutes, and a worker that runs them and what they
        queue."""
        self.gateway("sweep")
        return self.worker(name)
