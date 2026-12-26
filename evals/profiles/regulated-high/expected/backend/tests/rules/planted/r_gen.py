from tests.rules import harness
def test_r_gen_is_caught():
    harness.expect_change_broken("generated-path", "R-GEN", harness.planted_generated_path("R-GEN"))
