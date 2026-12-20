from tests.rules import harness
def test_r_pr_is_caught():
    harness.expect_broken("pr-shape", "R-PR", harness.planted_pr_shape("R-PR"))
