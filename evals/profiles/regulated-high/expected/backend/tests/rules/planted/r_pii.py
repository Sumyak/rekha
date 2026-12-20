from tests.rules import harness
def test_r_pii_is_caught():
    harness.expect_broken("pii-guard", "R-PII", harness.planted_pii_guard("R-PII"))
