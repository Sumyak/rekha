from tests.rules import harness
def test_r_stage_is_caught():
    harness.expect_broken("banned-api", "R-STAGE", harness.planted_banned_api("R-STAGE"))
