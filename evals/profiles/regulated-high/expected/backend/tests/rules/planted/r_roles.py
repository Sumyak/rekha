from tests.rules import harness
def test_r_roles_is_caught():
    harness.expect_broken("nav-map", "R-ROLES", harness.planted_nav_map("R-ROLES"))
