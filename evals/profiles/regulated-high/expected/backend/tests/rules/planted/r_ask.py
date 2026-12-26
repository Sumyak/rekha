from tests.rules import harness
def test_r_ask_is_caught():
    harness.expect_change_broken("ask-gate", "R-ASK", harness.planted_ask_gate("R-ASK"))
