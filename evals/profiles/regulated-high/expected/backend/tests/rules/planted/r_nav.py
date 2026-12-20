from tests.rules import harness
def test_r_nav_is_caught():
    harness.expect_broken("nav-map", "R-NAV", harness.planted_nav_map("R-NAV"))
