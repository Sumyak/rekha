from tests.rules import harness
def test_r_cooldown_is_caught():
    harness.expect_broken("dep-cooldown", "R-COOLDOWN", harness.planted_dep_cooldown("R-COOLDOWN"))
