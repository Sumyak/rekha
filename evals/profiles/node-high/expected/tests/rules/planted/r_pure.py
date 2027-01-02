from tests.rules import harness
def test_r_pure_is_caught():
    harness.expect_broken("banned-api", "R-PURE", harness.planted_banned_api("R-PURE"))
