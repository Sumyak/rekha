from tests.rules import harness
def test_r_cve_is_caught():
    harness.expect_broken("dep-audit", "R-CVE", harness.planted_dep_audit("R-CVE"))
