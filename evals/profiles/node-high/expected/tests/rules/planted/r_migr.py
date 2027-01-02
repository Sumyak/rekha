from tests.rules import harness
def test_r_migr_is_caught():
    harness.expect_change_broken("immutable-path", "R-MIGR", harness.planted_immutable_path("R-MIGR"))
