from tests.rules import harness
def test_r_rules_is_caught():
    harness.expect_broken("rule-test", "R-RULES", harness.planted_rule_test("R-RULES"))
