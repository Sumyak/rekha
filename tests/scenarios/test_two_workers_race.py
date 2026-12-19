"""Scenario 4: two workers on one action, and the slow one fails late.

core's own tests show each rule of `later.py` in one process, with a clock they move. Here two real workers run side by
side against the repo's Postgres and its queue, on a flow the repo's scaffolds made.

`min-low` has no background jobs, so there is nothing to race there."""

from __future__ import annotations

import pytest

from tests.scenarios.refunds import Refunds

pytestmark = pytest.mark.sample


def test_a_late_failure_never_undoes_what_another_worker_finished(refunds: Refunds):
    ids = refunds.start("refund_order", 41)
    step = "refund_order.refund:order:41"
    with refunds.hanging("a") as a:  # the gateway gave the money back, and A hears nothing
        assert refunds.action(ids["refund"])["claim"] and refunds.acts(step) == 1

        # Ten minutes later B takes the action over. The gateway sees the same key, and doesn't pay again.
        refunds.later(11)
        refunds.recover("b")
        [(_, first), (worker, second)] = refunds.calls(step)
        assert worker == "b" and first == second, refunds.calls(step)
        assert refunds.acts(step) == 1
        finished = refunds.action(ids["refund"])
        assert (finished["status"], finished["tries"], finished["last_error"]) == ("done", 2, "")

        # Now A's call fails. It tries to write that down, and it is too late.
        out = refunds.give_up("a", a)
    assert f"Later action {ids['refund']} (orders.refund_order.refund) try 1: waiting" in out, out[-4000:]
    assert refunds.action(ids["refund"]) == finished

    # However often a job comes again, and however late, nothing more happens.
    refunds.later(60, dead=True)
    refunds.recover("c")
    assert refunds.action(ids["refund"]) == finished
    assert len(refunds.calls(step)) == 2 and refunds.acts(step) == 1
    assert refunds.look()["charges"].count([41, "fee"]) == 1  # the flow's other step, once


def test_a_late_failure_never_takes_the_action_from_the_worker_that_has_it_now(refunds: Refunds):
    """The same, with A failing while B is still calling: only the claim tells the two apart."""
    ids = refunds.start("refund_order", 42)
    step = "refund_order.refund:order:42"
    with refunds.hanging("a") as a:
        refunds.later(11)
        refunds.gateway("sweep")
        with refunds.hanging("b") as b:
            held = refunds.action(ids["refund"])
            assert held["status"] == "waiting" and held["claim"] and held["tries"] == 2
            out = refunds.give_up("a", a)
            assert f"Later action {ids['refund']} (orders.refund_order.refund) try 1: waiting" in out, out[-4000:]
            assert refunds.action(ids["refund"]) == held  # still B's, word for word
            refunds.give_up("b", b)
    # B's own failure counts: its second try, with 5 minutes to the next.
    failed = refunds.action(ids["refund"])
    assert (failed["status"], failed["tries"], failed["last_error"]) == ("waiting", 2, "TimeoutError")
    refunds.later(6, dead=True)
    refunds.worker("c")
    assert refunds.action(ids["refund"])["status"] == "done"
    assert {key for _, key in refunds.calls(step)} == {refunds.calls(step)[0][1]}
    assert len(refunds.calls(step)) == 3 and refunds.acts(step) == 1
