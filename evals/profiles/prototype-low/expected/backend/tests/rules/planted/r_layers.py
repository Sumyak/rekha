from tests.rules import harness
def test_r_layers_is_caught():
    harness.expect_broken("boundary", "R-LAYERS", harness.planted_boundary("R-LAYERS"))
