"""Scenario 6: the outside service acts, and the worker dies before it can write that down.

The worker is a real process, killed with SIGKILL between the gateway's answer and the settle step: no `except`, no
`finally`, no goodbye to the queue. What the repo knows afterwards is what was committed before.

`min-low` has no background jobs, so no flow there can call an outside service after the change."""

from __future__ import annotations

import pytest

from tests.scenarios.refunds import Refunds

pytestmark = pytest.mark.sample
UNKNOWN = ("needs_person", "outcome_unknown")


def test_with_an_idempotency_key_another_worker_finishes_it_and_the_money_goes_back_once(refunds: Refunds):
    ids = refunds.start("refund_order", 61)
    step = "refund_order.refund:order:61"
    refunds.killed("a", "die-after")
    assert refunds.acts(step) == 1
    left = refunds.action(ids["refund"])
    assert (left["status"], left["tries"]) == ("waiting", 1) and left["claim"]  # nobody wrote a result

    # Until the claim runs out no other worker calls, even once the queue has seen that A is gone.
    refunds.later(1, dead=True)
    refunds.recover("b")
    assert len(refunds.calls(step)) == 1 and refunds.action(ids["refund"]) == left

    refunds.later(11, dead=True)
    refunds.recover("c")
    [(_, first), (worker, second)] = refunds.calls(step)
    assert worker == "c" and first == second and first.startswith("org"), refunds.calls(step)
    assert refunds.acts(step) == 1
    settled = refunds.action(ids["refund"])
    assert (settled["status"], settled["tries"], settled["claim"]) == ("done", 2, "")
    assert refunds.look()["charges"].count([61, "fee"]) == 1


def test_without_one_nobody_calls_again_until_a_person_has_looked(refunds: Refunds):
    repo = refunds.repo
    happened, didnt = refunds.start("send_voucher", 62)["refund"], refunds.start("send_voucher", 63)["refund"]
    first, second = "send_voucher.refund:order:62", "send_voucher.refund:order:63"
    refunds.killed("a", "die-after")  # the first one: the gateway acted
    refunds.later(1, dead=True)
    refunds.killed("b", "die-before")  # the second one: the call never left
    assert (refunds.acts(first), refunds.acts(second)) == (1, 0)

    # To the repo the two look the same, and it says so: each waits for a person, and nothing calls.
    for hour in range(3):
        refunds.later(60, dead=True)
        refunds.recover(f"later{hour}")
    for id_ in (happened, didnt):
        action = refunds.action(id_)
        assert (action["status"], action["last_error"]) == UNKNOWN and action["tries"] == 1
    assert len(refunds.calls(first)) == 1 and refunds.calls(second) == []

    # Both lists a person reads have them, with the two answers.
    listed, health = repo.make("later"), repo.run("make", "health", "ONLY=later-actions")
    for id_ in (happened, didnt):
        assert f"\n{id_} orders.send_voucher.refund order:" in listed and "outcome_unknown" in listed, listed
        assert f"later action {id_} (orders.send_voucher.refund" in health.stdout, health.stdout + health.stderr
        assert f"make later DONE={id_}" in health.stdout and f"make later RETRY={id_} CHECKED=1" in health.stdout

    # A retry is refused until the person says they looked.
    refused = repo.refused("later", f"RETRY={didnt}")
    assert f"Later action {didnt} may have reached the provider already" in refused, refused
    refunds.worker("early")
    assert refunds.calls(second) == [] and refunds.action(didnt)["status"] == "needs_person"

    # It happened: settled, and nothing calls. It didn't: it runs, once.
    repo.make("later", f"DONE={happened}")
    repo.make("later", f"RETRY={didnt}", "CHECKED=1")
    refunds.worker("retry")
    assert refunds.action(happened)["status"] == refunds.action(didnt)["status"] == "done"
    assert (refunds.acts(first), refunds.acts(second)) == (1, 1) and len(refunds.calls(first)) == 1
    assert "No later action is waiting for a person." in repo.make("later")
    assert "orders.send_voucher.refund" not in repo.run("make", "health", "ONLY=later-actions").stdout
