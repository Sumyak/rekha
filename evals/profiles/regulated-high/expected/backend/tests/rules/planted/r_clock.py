from tests.rules import harness
def test_r_clock_is_caught():
    harness.expect_broken("banned-api", "R-CLOCK", harness.planted_banned_api("R-CLOCK"))
