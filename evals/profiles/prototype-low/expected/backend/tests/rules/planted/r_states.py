from tests.rules import harness
def test_r_states_is_caught():
    harness.expect_broken("ui-states", "R-STATES", harness.planted_ui_states("R-STATES"))
