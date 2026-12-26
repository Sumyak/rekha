from tests.rules import harness
def test_r_tokens_is_caught():
    harness.expect_broken("design-tokens", "R-TOKENS", harness.planted_design_tokens("R-TOKENS"))
