from tests.rules import harness
def test_r_secrets_is_caught():
    harness.expect_broken("secret-scan", "R-SECRETS", harness.planted_secret_scan("R-SECRETS"))
