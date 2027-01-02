from tests.rules import harness
def test_r_lock_is_caught():
    harness.expect_broken("dep-lock", "R-LOCK", harness.planted_dep_lock("R-LOCK"))
