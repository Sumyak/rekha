from tests.rules import harness
def test_r_map_is_caught():
    harness.expect_broken("doc-fresh", "R-MAP", harness.planted_doc_fresh("R-MAP"))
