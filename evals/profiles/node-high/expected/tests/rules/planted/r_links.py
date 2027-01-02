from tests.rules import harness
def test_r_links_is_caught():
    harness.expect_broken("banned-api", "R-LINKS", harness.planted_banned_api("R-LINKS"))
