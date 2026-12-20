from tests.rules import harness
def test_r_ai_is_caught():
    harness.expect_broken("ai-gate", "R-AI", harness.planted_ai_gate("R-AI"))
