from tests.rules import harness
def test_r_ai_is_caught():
    harness.expect_broken("boundary", "R-AI", harness.planted_boundary("R-AI"))
