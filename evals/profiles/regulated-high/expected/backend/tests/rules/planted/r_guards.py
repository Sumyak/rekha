from tests.rules import harness
def test_r_guards_is_caught():
    harness.expect_broken("guard-owners", "R-GUARDS", harness.planted_guard_owners("R-GUARDS"))
