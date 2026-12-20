from tests.rules import harness
def test_r_a11y_is_caught():
    harness.expect_broken("a11y", "R-A11Y", harness.planted_a11y("R-A11Y"))
