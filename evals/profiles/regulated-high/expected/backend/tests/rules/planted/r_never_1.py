from tests.rules import harness
def test_r_never_1_is_caught():
    harness.expect_broken("banned-api", "R-NEVER-1", harness.planted_banned_api("R-NEVER-1"))
