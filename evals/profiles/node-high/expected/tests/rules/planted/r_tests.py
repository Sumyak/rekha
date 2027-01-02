from tests.rules import harness
def test_r_tests_is_caught():
    harness.expect_change_broken("test-integrity", "R-TESTS", harness.planted_test_integrity("R-TESTS"))
