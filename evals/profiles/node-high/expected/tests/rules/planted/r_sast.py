from tests.rules import harness
def test_r_sast_is_caught():
    harness.expect_broken("sast", "R-SAST", harness.planted_sast("R-SAST"))
