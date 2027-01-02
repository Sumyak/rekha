from tests.rules import harness
def test_r_tenant_is_caught():
    harness.expect_broken("scoped-data", "R-TENANT", harness.planted_scoped_data("R-TENANT"))
