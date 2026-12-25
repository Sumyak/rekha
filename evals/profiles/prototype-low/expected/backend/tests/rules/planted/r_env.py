from tests.rules import harness
def test_r_env_is_caught():
    harness.expect_broken("banned-api", "R-ENV", harness.planted_banned_api("R-ENV"))
